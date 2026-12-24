"""Patient records, screenshot review and advice check-ins for the Streamlit view."""
import re
from datetime import date
from uuid import uuid4

import streamlit as st

from workspace.st_api import KINDS as KIND_LABELS, data_uri, image_bytes, paste_image
from workspace.st_chat import render_cited_text, render_evidence
from workspace.st_fields import day_input, field, field_value, lab_value, literal_label, observations
from workspace.store import KINDS


def _close(notice=None):
    if notice:
        st.session_state.notice = notice
    st.session_state.pop('editor', None)


def _save(api, base, record, payload, notice='记录已保存'):
    path = base + '/records'
    if record:
        api.put(f"{path}/{record['id']}", dict(payload, updated=record['updated']))
    else:
        api.post(path, payload)
    if not st.session_state.editor.get('quick'):
        st.session_state.filter_text = ''
        st.session_state.pop('query', None)
    _close(notice)


def _note(api, base, kind, record, key):
    old = record or {}
    options = KINDS['advice'] if kind in KINDS['advice'] else KINDS['profile']
    left, right = st.columns(2)
    kind = left.selectbox('类别', options, options.index(kind), format_func=KIND_LABELS.get, key=key + 'kind')
    with right:
        day = day_input('日期', old.get('date', date.today().isoformat()), key + 'day')
    title = st.text_input('标题', old.get('title', ''), max_chars=100, key=key + 'title').strip()
    body = st.text_area('内容', old.get('body', ''), height=220, max_chars=4000, key=key + 'body').strip()
    if st.button('保存记录', key=key + 'save', type='primary'):
        if not day or not title or not body:
            raise ValueError('请填写日期、标题和内容。')
        _save(api, base, record, dict(kind=kind, date=day, title=title, body=body))


def _draft(api, base, editor, kind, day, edit):
    """Lock each draft to its first read. A rerun must never advance the write version."""
    drafts = editor.setdefault('_drafts', {})
    target = (kind, day if kind == 'daily' else '')
    if target not in drafts:
        schema = api.get(base + '/forms', kind=kind, date=day)
        record = edit if kind == 'medical' else schema['record']
        if edit and (not record or edit['id'] != record['id'] or edit['updated'] != record['updated']):
            raise ValueError('此记录已变化，请关闭表单并重新打开。')
        payload = record.get('payload') if record else None
        if record and (not record.get('updated') or not record.get('id') or
                       not isinstance((payload or {}).get('fields'), dict) or
                       (kind != 'medical' and payload.get('observations'))):
            raise ValueError('记录缺少版本或数据格式异常，无法安全补填。请先核对原记录。')
        drafts[target] = dict(schema=schema, record=record, fields=dict((payload or {}).get('fields', {})),
                              observations=list((payload or {}).get('observations', [])), imported=[],
                              phase='edit', token=uuid4().hex)
    return drafts[target]


def _visible(schema):
    return {f['key']: f for section in schema['sections'] for f in section['fields']}


def _grid(specs, values, prefix, saved=None):
    """Only fields rendered here may be cleared. Preserve hidden and historical values."""
    for i, spec in enumerate(specs):
        if i % 2 == 0:
            columns = st.columns(2)
        with columns[i % 2]:
            key = spec['key']
            value = field(spec, values.get(key), prefix + key)
            if value is None or value == []:
                values.pop(key, None)
            else:
                values[key] = value
            if saved is not None and key in saved:
                st.caption('已记 ' + field_value(spec, saved[key]))


