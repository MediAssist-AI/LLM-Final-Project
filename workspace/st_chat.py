"""Streamlit conversation view. All decisions and model calls go through the workspace API."""
import json
import re
from concurrent.futures import ThreadPoolExecutor
from html import escape
from urllib.parse import urlsplit

import streamlit as st

from workspace.st_api import KINDS as KIND_LABELS, data_uri, format_time, image_bytes, paste_image
from workspace.st_fields import field_value, lab_value
from workspace.st_theme import asset
from workspace.store import KINDS

SUGGESTIONS = (
    '请结合病史和最近一次门诊，用我能听懂的话分析我的情况。哪些有记录，哪些还不清楚？先不提建议。',
    '请结合我的档案给我一套有依据的健康建议。',
    '这次的糖化血红蛋白，跟上次比怎么样？',
)
STATUS = {'pending': '待确认', 'approved': '已同意', 'rejected': '已拒绝', 'stale': '已失效，请重新生成'}
REFERENCE = re.compile(r'\[?(doc\d+-p\d+-c\d+)\]?', re.I)
_WORKERS = ThreadPoolExecutor(max_workers=4, thread_name_prefix='mediassist-chat')


def _esc(value):
    return escape('' if value is None else str(value))


def _source(source, index):
    title = _esc(source.get('title') or '医学文献')
    url = source.get('url') or ''
    try:
        parts = urlsplit(url)
        if parts.scheme in ('http', 'https') and parts.hostname:
            title = (f'<a href="{_esc(url)}" target="_blank" rel="noopener noreferrer" '
                     f'referrerpolicy="no-referrer">{title} ↗</a>')
    except ValueError:
        pass  # A malformed link must not hide the local passage.
    page = f" · 第 {_esc(source['page'])} 页" if source.get('page') is not None else ''
    info = ' · '.join(_esc(source.get(k)) for k in ('organization', 'id') if source.get(k))
    return (f'<div style="font-size:.9rem;line-height:1.65;overflow-wrap:anywhere">'
            f'<strong>[{index}] {title}</strong>{page}<br><small>{info}</small>'
            f'<div style="white-space:pre-wrap">原文：{_esc(source.get("text"))}</div></div>')


def _cited_html(text, sources):
    """Escape first. Only matched local IDs can open passages, including inside cards."""
    refs = {row['id'].lower(): (n, row) for n, row in enumerate(sources or (), 1)}

    def cite(match):
        ref = refs.get(match[1].lower())
        if not ref:
            return match[0]
        n, source = ref
        return (f'<details style="display:inline-block;vertical-align:baseline;max-width:100%">'
                f'<summary style="list-style:none;cursor:pointer;color:#126854;background:#e3f2eb;'
                f'border-radius:.4rem;padding:0 .3rem;margin:0 .12rem;font-weight:600;font-size:.79rem;'
                f'width:fit-content" title="{_esc(source.get("title"))}" aria-label="查看原文 {n}">[{n}]</summary>'
                f'<div style="padding:.65rem;border-left:3px solid #5ca68f;margin:.4rem 0;'
                f'white-space:normal;font-weight:normal">{_source(source, n)}</div></details>')

    bold = re.sub(r'\*\*([^*\n]+)\*\*', r'<strong>\1</strong>', _esc(text))
    return REFERENCE.sub(cite, bold)


def render_cited_text(text, sources, key):
    # Native HTML disclosure puts the passage at the cited sentence. Closing it
    # returns to the same text, including when the evidence list is collapsed.
    st.html(f'<div id="body-{_esc(key)}" style="white-space:pre-wrap;line-height:1.75;overflow-wrap:anywhere">'
            f'{_cited_html(text, sources)}</div>')


def render_evidence(sources, key):
    if sources:
        with st.expander(f'医学原文出处 · {len(sources)}', icon=':material/menu_book:'):
            for n, row in enumerate(sources, 1):
                if n > 1:
                    st.divider()
                st.html(f'<section id="source-{_esc(key)}-{n}">{_source(row, n)}</section>')
            st.html(f'<a href="#body-{_esc(key)}">↑ 返回引用处</a>')


def _field_changes(before, after, catalog):
    """Show only changed structured fields, including removed disease-specific values."""
    old, new = before.get('fields', {}), after['fields']
    for key in dict.fromkeys([*old, *new]):
        spec = catalog.get(key, {})
        original = field_value(spec, old[key]) if key in old else None
        updated = field_value(spec, new[key]) if key in new else None
        if original != updated:
            yield spec.get('label', key), original, updated

    def labs(payload):
        return '\n'.join(f"{row['name']}：{lab_value(row)}" for row in payload.get('observations', ())) or None

    previous, current = labs(before), labs(after)
    if previous != current:
        yield '检查结果', previous, current


