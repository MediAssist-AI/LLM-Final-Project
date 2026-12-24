"""Patient-facing record, advice, comparison and session views."""
from collections import defaultdict
from html import escape
from uuid import uuid4

import streamlit as st

from workspace import store
from workspace.st_api import KINDS, format_time
from workspace.st_chat import chat_busy, render_cited_text, render_evidence
from workspace.st_fields import field_value, lab_ref
from workspace.st_theme import asset

PAGES = {'profile': '患者档案', 'advice': 'AI 建议', 'memory': '会话记忆'}
HINTS = {
    'basic': '选择已确诊疾病，定制日常打卡项', 'medical': '录入就诊信息或识别报告',
    'daily': '记录血糖、睡眠或活动', 'plan': '添加随访安排和健康目标',
    'diet': '添加膳食搭配和进餐时间', 'exercise': '添加运动类型、时长和频率',
}
PRIORITY = {
    'basic': ('conditions', 'gender', 'birth_date', 'height', 'weight', 'bmi'),
    'medical': ('institution', 'department', 'diagnosis'),
    'daily': ('fbg', 'pbg', 'sbp', 'dbp', 'heart_rate', 'weight', 'steps', 'sleep'),
}


def begin_edit(kind, record=None, quick=False):
    # Keep the exact version on which the user clicked, including for legacy notes.
    st.session_state.editor = dict(nonce=uuid4().hex, kind=kind, record=record, quick=quick)


def open_session(sid):
    st.session_state.sid = sid
    if st.session_state.get('pane') == '资料':
        st.session_state.pane = '对话'


def _confirm_delete(section, item):
    st.session_state.removal = (section, item)


def confirm_removal(api, patient):
    section, item = st.session_state.removal
    is_chat = section == 'sessions'
    label = '会话' if is_chat else '记录'
    st.subheader('确认删除' + label + '？')
    st.text(item['title'])
    if is_chat:
        st.warning('将同时删除全部消息、会话记忆与待确认提案。已确认的档案和建议会保留。')
    else:
        st.warning('删除后无法恢复，相关的待确认修改也会失效。')
    cancel, remove = st.columns(2)
    if cancel.button('取消', width='stretch'):
        del st.session_state.removal
        st.rerun()
    busy = is_chat and chat_busy(patient['id'], item['id'])
    if remove.button('确认删除', type='primary', width='stretch', disabled=busy):
        if is_chat and not any(row['id'] == item['id'] and row['updated'] == item['updated']
                               for row in patient['sessions']):
            st.warning('会话已变动，请取消后重新查看。')
            return
        query = {} if is_chat else {'updated': item['updated']}
        api.delete(f"/api/profiles/{patient['id']}/{section}/{item['id']}", **query)
        if is_chat:
            url = f"/api/profiles/{patient['id']}/sessions/{item['id']}"
            st.session_state.get('chat_jobs', {}).pop(url, None)
            for prefix in ('chat-error:', 'chat-draft:', 'attachment-version:'):
                st.session_state.pop(prefix + url, None)
        del st.session_state.removal
        st.session_state.notice = label + '已删除'
        st.rerun()


def _grid(keys, values, catalog):
    items = []
    for key in keys:
        spec = catalog.get(key, {})
        value = field_value(spec, values[key])
        wide = ' class="wide"' if len(value) > 24 else ''
        items.append(f'<div{wide}><dt>{escape(spec.get("label", key))}</dt>'
                     f'<dd>{escape(value)}</dd></div>')
    if items:
        st.html('<dl class="ma-grid">' + ''.join(items) + '</dl>')


def _details(patient, row, *, full=False):
    kind, payload = row['kind'], row['payload']
    values = dict(payload['fields'])
    if kind == 'basic' and values.get('height') and values.get('weight'):
        values['bmi'] = f"{values['weight'] / (values['height'] / 100) ** 2:.1f}"
    keys = [k for k in dict.fromkeys((*PRIORITY[kind], *values)) if k in values]
    limit = 3 if kind == 'medical' else 6
    _grid(keys[:limit], values, patient['catalog'])
    if len(keys) > limit:
        groups = defaultdict(list)
        names = patient['groups'].get(kind, {})
        for key in keys[limit:]:
            groups[names.get(key, '历史项目')].append(key)
        with st.expander(f'另 {len(keys)-limit} 项', expanded=full):
            for title, group in groups.items():
                st.caption(title)
                _grid(group, values, patient['catalog'])
    labs = payload.get('observations', [])
    if labs:
        with st.expander(f'检查结果 · {len(labs)} 项', expanded=full or len(labs) <= 4):
            html = ['<table class="ma-labs"><thead><tr><th>项目 / 采集日期</th>'
                    '<th>结果</th><th>参考区间</th></tr></thead><tbody>']
            for lab in labs:
                name, at = escape(lab['name']), escape(lab.get('at', ''))
                value = escape(f"{lab['value']} {lab['unit']}")
                flag = escape(lab.get('flag', ''))
                ref = escape(lab_ref(lab) or '—')
                html.append(f'<tr><td>{name}<small>{at}</small></td><td>{value} '
                            f'<b>{flag}</b></td><td>{ref}</td></tr>')
            st.html(''.join(html) + '</tbody></table>')