def _fields(draft, catalog, prefix):
    schema, values = draft['schema'], draft['fields']
    kind, record = schema['kind'], draft['record']
    saved = record['payload']['fields'] if record else {}
    known = {spec['key']: spec for spec in schema['catalog']}
    visible = _visible(schema)
    selected, removed = [], []
    if kind == 'basic':
        st.caption('选择已确诊疾病，日常和诊疗表单会显示相应项目。')
        selected = field(known['conditions'], values.get('conditions'), prefix + 'conditions')
        if selected or 'conditions' in saved:
            values['conditions'] = selected
        else:
            values.pop('conditions', None)
        removed = [k for k in values if known.get(k, {}).get('condition')
                   and known[k]['condition'] not in selected]
        if removed:
            st.warning('保存后将同时移除：' + '、'.join(known[k]['label'] for k in removed)
                       + '。重新选中对应病种可保留。')

    filled = dict.fromkeys([*saved, *draft['imported'], *(k for k in values if k not in visible)])
    filled.pop('conditions', None)
    present = [k for k in filled if k not in removed and
               (not known.get(k, {}).get('condition') or known[k]['condition'] in selected)]
    if present:
        with st.expander('已填项目 · 点开修改', expanded=kind != 'daily' or bool(draft['imported'])):
            _grid([known[k] for k in present if k in known], values, prefix)
            for k in present:
                if k not in known:
                    spec = catalog.get(k, {})
                    st.text(f"历史项目 · {spec.get('label', k)}：{field_value(spec, values[k])}（保留）")
    if kind == 'medical':
        st.markdown('**检查结果**')
        observations(draft, prefix)
    for section in schema['sections']:
        if kind == 'basic' and section['origin'] not in ['common', *selected]:
            continue
        specs = [f for f in section['fields'] if f['key'] not in filled
                 and f['key'] != 'conditions' and not f.get('derived')]
        if specs:
            st.markdown(f"**{section['title']}**")
            _grid([f for f in specs if not f.get('more')], values, prefix)
            more = [f for f in specs if f.get('more')]
            if more:
                with st.expander(f'更多 · {len(more)} 项'):
                    _grid(more, values, prefix)
    if not visible and not present:
        st.info('当前没有待填项目，可在「自定义」中调整。')
    return {k: v for k, v in values.items() if k not in removed}


def _preferences(api, base, editor, draft, catalog, day, prefix):
    st.markdown('**自定义日常打卡**')
    st.caption('仅调整当前患者。隐藏项目不会删除已保存的数据。')
    schema = draft['schema']
    prefs = dict(more=[k for k, spec in catalog.items() if spec.get('more')])
    prefs.update(schema.get('prefs', {}))
    specs = {f['key']: f for f in schema['catalog']}
    order = draft.setdefault('order', list(specs))
    groups = {'main': '常用', 'more': '更多', 'hidden': '隐藏'}
    updated = dict(order=list(order), hidden=[], more=[])

    def move(index, dest):
        order[index], order[dest] = order[dest], order[index]

    for i, key in enumerate(order):
        spec = specs[key]
        group = 'hidden' if key in prefs.get('hidden', []) else ('more' if spec.get('more') else 'main')
        label, location, up, down = st.columns([5, 4, 2, 2], vertical_alignment='center')
        label.text(spec['label'])
        choice = location.selectbox(spec['label'] + '显示位置', list(groups), list(groups).index(group),
                                    format_func=groups.get, key=prefix + key, label_visibility='collapsed')
        if choice != 'main':
            updated[choice].append(key)
        for column, delta, action, icon in [(up, -1, '上移', 'arrow_upward'), (down, 1, '下移', 'arrow_downward')]:
            dest = i + delta
            column.button('', icon=f':material/{icon}:', key=prefix + action + key,
                          help=action + spec['label'], disabled=not 0 <= dest < len(order),
                          on_click=move, args=(i, dest))
    if st.button('保存设置', key=prefix + 'save', type='primary'):
        for group in updated:
            updated[group].extend(k for k in prefs.get(group, []) if k not in specs)
        api.put(base + '/prefs', updated)
        schema = api.get(base + '/forms', kind='daily', date=day)
        # Only layout changes. Keep the data and the version of each open date intact.
        for (kind, _), item in editor['_drafts'].items():
            if kind == 'daily':
                for key in ('sections', 'catalog', 'prefs'):
                    item['schema'][key] = schema[key]
        draft['phase'] = 'edit'
        draft['message'] = '打卡设置已更新。'