def _proposal_html(proposal, catalog, sources):
    before = proposal.get('before') or {}
    after = proposal['after']
    kind = after['kind']
    label = KIND_LABELS.get(kind, kind)
    status = STATUS[proposal['status']]
    if not before and kind in KINDS['advice']:
        return (f'<strong>{_esc(label)}</strong> · {_esc(after["date"])} · {status}'
                f'<div style="font-weight:600;margin:.5rem 0">{_esc(after["title"])}</div>'
                f'<div style="white-space:pre-wrap">{_cited_html(after["body"], sources)}</div>')

    title = '建议修改记录' if before else '建议新增记录'
    rows = [('类别', KIND_LABELS.get(before.get('kind')), label),
            ('日期', before.get('date'), after['date']), ('标题', before.get('title'), after['title'])]
    if after.get('payload'):
        rows.extend(_field_changes(before.get('payload') or {}, after['payload'], catalog))
    else:
        rows.append(('内容', before.get('body'), after['body']))

    def change(name, old, new):
        def fmt(value):
            if name == '内容' and kind in KINDS['advice']:
                return _cited_html(value, sources)
            return _esc(value)

        value = fmt(new) if new is not None else '移除'
        if old != new:
            value = f'<span style="color:#106950">{value}</span>'
            if old is not None:
                value = f'<del style="color:#8d5d51">{fmt(old)}</del> → {value}'
        return f'<dt style="color:#59716b">{_esc(name)}</dt><dd style="margin:0;white-space:pre-wrap">{value}</dd>'

    return (f'<strong>{title}</strong> · {status}'
            f'<dl style="display:grid;grid-template-columns: minmax(4em,24%) 1fr;gap:.4rem .8rem;'
            f'margin:.65rem 0 0;font-size:.92rem;overflow-wrap:anywhere">'
            f'{"".join(change(*row) for row in rows)}</dl>')


def _proposal(api, url, proposal, catalog, sources):
    with st.container(border=True):
        st.html(_proposal_html(proposal, catalog, sources))
        if proposal['status'] != 'pending':
            return
        endpoint = f"{url}/proposals/{proposal['id']}"
        left, right = st.columns(2)
        reject = left.button('拒绝', key=f'reject:{endpoint}', width='stretch')
        approve = right.button('同意写入', key=f'approve:{endpoint}', type='primary', width='stretch')
        if reject or approve:
            try:
                api.post(endpoint, {'approve': approve})
                st.session_state['notice'] = '已同意写入' if approve else '已拒绝'
            except ValueError as exc:
                st.session_state[f'chat-error:{url}'] = str(exc)
            # Refresh both panes even on a stale proposal from another tab.
            st.rerun()


def _message(api, url, message, catalog):
    assistant = message['role'] == 'assistant'
    with st.chat_message('assistant' if assistant else 'user',
                         avatar=':material/spa:' if assistant else ':material/person:'):
        label = '知衡' if assistant else '我'
        if message.get('created'):
            label += '　' + format_time(message['created'])[5:]
        if message.get('has_image'):
            label += '　·　报告图片'
        st.caption(label)
        if not assistant:
            st.html(f'<div style="white-space:pre-wrap;overflow-wrap:anywhere">{_esc(message["text"])}</div>')
            return
        key, sources = message['id'], message.get('sources', ())
        render_cited_text(message['text'], sources, key)
        if tools := message.get('tools'):
            with st.expander(f'工具调用 · {len(tools)}', icon=':material/build:'):
                for event in tools:
                    detail = event.get('detail')
                    if not isinstance(detail, str):
                        detail = json.dumps(detail, ensure_ascii=False, indent=2)
                    st.html(f'<strong>{_esc(event["name"])}</strong>'
                            f'<div style="white-space:pre-wrap;overflow-wrap:anywhere">{_esc(detail)}</div>')
        for proposal in message.get('proposals', ()):
            _proposal(api, url, proposal, catalog, sources)
        render_evidence(sources, key)


def _url(pid, sid):
    return f'/api/profiles/{pid}/sessions/{sid}'


def chat_busy(pid, sid):
    job = st.session_state.get('chat_jobs', {}).get(_url(pid, sid))
    return bool(job and not job['future'].done())


@st.fragment(run_every=0.8)
def _wait_for_replies(active_url):
    """Refresh the sidebar even after switching conversations. Never show another patient's draft."""
    jobs = st.session_state['chat_jobs']
    completed = [url for url, job in jobs.items() if job['future'].done()]
    for url in completed:
        job = jobs.pop(url)
        try:
            job['future'].result()
        except ValueError as exc:
            st.session_state[f'chat-draft:{url}'] = job['text']
            hint = ' 如需重试，请重新选择图片。' if job['has_image'] else ''
            st.session_state[f'chat-error:{url}'] = f'本轮未保存。{exc}{hint}'
    if completed:
        st.rerun()  # Reload session titles, message history and memory from the same API.
    if active_url in jobs:
        st.status('知衡正在生成回复…', state='running')


