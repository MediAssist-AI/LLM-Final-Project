"""Streamlit view of the current three-column workspace workbench.

Run from the repo root with the system Python:

    python -m streamlit run workspace/streamlit_app.py

It reuses store / forms / harness / knowledge directly (same SQLite database,
same bounded tool loop, same patient-authorized write proposals as the Flask UI).
"""
import base64
import json
import os
import sys
from contextlib import contextmanager
from datetime import date
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import pandas as pd
import streamlit as st

from workspace import forms, harness, knowledge, store
from workspace.tools import citations

DEFAULT_DB = ROOT / 'data' / 'workspace.sqlite3'
OBS_COLS = ['name', 'value', 'unit', 'ref_low', 'ref_high', 'at']
KIND_LABELS = {
    'basic': ('基础档案', '选择已确诊疾病，定制日常打卡项'),
    'medical': ('诊疗记录', '录入就诊信息或识别报告'),
    'daily': ('日常记录', '记录血糖、睡眠或活动'),
    'plan': ('慢病管理计划', '如随访安排和健康目标'),
    'diet': ('饮食建议', '如膳食搭配和进餐时间'),
    'exercise': ('运动建议', '如运动类型、时长和频率'),
}
STATUS_LABELS = {'pending': '待确认', 'approved': '已同意写入', 'rejected': '已拒绝', 'stale': '已失效'}

st.set_page_config(page_title='知衡 MediAssist · 工作台', page_icon='🩺', layout='wide',
                   initial_sidebar_state='expanded')

STYLE = '''
<style>
:root { --ink:#173b37; --deep:#123f3b; --accent:#147363; --mint:#e6f2ec; --paper:#fafbf8;
        --rule:#dde7e1; --warn:#a23f31; }
.stApp { background:#f4f4ec; color:var(--ink);
  font-family:'Avenir Next','PingFang SC','Microsoft YaHei UI','Noto Sans CJK SC',sans-serif; }
h1,h2,h3,h4 { font-family:'Songti SC','STSong','Noto Serif CJK SC',SimSun,Georgia,serif; color:var(--deep); }
section[data-testid="stSidebar"] { background:var(--deep); }
section[data-testid="stSidebar"] * { color:#eff9f4; }
section[data-testid="stSidebar"] input, section[data-testid="stSidebar"] textarea {
  color:var(--ink) !important; background:white !important; }
section[data-testid="stSidebar"] [data-baseweb="select"] > div {
  background:#1a4c46 !important; border:1px solid #3d6a63 !important; }
section[data-testid="stSidebar"] [data-baseweb="select"] * { color:#eff9f4 !important; }
section[data-testid="stSidebar"] .stButton button { border:1px solid #3d6a63; background:#1a4c46; color:#eff9f4; }
section[data-testid="stSidebar"] .stButton button:hover { background:var(--mint); color:var(--deep); }
.brand { font:700 24px/1.2 Georgia,'Songti SC',serif; letter-spacing:1px; color:#f5fbf5; margin-bottom:2px; }
.brand small { display:block; font:400 12px/1.6 'Avenir Next','PingFang SC',sans-serif; color:#a7dfc6; letter-spacing:0; }
[data-testid="stVerticalBlockBorderWrapper"] { border-radius:12px; }
.stButton button[kind="primary"], .stFormSubmitButton button[kind="primary"] {
  background:var(--accent); color:white; border-color:var(--accent); }
.stTabs [data-baseweb="tab"] { font-weight:600; }
.proposal-meta { color:#5d746f; font-size:12px; }
footer, #MainMenu, header[data-testid="stHeader"] { visibility:hidden; }
</style>
'''
st.markdown(STYLE, unsafe_allow_html=True)


def _db_path():
    return Path(os.getenv('MEDIASSIST_DB', str(DEFAULT_DB)))