def _import_image(api, base, draft, day, prefix):
    schema = draft['schema']
    examples = schema.get('examples', [])
    sources = ['上传图片', '粘贴截图'] + (['试用示例'] if examples else [])
    source = st.radio('图片来源', sources, horizontal=True, key=prefix + 'source')
    image = None
    if source == '上传图片':
        upload = st.file_uploader('PNG 或 JPEG，不超过 4 MB', type=['jpg', 'jpeg', 'png'], key=prefix + 'upload')
        if upload:
            image = data_uri(upload)
    elif source == '粘贴截图':
        image = paste_image(prefix + 'paste')
    else:
        sample = st.selectbox('选择示例', examples, format_func=lambda e: e['label'], key=prefix + 'sample')
        image = api.image(sample['url'])
    if image:
        st.image(image_bytes(image), caption='图片预览', width='stretch')
        st.caption('开始识别后图片会发送至配置的模型。请仅使用合成资料。')
        if st.button('开始识别', key=prefix + 'extract', type='primary'):
            with st.spinner('正在识别图片…'):
                result = api.post(base + '/records/extract', dict(kind=schema['kind'], date=day, image=image))
            draft.update(phase='review', image=image, review=result)


def _review(api, base, editor, draft, day, edit, prefix):
    schema, result = draft['schema'], draft['review']
    kind = schema['kind']
    specs = {f['key']: f for f in schema['catalog']}
    fields, labs = draft['fields'].copy(), draft['observations'].copy()
    st.markdown('**核对识别结果**')
    st.caption('勾选要填入的项目。与已有内容冲突的项目默认保留原值。')
    with st.expander('对照原图'):
        st.image(image_bytes(draft['image']), width='stretch')
    for warning in result.get('warnings', []):
        st.warning(warning)

    def checked(key, label, value, old=None):
        same = old == value
        hint = f'{old} → {value}' if old is not None and not same else value
        return st.checkbox(literal_label(f'{label} · {hint}') + ('（相同）' if same else ''), value=old is None,
                           key=prefix + 'choice:' + key, disabled=same)

    mismatch = result.get('date') and result['date'] != day
    confirmed, new_day = True, day
    if mismatch and kind == 'daily':
        other = result['date']
        st.warning(f'图片日期 {other} 与当前日期不同。')
        if not edit and st.button('切换到图片日期', key=prefix + 'switch'):
            target = _draft(api, base, editor, kind, other, None)
            target.update(phase='review', image=draft.pop('image'), review=draft.pop('review'))
            draft['phase'] = 'edit'
            editor['_next_day'] = other
            return
        confirmed = st.checkbox('仍填入 ' + day, key=prefix + 'confirm')
    elif mismatch:
        old_day = day if draft['record'] or draft.get('date_touched') else None
        if checked('date', '记录日期', result['date'], old_day):
            new_day = result['date']

    incoming = result.get('fields', {}).copy()
    rows = result.get('observations', [])
    if kind == 'medical' and (incoming or rows):
        incoming['source'] = '报告识别'
    imported = []
    for key, value in incoming.items():
        if key not in specs:
            continue
        spec = specs[key]
        old = field_value(spec, fields[key]) if key in fields else None
        if checked(key, spec['label'], field_value(spec, value), old):
            imported.append(key)
            fields[key] = value
    for i, row in enumerate(rows):
        match = next((j for j, old in enumerate(draft['observations']) if old.get('name') == row['name']
                      or (row.get('code') and old.get('code') == row['code'])), None)
        before = lab_value(draft['observations'][match]) if match is not None else None
        if checked(f'lab-{i}', row['name'], lab_value(row), before):
            if match is None:
                labs.append(row)
            else:
                labs[match] = row
    if not incoming and not rows and not mismatch:
        st.info('未识别到适用内容，请换图或手动填写。')
    if st.button('填入表单', key=prefix + 'apply', type='primary', disabled=not confirmed):
        if not imported and new_day == day and labs == draft['observations']:
            raise ValueError('请至少选择一项。')
        for key in imported:
            condition = specs[key].get('condition')
            if condition and condition not in fields.get('conditions', []):
                disease = specs['conditions']['options'][condition]
                raise ValueError(f"请同时勾选「已确诊疾病」中的{disease}，或取消「{specs[key]['label']}」。")
        if new_day != day:
            editor['_next_day'] = new_day
        draft['imported'].extend(imported)
        draft.update(phase='edit', fields=fields, observations=labs, token=uuid4().hex,
                     message='已预填，尚未保存。请核对后保存记录。')
        draft.pop('review')
        draft.pop('image')