def _welcome(url):
    st.html(f'<div style="text-align:center"><img src="{asset("botany")}" width="148" alt="">'
            '<div style="font-size:1.3rem;font-weight:600">今天想了解什么？</div>'
            '<small>可以从一个问题开始，也可以让我协助整理档案。写入前会请你确认。</small></div>')
    for n, prompt in enumerate(SUGGESTIONS):
        if st.button(prompt, key=f'suggest:{url}:{n}', icon=':material/north_east:', width='stretch'):
            st.session_state[f'chat-draft:{url}'] = prompt


def _composer(api, url, page, filter_text):
    # Reset both upload and paste widgets together on remove or submit, while
    # keeping the chat_input key stable so attachment changes don't clear text.
    generation = f'attachment-version:{url}'
    version = st.session_state.setdefault(generation, 0)
    attach_key = f'{url}:{version}'
    image = None
    image_only = False
    invalid = False
    with st.popover('上传报告', icon=':material/add_photo_alternate:',
                    help='选择或粘贴一张 PNG 或 JPEG 图片，最大 4 MB'):
        upload = st.file_uploader('报告图片 · PNG / JPEG，最大 4 MB', type=['png', 'jpg', 'jpeg'],
                                  key=f'upload:{attach_key}')
        try:
            pasted = paste_image(f'paste:{attach_key}')
            if pasted and upload is not None:
                st.caption('将使用上传的文件。移除文件后可使用粘贴的图片。')
            image = data_uri(upload) if upload is not None else pasted
        except ValueError as exc:
            st.error(str(exc))
            invalid = True
    question = f'question:{url}'
    if (draft := st.session_state.pop(f'chat-draft:{url}', None)) is not None:
        st.session_state[question] = draft
    text = st.chat_input('输入问题，Shift + Enter 换行…', key=question, max_chars=6000, disabled=invalid)
    attachment = st.empty()
    if image:
        preview, send, clear = attachment.columns([1, 2, 1.5], vertical_alignment='center')
        preview.image(image_bytes(image), width=76)
        image_only = send.button('仅发送图片', key=f'image-only:{attach_key}', width='stretch')
        if clear.button('移除图片', key=f'clear:{attach_key}', width='stretch'):
            st.session_state[generation] += 1
            attachment.empty()
            st.rerun()
    if invalid and attachment.button('移除无效图片', key=f'clear:{attach_key}'):
        st.session_state[generation] += 1
        attachment.empty()
        st.rerun()
    if invalid or (text is None and not image_only):
        return
    text = (text or '').strip()
    if not text and not image:
        st.warning('请输入问题或上传报告。')
        return
    payload = {'text': text, 'page': page, 'filter': filter_text}
    if image:
        payload['image'] = image
    # The API owns image validation, the tool loop, consent and optimistic locking.
    # Keep only text and a flag while waiting, never a second copy of the report.
    jobs = st.session_state['chat_jobs']
    future = _WORKERS.submit(api.post, url + '/chat', payload)
    jobs[url] = dict(future=future, text=text, has_image=bool(image))
    st.session_state[generation] += 1
    attachment.empty()
    st.rerun()


def render_chat(api, patient, sid, page, filter_text):
    url = _url(patient['id'], sid)
    jobs = st.session_state.setdefault('chat_jobs', {})
    job = jobs.get(url)
    st.html(f'<div style="display:flex;align-items:center;gap:.55rem;font-size:1.25rem;font-weight:600">'
            f'<img src="{asset("mark")}" width="26" alt="">知衡</div>')
    try:
        messages = api.get(url)['messages']
    except ValueError as exc:
        st.error(str(exc))
        if st.button('重新读取会话', key=f'retry:{url}'):
            st.rerun()
        return
    # Streamlit automatically scrolls a fixed-height chat_message container to the latest turn.
    with st.container(height=476, border=False, key=f'history:{url}'):
        if not messages and not job:
            _welcome(url)
        for message in messages:
            _message(api, url, message, patient['catalog'])
        if job and not job['future'].done():
            _message(api, url, {'role': 'user', 'text': job['text'], 'has_image': job['has_image']},
                     patient['catalog'])
    if error := st.session_state.pop(f'chat-error:{url}', None):
        st.error(error)
    composer = st.empty()
    if job:
        composer.chat_input('正在生成回复…', key=f'busy:{url}', disabled=True)
    else:
        with composer.container():
            _composer(api, url, page, filter_text)
    # Consume input before refreshing a completed background session.
    if jobs:
        _wait_for_replies(url)
