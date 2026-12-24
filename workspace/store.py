"""One local SQLite file. Each request owns its connection and transaction."""
import hashlib
import json
import sqlite3
from datetime import date, datetime
from uuid import uuid4

from werkzeug.exceptions import Conflict, NotFound

from . import forms

KINDS = {'profile': ('basic', 'medical', 'daily'), 'advice': ('plan', 'diet', 'exercise')}
SCHEMA = '''
CREATE TABLE IF NOT EXISTS profiles(id TEXT PRIMARY KEY, name TEXT NOT NULL);
CREATE TABLE IF NOT EXISTS records(
    id TEXT PRIMARY KEY, pid TEXT NOT NULL REFERENCES profiles(id),
    kind TEXT, title TEXT, body TEXT, date TEXT, updated TEXT);
CREATE TABLE IF NOT EXISTS sessions(
    id TEXT PRIMARY KEY, pid TEXT NOT NULL REFERENCES profiles(id),
    title TEXT, memory TEXT, updated TEXT, hashes TEXT);
CREATE TABLE IF NOT EXISTS messages(
    id TEXT PRIMARY KEY, sid TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    role TEXT, text TEXT, created TEXT, has_image INTEGER, tools TEXT, sources TEXT);
CREATE TABLE IF NOT EXISTS proposals(
    id TEXT PRIMARY KEY, message_id TEXT NOT NULL REFERENCES messages(id) ON DELETE CASCADE,
    status TEXT, original TEXT, draft TEXT);
CREATE INDEX IF NOT EXISTS by_session ON messages(sid);
CREATE INDEX IF NOT EXISTS by_message ON proposals(message_id);
'''


def connect(path):
    db = sqlite3.connect(path, timeout=5)
    db.row_factory = sqlite3.Row
    db.execute('PRAGMA foreign_keys=ON')
    return db


def initialize(db):
    db.executescript(SCHEMA)
    with db:
        db.execute('BEGIN IMMEDIATE')
        for table, columns in [('profiles', ('prefs',)), ('records', ('form', 'payload', 'sources'))]:
            existing = {row['name'] for row in db.execute(f'PRAGMA table_info({table})')}
            for column in columns:
                if column not in existing:
                    db.execute(f'ALTER TABLE {table} ADD COLUMN {column} TEXT')
        # Legacy notes and separate reports on the same day are never merged.
        db.execute("CREATE UNIQUE INDEX IF NOT EXISTS one_basic ON records(pid) WHERE form='basic'")
        db.execute("CREATE UNIQUE INDEX IF NOT EXISTS one_day ON records(pid,date) WHERE form='daily'")
        db.execute('CREATE INDEX IF NOT EXISTS by_patient ON records(pid,kind,date)')


def now():
    return datetime.now().astimezone().isoformat(timespec='microseconds')


def uid():
    return uuid4().hex


def dumps(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':'), sort_keys=True)


def rows(db, sql, *args):
    return [dict(row) for row in db.execute(sql, args)]


def one(db, sql, *args):
    row = db.execute(sql, args).fetchone()
    if row is None:
        raise NotFound('患者、会话或记录不存在')
    return dict(row)


def field(data, key, limit, optional=False):
    value = data.get(key, '')
    if not isinstance(value, str) or len(value) > limit or (not optional and not value.strip()):
        raise ValueError(f'{key} 格式错误或超过 {limit} 字')
    return value.strip()


def day_of(data):
    try:
        day = field(data, 'date', 10)
        if date.fromisoformat(day).isoformat() != day:
            raise ValueError
        return day
    except ValueError:
        raise ValueError('日期格式应为 YYYY-MM-DD') from None


def conditions(records):
    return next((r['payload']['fields'].get('conditions', []) for r in records if r.get('form') == 'basic'), [])


def current_form(records, kind, day):
    return next((r for r in records if r.get('form') == kind and
                 (kind == 'basic' or (kind == 'daily' and r['date'] == day))), None)