def _comparisons(patient):
    pairs = patient['comparisons']
    if not pairs:
        return
    index = {r['id']: r for r in patient['records']}
    with st.expander(f'同指标比较 · {len(pairs)} 项', expanded=True):
        for pair in pairs:
            unit, delta = pair['unit'], pair['delta']
            direction = '上升' if delta > 0 else '下降'
            diff = '持平' if delta == 0 else f"{direction} {abs(delta):g} {'个百分点' if unit == '%' else unit}"
            st.html(f'<div class="ma-title">{escape(pair["new"]["name"])}<span>{escape(diff)}</span></div>')
            for col, point in zip(st.columns(2), [pair['old'], pair['new']]):
                label = '采集' if point['sampled'] else '记录'
                with col:
                    st.caption(f"{label} {point['date']}")
                    with st.popover(f"{point['value']} {unit}", help='查看原始报告', width='stretch'):
                        row = index[point['id']]
                        st.text(row['title'] + ' · ' + row['date'])
                        _details(patient, row, full=True)


def _title(text, time):
    st.html(f'<div class="ma-title">{escape(text)}<time>{escape(time)}</time></div>')


def _record(patient, row):
    rid, kind = row['id'], row['kind']
    with st.container(border=True, key='record-' + rid):
        _title(row['title'], row['date'])
        advice = kind in store.KINDS['advice']
        if row.get('payload'):
            _details(patient, row)
        elif advice:
            sources = row.get('sources', [])
            render_cited_text(row['body'], sources, rid)
            render_evidence(sources, rid)
        else:
            st.text(row['body'])
        with st.container(horizontal=True, horizontal_alignment='right', gap='small'):
            if advice:
                st.button('去打卡', icon=':material/sunny:', key='check-' + rid,
                          on_click=begin_edit, args=('daily', row, True))
            st.button('编辑', key='edit-' + rid, icon=':material/edit:', type='tertiary',
                      on_click=begin_edit, args=(kind, row))
            st.button('删除', key='delete-' + rid, icon=':material/delete:', type='tertiary',
                      on_click=_confirm_delete, args=('records', row))


def _matches(query, *items):
    return any(query in item.casefold() for item in items)


def _memories(patient, query):
    st.caption('按会话查看压缩摘要。删除会话会同时清除对应记忆。')
    visible = [s for s in patient['sessions'] if _matches(query, s['title'], s['memory'])]
    for session in visible:
        sid = session['id']
        with st.container(border=True):
            _title(session['title'], format_time(session['updated']))
            st.text(session['memory'] or '尚未生成压缩摘要。')
            with st.container(horizontal=True, horizontal_alignment='right'):
                st.button('打开会话', key='open-' + sid, on_click=open_session, args=(sid,))
                st.button('删除会话', key='forget-' + sid, icon=':material/delete:', type='tertiary',
                          disabled=chat_busy(patient['id'], sid), on_click=_confirm_delete,
                          args=('sessions', session))
    return bool(visible)


def render_records(patient, page, filter_text):
    query = filter_text.strip().casefold()
    found = False
    if page == 'memory':
        found = _memories(patient, query)
    else:
        for kind in store.KINDS[page]:
            label = KINDS[kind]
            rows = [r for r in patient['records'] if r['kind'] == kind and
                    _matches(query, r['title'], r['body'], r['date'], label)]
            if not rows and query:
                continue
            found = True
            with st.container(horizontal=True, horizontal_alignment='distribute', vertical_alignment='center'):
                st.html(f'<div class="ma-kind"><img alt="" src="{asset(kind, "#147363")}">{label}</div>')
                st.button('', icon=':material/add:', help='新增' + label, key='add-' + kind,
                          on_click=begin_edit, args=(kind,))
            if kind == 'medical' and not query:
                _comparisons(patient)
            if not rows:
                st.button(HINTS[kind], key='empty-' + kind, width='stretch',
                          on_click=begin_edit, args=(kind,))
            elif page == 'profile' and len(rows) > 1 and not query:
                _record(patient, rows[0])
                with st.expander(f'其余 {len(rows)-1} 条{label}'):
                    for row in rows[1:]:
                        _record(patient, row)
            else:
                for row in rows:
                    _record(patient, row)
    if not found:
        st.info('没有匹配的内容，试试其他关键词。')