def _structured(api, base, patient, editor, kind, edit, key):
    left, right = st.columns(2)
    options = KINDS['profile']
    kind = left.selectbox('记录类别', options, options.index(kind), format_func=KIND_LABELS.get,
                          key=key + 'kind', disabled=bool(edit))
    dates = editor.setdefault('_dates', {})
    if kind not in dates:
        current = edit or next((r for r in patient['records']
                                if kind == 'basic' and r.get('form') == 'basic'), None)
        dates[kind] = current['date'] if current else date.today().isoformat()
    date_key = key + kind + ':date'
    if '_next_day' in editor:
        st.session_state[date_key] = date.fromisoformat(editor.pop('_next_day'))
    with right:
        day = day_input('记录日期', dates[kind], date_key, disabled=bool(edit) and kind == 'daily')
    if not day:
        st.info('请选择记录日期。')
        return
    draft = _draft(api, base, editor, kind, day, edit)
    if dates[kind] != day:
        draft['date_touched'] = True
        dates[kind] = day
    if len(editor['_drafts']) > 1:
        st.caption('切回原类别和日期可继续编辑草稿。保存或退出时，其他未保存的草稿将清除。')
    prefix = f"{key}{kind}:{draft['token']}:"
    phase = draft['phase']
    # Give each mutually exclusive panel its own slot to clear all former widgets.
    panels = {name: st.empty() for name in ('edit', 'prefs', 'image', 'review')}
    if phase != 'edit':
        with panels[phase].container():
            if st.button('返回表单', key=prefix + 'back'):
                draft['phase'] = 'edit'
                for item in ('review', 'image', 'order'):
                    draft.pop(item, None)
            elif phase == 'prefs':
                _preferences(api, base, editor, draft, patient['catalog'], day, prefix + 'prefs:')
            elif phase == 'image':
                _import_image(api, base, draft, day, prefix + 'image:')
            else:
                _review(api, base, editor, draft, day, edit, prefix + 'review:')
        return phase != draft['phase']
    with panels['edit'].container():
        return _edit(api, base, patient, draft, kind, day, prefix)


def _edit(api, base, patient, draft, kind, day, prefix):
    if 'message' in draft:
        st.success(draft.pop('message'))
    image, prefs = st.columns(2)
    import_clicked = image.button('导入报告截图' if kind == 'medical' else '导入截图',
                                  icon=':material/image:', key=prefix + 'import')
    prefs_clicked = kind == 'daily' and prefs.button('自定义', icon=':material/tune:', key=prefix + 'prefs')
    if kind == 'daily' and draft['record']:
        st.caption('已读取当日记录。本次保存将更新同一天的记录。')
    fields = _fields(draft, patient['catalog'], prefix)
    if import_clicked or prefs_clicked:
        draft['phase'] = 'image' if import_clicked else 'prefs'
        return True
    count = len(fields) + len(draft['observations'])
    st.caption(f'已填 {count} 项' if count else '按需填写即可。')
    if st.button('保存记录', key=prefix + 'save', type='primary'):
        payload = dict(kind=kind, date=day, fields=fields)
        if kind == 'medical':
            payload['observations'] = draft['observations']
        notice = '档案已保存，打卡项目已更新' if kind == 'basic' else '记录已保存'
        _save(api, base, draft['record'], payload, notice)


