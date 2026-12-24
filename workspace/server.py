"""Local, single-household demo. Run from the repo root with python -m workspace."""
import io
import json
import os
from datetime import date
from pathlib import Path

from flask import Flask, g, request, send_from_directory
from werkzeug.exceptions import HTTPException, Forbidden, NotFound

from . import forms, harness, store
from .tools import citations
from . import knowledge

ROOT = '/api/profiles'
PERSON = ROOT + '/<pid>'
CHAT = PERSON + '/sessions/<sid>'
RECORD = PERSON + '/records/<rid>'


def payload():
    data = request.get_json()
    if not isinstance(data, dict):
        raise ValueError('需要 JSON 对象')
    return data


def create_app(path=None, model=harness.request_model):
    app = Flask(__name__)
    app.config.update(MAX_CONTENT_LENGTH=6 * 1024**2)
    app.json.ensure_ascii = False
    default = Path(__file__).resolve().parents[1] / 'data' / 'workspace.sqlite3'
    database = Path(path or os.getenv('MEDIASSIST_DB', default))
    database.parent.mkdir(parents=True, exist_ok=True)
    examples = default.parent / 'demo'
    db = store.connect(database)
    try:
        store.initialize(db)
        if os.getenv('MEDIASSIST_SEED') == '1' and path is None:
            from . import demo
            today = date.today()
            if not db.execute('SELECT 1 FROM profiles WHERE id=?', (demo.DEMO_ID,)).fetchone():
                demo.generate(examples, today)
                demo.seed(db, today)
    finally:
        db.close()

    @app.before_request
    def start():
        if request.host.split(':')[0] not in ('127.0.0.1', 'localhost'):
            raise Forbidden('只允许本机访问')
        if request.headers.get('Sec-Fetch-Site') == 'cross-site':
            raise Forbidden('禁止跨站请求')
        if request.method not in ('GET', 'HEAD') and request.headers.get('X-MediAssist') != '1':
            raise Forbidden('请求来源不符')
        if request.path.startswith('/api/') and request.endpoint != 'extract_intake':
            g.db = store.connect(database)
            read_only = request.method in ('GET', 'HEAD') or request.path.endswith(('/chat', '/records/extract'))
            g.db.execute('BEGIN' if read_only else 'BEGIN IMMEDIATE')

    @app.after_request
    def finish(response):
        if 'db' in g and response.status_code < 400:
            g.db.commit()
        response.headers.update({'Cache-Control': 'no-store', 'Referrer-Policy': 'no-referrer',
            'X-Content-Type-Options': 'nosniff', 'X-Frame-Options': 'DENY',
            'Content-Security-Policy': "default-src 'self'; img-src 'self' data: blob:; style-src 'self' 'unsafe-inline'; frame-ancestors 'none'; base-uri 'none'; form-action 'self'"})
        return response

    @app.teardown_request
    def close_db(error):
        if 'db' in g:
            g.db.close()

    @app.errorhandler(HTTPException)
    def http_error(exc):
        return {'detail': exc.description}, exc.code

    @app.errorhandler(ValueError)
    def invalid(exc):
        return {'detail': str(exc)}, 400

    @app.errorhandler(harness.RouterError)
    def unavailable(exc):
        return {'detail': str(exc)}, 502

    @app.get('/')
    def home():
        return app.send_static_file('index.html')

    @app.get(ROOT)
    def profiles():
        return {'profiles': store.rows(g.db, 'SELECT id,name FROM profiles ORDER BY rowid'), 'model': harness.DISPLAY_NAME}

    def create_profile(data):
        name = store.field(data, 'name', 36)
        pid = store.uid()
        g.db.execute('INSERT INTO profiles(id,name) VALUES(?,?)', (pid, name))
        store.new_session(g.db, pid)
        return {'id': pid, 'name': name}

    @app.post(ROOT)
    def add_profile():
        return create_profile(payload())

    @app.get('/examples/outpatient.png')
    @app.get('/examples/followup.png')
    def outpatient():
        from .demo import outpatient_image, followup_image
        render = followup_image if request.path.endswith('followup.png') else outpatient_image
        image = io.BytesIO()
        render().save(image, format='PNG')
        return app.response_class(image.getvalue(), mimetype='image/png')

    @app.post('/api/intake/extract')
    def extract_intake():
        image = harness.prepare_image(payload().get('image'))
        if not image:
            raise ValueError('请选择病历图片')
        return harness.extract_fields('intake', (), image, model)

    @app.post('/api/intake')
    def save_intake():
        data = payload()
        if data.get('confirm') is not True:
            raise ValueError('请核对病历后确认建档')
        day = store.day_of(data)
        basic, medical = data.get('basic', {}), data.get('medical', {})
        rows = data.get('observations', [])
        if not isinstance(basic, dict) or not isinstance(medical, dict) or not isinstance(rows, list):
            raise ValueError('建档字段或检查项目格式错误')
        if not basic and not medical and not rows:
            raise ValueError('请至少保留一项资料')
        # One request transaction: a bad visit must not leave a profile or session behind.
        patient = create_profile(data)
        if basic:
            store.save_record(g.db, patient['id'], dict(kind='basic', date=day, fields=basic))
        if medical or rows:
            store.save_record(g.db, patient['id'], dict(kind='medical', date=day,
                              fields=dict(medical, source='报告识别'), observations=rows))
        return patient

    @app.get(PERSON)
    def view(pid):
        patient = store.snapshot(g.db, pid)
        active = store.conditions(patient['records'])
        groups = {kind: {f['key']: section['title'] for section in forms.compose(kind, active, {})['sections']
                         for f in section['fields']} for kind in store.KINDS['profile']}
        # Use the exact passages approved by the patient, even after deleting the chat.
        stored = {r['id']: r['sources'] for r in g.db.execute(
            'SELECT id,sources FROM records WHERE pid=? AND sources IS NOT NULL', (pid,))}
        for row in patient['records']:
            if row['kind'] not in store.KINDS['advice']:
                continue
            if row['id'] in stored:
                row['sources'] = json.loads(stored[row['id']])
            else:
                # Older notes only stored the inline source IDs.
                row['sources'] = []
                for ref in sorted(citations(row['body'])):
                    try:
                        row['sources'].append(knowledge.read(ref))
                    except ValueError:
                        continue
        return dict(patient, catalog=forms.CATALOG, groups=groups, comparisons=forms.comparisons(patient['records']))

    @app.put(PERSON + '/prefs')
    def preferences(pid):
        prefs = forms.validate_prefs(payload())
        if not g.db.execute('UPDATE profiles SET prefs=? WHERE id=?', (store.dumps(prefs), pid)).rowcount:
            raise NotFound('患者不存在')
        return {'prefs': prefs}

    @app.get('/examples/<filename>')
    def sample(filename):
        from .demo import EXAMPLES
        if filename not in {file for pairs in EXAMPLES.values() for _, file in pairs}:
            raise NotFound('示例不存在')
        return send_from_directory(examples, filename, mimetype='image/png')

    @app.get(PERSON + '/forms')
    def form(pid):
        from .demo import EXAMPLES
        kind = store.field(request.args, 'kind', 10)
        if kind not in store.KINDS['profile']:
            raise ValueError('未知表单')
        day = store.day_of(request.args) if 'date' in request.args else date.today().isoformat()
        patient = store.snapshot(g.db, pid)
        active = store.conditions(patient['records'])
        current = store.current_form(patient['records'], kind, day)
        filled = current['payload']['fields'] if current else {}
        spec = forms.compose(kind, active, patient['prefs'])
        remaining = [f['key'] for section in spec['sections'] for f in section['fields']
                     if f['key'] not in filled and (not f.get('condition') or f['condition'] in active)]
        samples = [dict(label=label, url='/examples/' + file) for label, file in EXAMPLES.get(kind, [])
                   if (examples / file).is_file()]
        if kind == 'medical':
            samples.insert(0, dict(label='6 月复查 · 糖化血红蛋白', url='/examples/followup.png'))
        return dict(spec, kind=kind, date=day, conditions=active, filled=filled, remaining=remaining,
                    record=current, prefs=patient['prefs'], examples=samples)

    @app.post(PERSON + '/records/extract')
    def extract(pid):
        data = payload()
        kind = store.field(data, 'kind', 10)
        if kind not in store.KINDS['profile']:
            raise ValueError('未知表单')
        image = harness.prepare_image(data.get('image'))
        if not image:
            raise ValueError('请选择图片')
        active = store.conditions(store.snapshot(g.db, pid)['records'])
        g.db.commit()
        return harness.extract_fields(kind, active, image, model)

    @app.post(PERSON + '/sessions')
    def add_session(pid):
        return {'id': store.new_session(g.db, pid)}

    @app.delete(CHAT)
    def remove_session(pid, sid):
        store.session(g.db, pid, sid)
        g.db.execute('DELETE FROM sessions WHERE id=? AND pid=?', (sid, pid))
        if not g.db.execute('SELECT 1 FROM sessions WHERE pid=?', (pid,)).fetchone():
            store.new_session(g.db, pid)
        return {'ok': True}

    @app.post(PERSON + '/records')
    @app.put(RECORD)
    @app.delete(RECORD)
    def edit(pid, rid=None):
        delete = request.method == 'DELETE'
        data = request.args if delete else payload()
        store.save_record(g.db, pid, data, rid, data.get('updated'), delete)
        return {'ok': True}

    @app.get(CHAT)
    def thread(pid, sid):
        return {'messages': store.history(g.db, pid, sid)}

    @app.post(CHAT + '/proposals/<proposal_id>')
    def decide(pid, sid, proposal_id):
        data = payload()
        if set(data) != {'approve'} or type(data['approve']) is not bool:
            raise ValueError('请选择同意或拒绝')
        store.decide(g.db, pid, sid, proposal_id, data['approve'])
        return {'ok': True}

    @app.post(CHAT + '/chat')
    def send(pid, sid):
        data = payload()
        page = data.get('page', 'profile')
        if page not in ('profile', 'advice', 'memory'):
            raise ValueError('无效页面')
        search_filter = store.field(data, 'filter', 300, optional=True)
        image = harness.prepare_image(data.get('image'))
        question = store.field(data, 'text', 6000, optional=bool(image)) or '请提取这张报告的内容。'
        session = store.session(g.db, pid, sid)
        patient = store.snapshot(g.db, pid)
        recent = store.rows(g.db, '''SELECT id,role,text FROM messages WHERE sid=? ORDER BY rowid DESC LIMIT 6''', sid)[::-1]
        for item in recent:
            item['approvals'] = store.rows(g.db, 'SELECT status FROM proposals WHERE message_id=?', item['id'])
        # Never hold a database lock while waiting for the model. Recheck versions at commit.
        g.db.commit()
        result = harness.run(patient, session, recent, question, image, page, search_filter, model)
        memory = harness.compact(session['memory'], question, result['text'])
        g.db.execute('BEGIN IMMEDIATE')
        store.save_turn(g.db, patient, session, question, bool(image), result, memory)
        return {'ok': True}

    return app