@st.cache_resource
def _init_db(path_text):
    path = Path(path_text)
    path.parent.mkdir(parents=True, exist_ok=True)
    db = store.connect(path)
    try:
        store.initialize(db)
        if os.getenv('MEDIASSIST_SEED') == '1' and path.resolve() == DEFAULT_DB.resolve():
            from workspace import demo
            today = date.today()
            if not db.execute('SELECT 1 FROM profiles WHERE id=?', (demo.DEMO_ID,)).fetchone():
                demo.generate(DEFAULT_DB.parent / 'demo', today)
                demo.seed(db, today)
    finally:
        db.close()
    return str(path)


DB_PATH = _init_db(str(_db_path()))


@contextmanager
def db_conn(write=False):
    db = store.connect(DB_PATH)
    try:
        if write:
            db.execute('BEGIN IMMEDIATE')
        yield db
        if write:
            db.commit()
    except Exception:
        if write:
            db.rollback()
        raise
    finally:
        db.close()


def data_uri(upload):
    raw = upload.getvalue()
    mime = 'image/png' if upload.type == 'image/png' or upload.name.lower().endswith('.png') else 'image/jpeg'
    return f'data:{mime};base64,' + base64.b64encode(raw).decode()


def display_value(spec, value):
    if spec['type'] == 'multi':
        return '、'.join(spec['options'].get(v, v) for v in value) or '未选择'
    if spec['type'] == 'enum':
        return spec['options'].get(value, str(value))
    unit = ' ' + spec['unit'] if 'unit' in spec else ''
    return f'{value}{unit}'


def payload_lines(payload):
    lines = []
    values = payload.get('fields', {})
    for key, spec in forms.CATALOG.items():
        if key in values:
            lines.append(f"{spec['label']}：{display_value(spec, values[key])}")
    for row in payload.get('observations', []):
        parts = [f"{row['name']}：{row['value']} {row['unit']}"]
        if row.get('flag'):
            parts.append(row['flag'])
        if 'ref_low' in row or 'ref_high' in row:
            parts.append(f"参考 {row.get('ref_low', '')}～{row.get('ref_high', '')}")
        if row.get('ref_text'):
            parts.append('参考 ' + row['ref_text'])
        if row.get('at'):
            parts.append('采集 ' + row['at'])
        lines.append(' · '.join(parts))
    return lines


def obs_frame(rows):
    frame = pd.DataFrame([{c: row.get(c) for c in OBS_COLS} for row in rows], columns=OBS_COLS)
    for column in ('value', 'ref_low', 'ref_high'):
        frame[column] = pd.to_numeric(frame[column], errors='coerce')
    return frame


def collect_obs(frame):
    rows = []
    for _, item in frame.iterrows():
        name = item['name']
        if name is None or pd.isna(name) or not str(name).strip():
            continue
        row = {'name': str(name), 'unit': '' if pd.isna(item['unit']) else str(item['unit'])}
        if pd.notna(item['value']):
            value = float(item['value'])
            row['value'] = int(value) if value.is_integer() else value
        for column in ('ref_low', 'ref_high'):
            if pd.notna(item[column]):
                row[column] = float(item[column])
        if pd.notna(item['at']) and str(item['at']).strip():
            row['at'] = str(item['at']).strip()
        rows.append(row)
    return rows


def wkey(form_id, key):
    return f'w|{form_id}|{key}'


def apply_prefill(form_id, result):
    prefill = st.session_state.setdefault('prefill', {})
    prefill[form_id] = dict(result.get('fields', {}))
    if result.get('observations'):
        prefill[form_id]['_observations'] = result['observations']
    for key in result.get('fields', {}):
        st.session_state.pop(wkey(form_id, key), None)
    st.session_state.pop(f'obs|{form_id}', None)


def close_expander():
    return st.expander('已填内容 · 点开修改', expanded=False)


# --------------------------------------------------------------------------- sidebar