def _quick(api, base, editor, advice, key):
    day = editor.setdefault('_today', date.today().isoformat())
    kind = advice['kind']
    foot = re.search('脚|足部|双足', advice['title'] + advice['body'])
    keys = {
        'plan': ['fbg', 'sleep', 'pbg', 'weight', 'sbp', 'dbp', 'med_taken'],
        'diet': ['staple', 'carbs', 'salt', 'water', 'high_fat_food'],
        'exercise': ['steps', 'exercise'],
    }[kind]
    phrases = {
        'plan': ['已查足部' if foot else '已测量血压', '已预约复诊', '已记录血糖'],
        'diet': ['按时吃饭', '吃了蔬菜', '未喝含糖饮料'],
        'exercise': ['已查足部', '未跑步', '已预约评估'] if foot else ['已散步', '已做拉伸', '已记录步数'],
    }[kind]
    st.caption(day)
    with st.expander(literal_label(advice['title']), expanded=True):
        sources = advice.get('sources', [])
        render_cited_text(advice['body'], sources, key)
        render_evidence(sources, key)
    if kind == 'exercise' and foot:
        st.warning('如果脚麻还未评估，先就医评估，暂不跑步或增加运动量。')
    with st.popover('重新读取'):
        st.warning('重新读取将放弃本次未保存的填写。')
        if st.button('确认重新读取', key=key + 'reload'):
            editor.pop('_today', None)
            editor.pop('_drafts', None)
            return True
    draft = _draft(api, base, editor, 'daily', day, None)
    current, schema = draft['record'], draft['schema']
    prefix = f"{key}:{day}:{draft['token']}:"
    visible = _visible(schema)
    note = visible.get('note')
    specs = [visible[k] for k in keys if k in visible]
    if not specs and not note:
        st.info('暂无可填项目。可在患者档案的日常记录中自定义显示备注或相关项目。')
        return
    st.markdown('**今天的实际情况**')
    st.caption(('按实际情况填写' if kind == 'plan' else '填写今天的累计值')
               + ('，留空保留原记录。' if current else '，只填知道的项目。'))
    saved = current['payload']['fields'] if current else {}
    values = draft['fields'].copy()
    rest = False
    if kind == 'exercise' and 'exercise' in visible:
        rest = st.checkbox('今日未运动', help='运动时长记为 0，不改步数。', key=prefix + 'rest')
        if rest:
            specs = [f for f in specs if f['key'] != 'exercise']
    _grid(specs, values, prefix, saved)
    draft['fields'] = values.copy()
    if rest:
        values['exercise'] = 0
    too_long = False
    if note:
        previous = saved.get('note', '')
        if previous:
            st.text('已记：' + previous)
        recorded = {s.strip() for s in re.split('[；;\n]', previous)}
        added = []
        for i, text in enumerate(phrases):
            if st.checkbox(text, disabled=text in recorded, key=prefix + f'phrase{i}'):
                added.append(text)
        extra = st.text_area('追加备注', placeholder='其他实际情况（选填）', height=80, key=prefix + 'extra').strip()
        if extra and extra != previous and extra not in recorded and extra not in added:
            added.append(extra)
        new_note = '；'.join(filter(None, [previous, *added]))
        st.caption(f"{len(new_note)} / {note['limit']}")
        too_long = len(new_note) > note['limit']
        if too_long:
            st.error('备注超出字数限制，请缩短本次补充或取消点选。已有备注不会被替换。')
        if new_note:
            values['note'] = new_note
    changes = {k: v for k, v in values.items() if v != saved.get(k)}
    st.caption(f'待保存 {len(changes)} 项' if changes else '尚无新增或修改')
    if st.button('保存打卡', type='primary', key=prefix + 'save', disabled=not changes or too_long):
        if date.today().isoformat() != day:
            raise ValueError('日期已改变，请重新读取今天的记录。')
        payload = dict(kind='daily', date=day, fields={**saved, **changes})
        _save(api, base, current, payload, '打卡已保存，可在「患者档案 → 日常记录」查看')


def render_editor(api, patient, kind, record=None, quick=False):
    """Render an editor scoped to one patient and one explicit opening of the dialog."""
    editor = st.session_state['editor']
    record = editor.setdefault('_original', record)
    base = f"/api/profiles/{patient['id']}"
    key = f"editor:{patient['id']}:{(record or {}).get('id', 'new')}:{editor['nonce']}:"
    panel, refresh = st.empty(), False
    with panel.container():
        title, cancel = st.columns([4, 1])
        title.subheader('今日打卡' if quick else ('编辑记录' if record else '新增记录'))
        try:
            if cancel.button('取消', key=key + 'cancel'):
                _close()
            elif quick:
                refresh = _quick(api, base, editor, record, key)
            elif kind in KINDS['advice'] or (record and not record.get('payload')):
                _note(api, base, kind, record, key)
            else:
                refresh = _structured(api, base, patient, editor, kind, record, key)
        except ValueError as exc:
            st.error(str(exc))
    if refresh or 'editor' not in st.session_state:
        panel.empty()
        st.rerun()