def record(data, active=(), old=None):
    kind = field(data, 'kind', 10)
    if kind not in KINDS['profile'] + KINDS['advice']:
        raise ValueError('未知类别')
    day = day_of(data)
    previous = old.get('payload') if old else None
    if not any(k in data for k in ('fields', 'observations', 'payload', 'form')):
        if previous:
            raise ValueError('请用结构化字段修改档案')
        return dict(kind=kind, title=field(data, 'title', 100), body=field(data, 'body', 4000), date=day)
    if kind not in KINDS['profile'] or data.get('form', kind) != kind or (old and old['kind'] != kind):
        raise ValueError('表单类别不匹配')
    values = data.get('payload', data)
    if 'payload' in data and (not isinstance(values, dict) or set(values) - {'fields', 'observations'}
                              or 'fields' in data or 'observations' in data):
        raise ValueError('请只提交一份结构化数据')
    payload = forms.validate(kind, values.get('fields', {}), values.get('observations', []), active, previous)
    title = {'basic': '基础档案', 'daily': '日常记录', 'medical': payload['fields'].get('visit_type', '诊疗记录')}[kind]
    return dict(kind=kind, form=kind, date=day, title=title, body=forms.render(kind, payload), payload=payload)


def new_session(db, pid):
    one(db, 'SELECT id FROM profiles WHERE id=?', pid)
    sid = uid()
    db.execute('INSERT INTO sessions VALUES(?,?,?,?,?,?)', (sid, pid, '新会话', '', now(), '{}'))
    return sid


def session(db, pid, sid):
    return one(db, 'SELECT * FROM sessions WHERE pid=? AND id=?', pid, sid)


def snapshot(db, pid):
    patient = one(db, 'SELECT * FROM profiles WHERE id=?', pid)
    patient['prefs'] = json.loads(patient['prefs'] or '{}')
    records = rows(db, 'SELECT id,kind,title,body,date,updated,form,payload FROM records WHERE pid=? ORDER BY date DESC,updated DESC,id', pid)
    for row in records:
        if row['form']:
            row['payload'] = json.loads(row['payload'])
        else:
            # Keep the existing hash and wire format for text notes.
            del row['form'], row['payload']
    sessions = rows(db, 'SELECT id,title,memory,updated FROM sessions WHERE pid=? ORDER BY updated DESC', pid)
    hashes = {name: hashlib.sha256(dumps([r for r in records if r['kind'] in kinds]).encode()).hexdigest()
              for name, kinds in KINDS.items()}
    return dict(patient, records=records, sessions=sessions, hashes=hashes)


def save_record(db, pid, data, rid=None, updated=None, delete=False, sources=None):
    one(db, 'SELECT id FROM profiles WHERE id=?', pid)
    current = None
    if rid:
        current = one(db, 'SELECT kind,updated,payload,sources,body FROM records WHERE pid=? AND id=?', pid, rid)
        if current['payload']:
            current['payload'] = json.loads(current['payload'])
        if current['updated'] != updated:
            raise Conflict('记录已更新，请刷新后再操作')
        db.execute("UPDATE proposals SET status='stale' WHERE status='pending' AND json_extract(original,'$.id')=?", (rid,))
        if delete:
            db.execute('DELETE FROM records WHERE pid=? AND id=?', (pid, rid))
            return
    basic = db.execute("SELECT payload FROM records WHERE pid=? AND form='basic'", (pid,)).fetchone()
    active = json.loads(basic['payload'])['fields'].get('conditions', []) if basic else []
    values = dict(record(data, active, current), id=rid or uid(), pid=pid, updated=now())
    if sources is not None:
        values['sources'] = dumps(sources)
    elif current and current['body'] == values['body']:
        values['sources'] = current['sources']
    else:
        values['sources'] = None
    values.setdefault('form', None)
    values['payload'] = dumps(values['payload']) if values['form'] else None
    if values['form'] in ('daily', 'basic'):
        duplicate = db.execute('''SELECT id FROM records WHERE pid=:pid AND form=:form AND id<>:id
                                  AND (form='basic' OR date=:date)''', values).fetchone()
        if duplicate:
            raise Conflict('已有这份档案或当日记录，请重新打开并补填')
        # A competing create proposal must not silently replace the new record.
        db.execute('''UPDATE proposals SET status='stale' WHERE status='pending' AND original='null'
                      AND json_extract(draft,'$.form')=:form AND (:form='basic' OR json_extract(draft,'$.date')=:date)
                      AND message_id IN (SELECT m.id FROM messages m JOIN sessions s ON s.id=m.sid WHERE s.pid=:pid)''', values)
    if rid:
        db.execute('''UPDATE records SET kind=:kind,title=:title,body=:body,date=:date,updated=:updated,
                      form=:form,payload=:payload,sources=:sources WHERE id=:id AND pid=:pid''', values)
    else:
        db.execute('''INSERT INTO records(id,pid,kind,title,body,date,updated,form,payload,sources)
                      VALUES(:id,:pid,:kind,:title,:body,:date,:updated,:form,:payload,:sources)''', values)