def consume_pending():
    if 'pending_pid' in st.session_state:
        st.session_state['pid'] = st.session_state.pop('pending_pid')
    if 'pending_sid' in st.session_state:
        st.session_state['sid'] = st.session_state.pop('pending_sid')


def reset_session():
    st.session_state.pop('sid', None)


def sidebar(patient, sessions, sid):
    with st.sidebar:
        st.divider()
        c1, c2 = st.columns(2)
        if c1.button('＋ 新会话', key='new_session', use_container_width=True):
            try:
                with db_conn(write=True) as db:
                    new_sid = store.new_session(db, patient['id'])
                st.session_state['pending_sid'] = new_sid
                st.rerun()
            except Exception as exc:
                st.error(str(exc))
        if c2.button('删除当前会话', key='del_session', use_container_width=True):
            try:
                with db_conn(write=True) as db:
                    store.session(db, patient['id'], sid)
                    db.execute('DELETE FROM sessions WHERE id=? AND pid=?', (sid, patient['id']))
                    remaining = store.rows(db, 'SELECT id FROM sessions WHERE pid=? ORDER BY updated DESC', patient['id'])
                    if not remaining:
                        new_sid = store.new_session(db, patient['id'])
                    else:
                        new_sid = remaining[0]['id']
                st.session_state['pending_sid'] = new_sid
                st.rerun()
            except Exception as exc:
                st.error(str(exc))
        labels = {}
        for item in sessions:
            stamp = (item.get('updated') or '')[:16].replace('T', ' ')
            labels[item['id']] = f"{item.get('title') or '新会话'} · {stamp}"
        st.selectbox('会话', [s['id'] for s in sessions], format_func=labels.get, key='sid')
        with st.expander('新建患者'):
            with st.form('new_patient'):
                name = st.text_input('昵称', max_chars=36, key='new_name')
                if st.form_submit_button('新建并进入'):
                    try:
                        clean = store.field({'name': name}, 'name', 36)
                        with db_conn(write=True) as db:
                            new_pid = store.uid()
                            db.execute('INSERT INTO profiles(id,name) VALUES(?,?)', (new_pid, clean))
                            store.new_session(db, new_pid)
                        st.session_state['pending_pid'] = new_pid
                        st.session_state.pop('sid', None)
                        st.rerun()
                    except ValueError as exc:
                        st.error(str(exc))
        st.divider()
        st.caption('仅用于合成数据的课程演示，不提供诊断、处方或急救替代。'
                   '截图与对话内容会发送到所配置的模型渠道；请勿输入真实身份或病历。')


# --------------------------------------------------------------------------- records


def render_record_card(pid, row, stored_sources):
    with st.container(border=True):
        head, body = st.columns([4, 1])
        head.markdown(f"**{row['title']}**")
        head.caption(row.get('date', ''))
        if body.button('删除', key=f"del|{row['id']}", use_container_width=True):
            try:
                with db_conn(write=True) as db:
                    store.save_record(db, pid, {}, row['id'], row['updated'], delete=True)
                st.rerun()
            except Exception as exc:
                st.warning(str(exc))
        if row.get('form') and row.get('payload'):
            lines = payload_lines(row['payload'])
            st.markdown('\n'.join('- ' + line for line in lines) if lines else '（空记录）')
        else:
            st.markdown(row.get('body', ''))
        if row['kind'] in store.KINDS['advice']:
            sources = stored_sources.get(row['id'])
            if sources is None:
                sources = []
                for ref in sorted(citations(row['body'])):
                    try:
                        sources.append(knowledge.read(ref))
                    except ValueError:
                        continue
            if sources:
                with st.expander(f'出处 · {len(sources)} 段原文'):
                    for source in sources:
                        st.markdown(f"**{source['title']}** · {source['organization']} · p.{source['page']} · `{source['id']}`")
                        st.caption(source['text'])


