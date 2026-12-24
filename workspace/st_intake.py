"""Review a single outpatient screenshot before creating a patient or any records."""
from uuid import uuid4

import streamlit as st

from workspace.st_api import data_uri, image_bytes, paste_image
from workspace.st_fields import day_input, field, observations


def _close(prefix, *, replace=False):
    draft = st.session_state.pop(prefix)
    st.session_state.pop('intake')
    if replace:
        st.session_state.intake = uuid4().hex
        st.session_state.intake_alias = draft['alias']


def _preview(image):
    if image:
        st.image(image_bytes(image), width='stretch', caption='可点击图片右上角放大核对')


def _upload(api, draft, prefix):
    st.subheader('用病历截图建档')
    choose, preview = st.columns([5, 6], gap='large')
    with choose:
        st.write('截取一次完整的就诊记录，尽量包含就诊日期、既往史、诊断和检查结果。')
        st.caption('请仅使用合成数据。开始识别后，截图将发送给已配置的模型。确认建档前不会写入档案。')
        # Fresh inputs after each selection prevent a stale upload or clipboard
        # value from overriding a newer sample when a different button reruns.
        key = f"{prefix}:source:{draft['revision']}"
        upload = st.file_uploader('选择截图 · PNG / JPEG，最大 4 MB', type=['png', 'jpg', 'jpeg'],
                                  key=key + ':file')
        example = st.button('使用示例门诊病历', key=key + ':example', icon=':material/article:')
        try:
            pasted = paste_image(key + ':paste')
            sample = draft.pop('sample', False)
            if upload or pasted or example or sample:
                draft['image'] = data_uri(upload) if upload else pasted or api.image('/examples/outpatient.png')
                draft['revision'] += 1
                draft.pop('failed', None)
                draft.pop('error', None)
                st.rerun()
        except ValueError as exc:
            draft.update(image=None, error=str(exc), revision=draft['revision'] + 1)
            st.rerun()
        if draft.get('error'):
            st.error(draft['error'])
        cancel, start = st.columns(2)
        cancel.button('取消', key=prefix + ':cancel', on_click=_close, args=(prefix,))
        start.button('重试识别' if draft.get('failed') else '开始识别', type='primary',
                     key=prefix + ':extract', disabled=not draft['image'], width='stretch',
                     on_click=draft.update, kwargs={'extract': True})
    with preview:
        _preview(draft['image'])


def _fields(specs, review, active, prefix):
    # Preserve edits and exclusions across temporary changes to the disease list.
    skipped = review.setdefault('skipped', set())
    values = review['fields']
    kept = {}
    for spec in specs:
        key = spec['key']
        if key == 'conditions' or (spec.get('condition') and spec['condition'] not in active):
            continue
        check, editor = st.columns([1, 9], vertical_alignment='bottom')
        keep = check.checkbox('保留' + spec['label'], key=f'{prefix}:keep:{key}', value=key not in skipped,
                              label_visibility='collapsed')
        with editor:
            values[key] = field(spec, values[key], f'{prefix}:field:{key}')
        if keep:
            skipped.discard(key)
            if values[key] not in (None, '', []):
                kept[key] = values[key]
        else:
            skipped.add(key)
    return kept


def _review(api, draft, prefix):
    review = draft['review']
    catalogs, values = review['catalogs'], review['fields']
    basic, medical = ([s for s in catalogs[kind] if s['key'] in values] for kind in ('basic', 'medical'))
    conditions = next(s for s in catalogs['basic'] if s['key'] == 'conditions')
    st.subheader('核对建档资料')
    image, editor = st.columns([5, 6], gap='large')
    with image:
        _preview(draft['image'])
    with editor:
        nickname, visit = st.columns(2)
        draft['alias'] = nickname.text_input('昵称', value=draft['alias'], max_chars=36, key=prefix + ':name')
        with visit:
            day = day_input('就诊日期', review.get('date'), prefix + ':day')
        st.caption('请对照原图修改识别结果。取消勾选即可跳过，未识别的项目可以稍后补填。')
        for warning in review['warnings']:
            st.warning(warning)
        history, encounter = st.tabs([f'基础档案 · {len(basic)} 项',
                                      f"本次就诊 · {len(medical)} 项 · {len(review['observations'])} 条检验"])
        with history.container(height=400, border=False):
            active = field(conditions, values.get('conditions', []), prefix + ':conditions')
            st.caption('只保留本人已确诊的疾病，用于生成今日打卡。取消病种也会跳过对应病史。')
            profile = _fields(basic, review, active, prefix)
            if active:
                profile['conditions'] = active
        with encounter.container(height=400, border=False):
            st.caption('就诊信息和检查结果以「报告识别」归档，空白分区将跳过。')
            fields = _fields(medical, review, active, prefix)
            labs = observations(review, prefix)
        replace, cancel, save = st.columns([2, 2, 4])
        replace.button('换一张', key=prefix + ':replace', on_click=_close, args=(prefix,), kwargs={'replace': True})
        cancel.button('取消', key=prefix + ':cancel', on_click=_close, args=(prefix,))
        if save.button('确认建档并进入', key=prefix + ':confirm', type='primary', width='stretch'):
            name = draft['alias'].strip()
            if not name or not day:
                st.error('请填写昵称和就诊日期。')
                return
            try:
                patient = api.post('/api/intake', dict(confirm=True, name=name, date=day,
                                                       basic=profile, medical=fields, observations=labs))
            except ValueError as exc:
                st.error(str(exc))
                return
            st.session_state.pending_pid = patient['id']
            st.session_state.notice = '已建档，可在「今日打卡」查看对应项目'
            _close(prefix)


def render_intake(api):
    """The shell starts each intake with a fresh nonce, optionally preloading an image."""
    state = st.session_state
    prefix = f'intake:{state.intake}'
    if prefix not in state:
        alias = (state.pop('intake_alias', '') or '').strip() or f'患者 · {uuid4().hex[:4]}'
        state[prefix] = dict(alias=alias[:36], image=state.pop('intake_image', None),
                             sample=state.pop('intake_sample', False), revision=0)
    draft = state[prefix]
    if draft.pop('extract', False):
        try:
            with st.spinner('正在识别病历，请稍候…'):
                draft['review'] = api.post('/api/intake/extract', {'image': draft['image']})
        except ValueError as exc:
            draft.update(failed=True, error=str(exc))
    if 'review' not in draft:
        _upload(api, draft, prefix)
        return
    panel = st.empty()
    with panel.container():
        _review(api, draft, prefix)
    if 'intake' not in state:
        panel.empty()
        st.rerun()