def history(db, pid, sid):
    session(db, pid, sid)
    messages = rows(db, 'SELECT * FROM messages WHERE sid=? ORDER BY rowid', sid)
    by_id = {}
    for m in messages:
        m.pop('sid')
        m.update(tools=json.loads(m['tools']), sources=json.loads(m['sources']), has_image=bool(m['has_image']), proposals=[])
        by_id[m['id']] = m
    for p in rows(db, 'SELECT p.* FROM proposals p JOIN messages m ON p.message_id=m.id WHERE m.sid=? ORDER BY p.rowid', sid):
        before = json.loads(p['original'])
        by_id[p['message_id']]['proposals'].append(dict(id=p['id'], status=p['status'], before=before,
            after=json.loads(p['draft']), action='update' if before else 'create'))
    return messages


def decide(db, pid, sid, prop_id, approve):
    # The browser sends only a decision. Never accept a replacement payload with consent.
    p = one(db, '''SELECT p.*,m.sources FROM proposals p JOIN messages m ON m.id=p.message_id
                   JOIN sessions s ON s.id=m.sid WHERE s.pid=? AND s.id=? AND p.id=?''', pid, sid, prop_id)
    if p['status'] != 'pending':
        raise Conflict('此提案已处理或记录已被修改，请刷新')
    db.execute('UPDATE proposals SET status=? WHERE id=?', ('approved' if approve else 'rejected', prop_id))
    if approve:
        old = json.loads(p['original']) or {}
        draft = json.loads(p['draft'])
        sources = json.loads(p['sources']) if draft['kind'] in KINDS['advice'] else None
        save_record(db, pid, draft, old.get('id'), old.get('updated'), sources=sources)


def save_turn(db, patient, previous, question, has_image, result, memory):
    pid, sid = patient['id'], previous['id']
    if session(db, pid, sid)['updated'] != previous['updated'] or snapshot(db, pid)['hashes'] != patient['hashes']:
        raise Conflict('回答期间会话或资料已变化，请刷新后重试')
    stamp, mid = now(), uid()
    db.executemany('INSERT INTO messages VALUES(?,?,?,?,?,?,?,?)', [
        (uid(), sid, 'user', question, stamp, has_image, '[]', '[]'),
        (mid, sid, 'assistant', result['text'], stamp, False, dumps(result['tools']), dumps(result['sources']))])
    for before, after in result['drafts']:
        db.execute('INSERT INTO proposals VALUES(?,?,?,?,?)', (uid(), mid, 'pending', dumps(before), dumps(after)))
    title = previous['title'] if previous['memory'] else ' '.join(question.split())[:24]
    db.execute('UPDATE sessions SET title=?,memory=?,updated=?,hashes=? WHERE id=?',
               (title, memory, stamp, dumps(patient['hashes']), sid))