def widget_for_field(spec, default, key, selected_conditions=None):
    label, kind = spec['label'], spec['type']
    unit = ' · ' + spec['unit'] if spec.get('unit') else ''
    if kind == 'number':
        raw = st.number_input(label + unit, min_value=float(spec['min']), max_value=float(spec['max']),
                              step=float(spec['step']),
                              value=float(default) if isinstance(default, (int, float)) and not isinstance(default, bool) else None,
                              key=key)
        if raw is None:
            return None
        return int(raw) if spec['step'] == 1 else float(raw)
    if kind == 'enum':
        codes = list(spec['options'])
        index = codes.index(default) if default in codes else None
        picked = st.selectbox(label + unit, codes, index=index, placeholder='未填',
                              format_func=lambda code: spec['options'][code], key=key)
        return picked
    if kind == 'multi':
        codes = list(spec['options'])
        chosen = [v for v in (default or []) if v in codes] if isinstance(default, list) else []
        picked = st.multiselect(label + unit, codes, default=chosen,
                                format_func=lambda code: spec['options'][code], key=key)
        if key.endswith('|conditions'):
            return picked
        return picked or None
    text = default if isinstance(default, str) else ''
    hint = {'date': 'YYYY-MM-DD', 'month': 'YYYY-MM'}.get(kind, '')
    raw = st.text_input(label + unit, value=text, max_chars=spec.get('limit', 100), placeholder=hint, key=key)
    return raw.strip() or None


def record_form(pid, patient, kind, records):
    active = store.conditions(patient['records'])
    prefs = patient['prefs']
    label, hint = KIND_LABELS[kind]
    current = None
    rid = 'new'
    if kind == 'basic':
        current = next((r for r in records if r.get('form') == 'basic'), None)
        rid = 'basic' if current else 'new'
    with st.expander(f"＋ 新增 / 编辑 · {label}", expanded=True):
        st.caption(hint)
        if kind == 'medical' and records:
            options = ['new'] + [r['id'] for r in records]
            labels = {'new': '新增诊疗记录'}
            for r in records:
                labels[r['id']] = f"{r['date']} · {r['title']} · {r['id'][:6]}"
            chosen = st.selectbox('填写对象', options, format_func=labels.get,
                                  key=f"target|medical|{pid}")
            if chosen != 'new':
                current = next(r for r in records if r['id'] == chosen)
                rid = chosen
            else:
                current = None
                rid = 'new'
        day = None
        if kind in ('daily', 'medical'):
            date_key = f"date|{kind}|{pid}|{rid}"
            default_day = current['date'] if current else date.today().isoformat()
            if date_key not in st.session_state:
                st.session_state[date_key] = default_day
            date_text = st.text_input('日期（YYYY-MM-DD）', key=date_key)
            try:
                day = store.day_of({'date': date_text})
            except ValueError:
                st.error('日期格式应为 YYYY-MM-DD')
                day = date.today().isoformat()
        form_id = f"{kind}:{rid}" + (f":{day}" if day else '')
        prefill = st.session_state.get('prefill', {}).get(form_id, {})
        old_fields = (current.get('payload') or {}).get('fields', {}) if current else {}
        defaults = dict(old_fields)
        defaults.update({k: v for k, v in prefill.items() if not k.startswith('_')})

        if kind in ('basic', 'medical'):
            upload = st.file_uploader('导入报告 / 病历截图（可选）', type=['png', 'jpg', 'jpeg'],
                                      key=f"eximg|{form_id}")
            if upload is not None and st.button('识别截图并预填（不落库）', key=f"exbtn|{form_id}"):
                try:
                    image = harness.prepare_image(data_uri(upload))
                    with st.spinner('知衡正在识别图片…'):
                        result = harness.extract_fields(kind, active, image, harness.request_model)
                    new_day = result.get('date') or day
                    new_form_id = f"{kind}:{rid}" + (f":{new_day}" if new_day else '')
                    if kind in ('daily', 'medical') and new_day:
                        st.session_state[f"date|{kind}|{pid}|{rid}"] = new_day
                    apply_prefill(new_form_id, result)
                    st.session_state['prefill_warnings'] = (form_id, result.get('warnings', []))
                    st.rerun()
                except Exception as exc:
                    st.error(str(exc))
            warning = st.session_state.get('prefill_warnings')
            if warning and (warning[0] == form_id or warning[0].startswith(kind + ':')):
                for item in warning[1]:
                    st.warning(item)

        spec = forms.compose(kind, active if kind != 'basic' else old_fields.get('conditions', active), prefs)
        fields = {}
        seen = set()
        picked_conditions = defaults.get('conditions', active) if kind == 'basic' else active
        more_fields = []
        for section in spec['sections']:
            origin = section['origin']
            if kind == 'basic' and origin != 'common' and origin not in picked_conditions:
                continue
            visible = []
            for field in section['fields']:
                key = field['key']
                if key in seen or field.get('derived'):
                    continue
                seen.add(key)
                if field.get('more'):
                    more_fields.append(field)
                else:
                    visible.append(field)
            if visible:
                st.markdown(f"**{section['title']}**")
                for field in visible:
                    value = widget_for_field(field, defaults.get(field['key']), wkey(form_id, field['key']))
                    if field['key'] == 'conditions':
                        picked_conditions = value or []
                        defaults['conditions'] = picked_conditions
                        fields[field['key']] = picked_conditions
                    elif value is not None:
                        fields[field['key']] = value
        if more_fields:
            st.markdown('**更多（可选）**')
            for field in more_fields:
                value = widget_for_field(field, defaults.get(field['key']), wkey(form_id, field['key']))
                if value is not None:
                    fields[field['key']] = value

        edited = None
        if kind == 'medical':
            st.markdown('**检查结果**')
            obs_rows = prefill.get('_observations')
            if obs_rows is None:
                obs_rows = (current.get('payload') or {}).get('observations', []) if current else []
            edited = st.data_editor(obs_frame(obs_rows), num_rows='dynamic', key=f"obs|{form_id}",
                                    use_container_width=True, hide_index=True)

        if st.button('保存' + label, key=f"save|{form_id}", type='primary'):
            try:
                data = {'kind': kind, 'date': day or (current['date'] if current else date.today().isoformat()),
                        'fields': fields}
                if kind == 'medical' and edited is not None:
                    data['observations'] = collect_obs(edited)
                with db_conn(write=True) as db:
                    if current:
                        store.save_record(db, pid, data, current['id'], current['updated'])
                    else:
                        store.save_record(db, pid, data)
                prefill_store = st.session_state.get('prefill', {})
                prefill_store.pop(form_id, None)
                st.session_state.pop('prefill_warnings', None)
                st.success(f'{label}已保存')
                st.rerun()
            except Exception as exc:
                st.error(str(exc))


def records_pane(pid, patient):
    with db_conn() as db:
        stored = {r['id']: json.loads(r['sources']) for r in store.rows(
            db, 'SELECT id,sources FROM records WHERE pid=? AND sources IS NOT NULL', pid)}
    tabs = st.tabs(['基础档案', '诊疗记录', '日常记录', 'AI 建议'])
    for tab, kind in zip(tabs, ['basic', 'medical', 'daily', 'advice']):
        with tab:
            if kind == 'advice':
                shown = False
                for advice_kind in store.KINDS['advice']:
                    rows = [r for r in patient['records'] if r['kind'] == advice_kind]
                    if not rows:
                        continue
                    shown = True
                    st.markdown(f"**{KIND_LABELS[advice_kind][0]}**")
                    for row in rows:
                        render_record_card(pid, row, stored)
                if not shown:
                    st.info('还没有 AI 建议。在右侧对话中提出需求，知衡会给出待确认的写入提案，同意后才保存。')
                continue
            records = [r for r in patient['records'] if r['kind'] == kind]
            if kind == 'medical':
                pairs = forms.comparisons(patient['records'])
                if pairs:
                    with st.expander('同指标比较（最近两次）', expanded=False):
                        for pair in pairs:
                            st.markdown(f"- {pair['new']['name']}：{pair['old']['date']} {pair['old']['value']} → "
                                        f"{pair['new']['date']} {pair['new']['value']} {pair['unit']} "
                                        f"（Δ {pair['delta']:+.2f}）")
            for row in records:
                render_record_card(pid, row, stored)
            if not records:
                st.caption('暂无记录。')
            record_form(pid, patient, kind, records)


# --------------------------------------------------------------------------- conversation


def decide(pid, sid, proposal_id, approve):
    try:
        with db_conn(write=True) as db:
            store.decide(db, pid, sid, proposal_id, approve)
        st.rerun()
    except Exception as exc:
        st.error(str(exc))


def proposal_card(pid, sid, proposal):
    with st.container(border=True):
        st.markdown(f"**写入提案 · {STATUS_LABELS.get(proposal['status'], proposal['status'])}**")
        after, before = proposal['after'], proposal['before']
        st.caption(f"{'修改' if before else '新增'} · {after.get('title') or after.get('kind')} · {after.get('date', '')}")
        if after.get('form') and after.get('payload'):
            lines = payload_lines(after['payload'])
            if lines:
                st.markdown('\n'.join('- ' + line for line in lines))
        elif after.get('body'):
            st.markdown(after['body'])
        if before and (before.get('body') or before.get('title')):
            st.caption('原内容：' + (before.get('title') or '') + ' ' + (before.get('body') or ''))
        if proposal['status'] == 'pending':
            c1, c2 = st.columns(2)
            if c1.button('同意写入', key=f"approve|{proposal['id']}", type='primary', use_container_width=True):
                decide(pid, sid, proposal['id'], True)
            if c2.button('拒绝', key=f"reject|{proposal['id']}", use_container_width=True):
                decide(pid, sid, proposal['id'], False)


def send_chat(pid, sid, text, upload):
    try:
        image = harness.prepare_image(data_uri(upload)) if upload is not None else None
        with db_conn() as db:
            session = store.session(db, pid, sid)
            patient = store.snapshot(db, pid)
            recent = store.rows(db, 'SELECT id,role,text FROM messages WHERE sid=? ORDER BY rowid DESC LIMIT 6', sid)[::-1]
            for item in recent:
                item['approvals'] = store.rows(db, 'SELECT status FROM proposals WHERE message_id=?', item['id'])
        question = text.strip() or '请提取这张报告的内容。'
        with st.spinner('知衡正在查证资料…'):
            result = harness.run(patient, session, recent, question, image, 'profile', '', harness.request_model)
        memory = harness.compact(session['memory'], question, result['text'])
        with db_conn(write=True) as db:
            store.save_turn(db, patient, session, question, bool(image), result, memory)
        st.session_state.pop(f'q|{sid}', None)
        st.session_state.pop(f'img|{sid}', None)
        st.rerun()
    except harness.RouterError as exc:
        st.error(str(exc))
    except Exception as exc:
        st.error('本轮未保存：' + str(exc))


def conversation_pane(pid, patient, session):
    sid = session['id']
    with db_conn() as db:
        history = store.history(db, pid, sid)
    if not history:
        st.info('向知衡提问，例如「请结合病史和最近一次门诊，分析我的情况；哪些有记录，哪些还不清楚？」'
                '或「这次的糖化血红蛋白，跟上次比怎么样？」')
    for message in history:
        role = 'user' if message['role'] == 'user' else 'assistant'
        with st.chat_message(role, avatar='🧑' if role == 'user' else '🩺'):
            if message.get('has_image'):
                st.caption('随消息附了一张截图（仅当次处理，未写入数据库）')
            st.markdown(message['text'] or '')
            if role == 'assistant':
                if message['tools']:
                    with st.expander(f"工具调用 · {len(message['tools'])}"):
                        for event in message['tools']:
                            st.caption(f"{event['name']} · {event['detail']}")
                if message['sources']:
                    with st.expander(f"引用原文 · {len(message['sources'])}"):
                        for source in message['sources']:
                            st.markdown(f"**{source['title']}** · {source['organization']} · p.{source['page']} · `{source['id']}`")
                            st.caption(source['text'])
                for proposal in message['proposals']:
                    proposal_card(pid, sid, proposal)
    with st.container(border=True):
        with st.form(f'composer|{sid}', clear_on_submit=False):
            question = st.text_area('向知衡提问', key=f'q|{sid}', height=88, label_visibility='collapsed',
                                    placeholder='输入问题，例如：我最近的空腹血糖怎么样？')
            upload = st.file_uploader('附图片（可选，仅合成报告）', type=['png', 'jpg', 'jpeg'], key=f'img|{sid}')
            submitted = st.form_submit_button('发送', type='primary', use_container_width=True)
    if submitted:
        if not question.strip() and upload is None:
            st.warning('请输入问题或上传图片')
        else:
            send_chat(pid, sid, question, upload)


# --------------------------------------------------------------------------- main


def main():
    consume_pending()
    with db_conn() as db:
        patients = store.rows(db, 'SELECT id,name FROM profiles ORDER BY rowid')
    ids = [p['id'] for p in patients]
    names = {p['id']: p['name'] for p in patients}

    with st.sidebar:
        st.markdown('<div class="brand">知衡 MediAssist<small>家庭慢病管理 · 患者档案 / AI 建议 / 会话记忆</small></div>',
                    unsafe_allow_html=True)
        st.caption('模型渠道：' + harness.model_label())

    if not ids:
        st.info('还没有患者。可在左侧新建，或先运行：'
                '`python -m workspace.demo --generate data/demo --db data/workspace.sqlite3 --seed` 生成合成示例。')
        with st.sidebar:
            with st.form('new_patient_first'):
                name = st.text_input('昵称', max_chars=36, key='new_name')
                if st.form_submit_button('新建并进入'):
                    try:
                        clean = store.field({'name': name}, 'name', 36)
                        with db_conn(write=True) as db:
                            new_pid = store.uid()
                            db.execute('INSERT INTO profiles(id,name) VALUES(?,?)', (new_pid, clean))
                            store.new_session(db, new_pid)
                        st.session_state['pending_pid'] = new_pid
                        st.rerun()
                    except ValueError as exc:
                        st.error(str(exc))
        return

    if st.session_state.get('pid') not in ids:
        st.session_state['pid'] = ids[0]
        st.session_state.pop('sid', None)
    with st.sidebar:
        pid = st.selectbox('当前患者', ids, format_func=names.get, key='pid', on_change=reset_session)
    with db_conn() as db:
        patient = store.snapshot(db, pid)
        session_ids = [s['id'] for s in patient['sessions']]
        if st.session_state.get('sid') not in session_ids:
            st.session_state['sid'] = session_ids[0]
        sid = st.session_state['sid']
        session = store.session(db, pid, sid)

    # Sidebar (sessions + new patient) rendered after the patient/session pickers are known.
    sidebar(patient, patient['sessions'], sid)
    # Re-read the chosen session id after the sidebar's own session selector rendered.
    sid = st.session_state.get('sid', sid)
    with db_conn() as db:
        patient = store.snapshot(db, pid)
        session_ids = [s['id'] for s in patient['sessions']]
        if sid not in session_ids:
            sid = session_ids[0]
            st.session_state['sid'] = sid
        session = store.session(db, pid, sid)

    left, right = st.columns([1.08, 1.0], gap='large')
    with left:
        st.markdown(f"### 患者档案 · {patient['name']}")
        records_pane(pid, patient)
    with right:
        st.markdown('### 对话 · 知衡')
        conversation_pane(pid, patient, session)


main()
