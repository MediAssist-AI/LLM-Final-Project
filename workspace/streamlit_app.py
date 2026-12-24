"""Streamlit Community Cloud entry. Use --server.address 127.0.0.1 for the persistent local desk."""
import os
from pathlib import Path
import sys
from tempfile import TemporaryDirectory
from uuid import uuid4

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import streamlit as st

from workspace import demo, harness, openai_api
from workspace.server import ROOT as PROFILES
from workspace.st_api import Api, DATA, ensure_examples, format_time, paste_image
from workspace.st_chat import chat_busy, render_chat
from workspace.st_fields import literal_label
from workspace.st_intake import render_intake
from workspace.st_records import render_editor
from workspace.st_theme import asset, brand, style
from workspace.st_views import PAGES, begin_edit, confirm_removal, open_session, render_records


@st.cache_resource(show_spinner=False)
def _prepare_examples():
    ensure_examples()


@st.cache_resource(show_spinner=False)
def _local_backend(database, seed):
    return Api(database, seed=seed)


def _backend():
    """Only an explicitly loopback-bound server can use the shared local database."""
    _prepare_examples()
    state = st.session_state
    base, model, key = openai_api.settings()
    if st.get_option('server.address') in ('127.0.0.1', 'localhost', '::1'):
        state.channel = harness.model_label()
        database = Path(os.getenv('MEDIASSIST_DB', DATA / 'workspace.sqlite3')).resolve()
        return _local_backend(str(database), os.getenv('MEDIASSIST_SEED') == '1')
    if 'cloud_api' not in state:
        state.cloud_folder = TemporaryDirectory(prefix='mediassist-')
        path = Path(state.cloud_folder.name) / 'demo.sqlite3'
        state.cloud_api = Api(path, seed=True, model=_cloud_model)
    state.channel = model if _configured(base, model, key) else '离线演示 · 尚未配置模型'
    return state.cloud_api


def _configured(base, model, key):
    return bool(base and model and (key or 'deepseek.com' not in base))


def _cloud_model(*args):
    if not _configured(*openai_api.settings()):
        raise harness.RouterError('云端模型尚未配置。请在 Streamlit Secrets 中设置模型渠道和密钥。')
    return openai_api.request(*args)


def _enter(pid):
    state = st.session_state
    for key in ('sid', 'editor', 'removal', 'query', 'view', 'pane'):
        state.pop(key, None)
    state.update(pid=pid, page='profile', filter_text='', layout='双栏')


def _start_intake(sample=False):
    st.session_state.update(intake=uuid4().hex, intake_sample=sample,
                            intake_alias=st.session_state.get('alias', ''))


def _directory(api, profiles):
    with st.container(key='entrance'):
        cover, choices = st.columns([1, 1.14], gap='large', vertical_alignment='center')
        with cover:
            st.html(f'<div class="ma-cover">{brand()}<h1>健康工作台</h1>'
                    f'<p>整理患者档案，查阅医学原文，<br>在连续对话中了解健康建议。</p>'
                    f'<img class="herb" alt="" src="{asset("botany")}"></div>')
        with choices:
            st.subheader('选择患者' if profiles else '新建患者')
            if 'cloud_api' in st.session_state:
                st.caption('云端演示仅保存本次会话的更改。刷新页面后会新建独立档案。')
            if profiles:
                with st.container(height=146 if len(profiles) > 3 else 'content', border=False):
                    for p in profiles:
                        st.button(literal_label(p['name']), icon=':material/account_circle:', width='stretch',
                                  key='enter-' + p['id'], on_click=_enter, args=(p['id'],))
            if not any(p['id'] == demo.DEMO_ID for p in profiles):
                if st.button('体验合成档案 · 陈亦然', icon=':material/auto_stories:', width='stretch'):
                    _enter(api.seed())
                    st.rerun()
            st.button('用病历截图建档', type='primary', icon=':material/image:', width='stretch',
                      on_click=_start_intake)
            st.button('使用示例门诊病历', icon=':material/description:', width='stretch',
                      on_click=_start_intake, args=(True,))
            name = st.text_input('或手动新建 · 昵称', key='alias', max_chars=36, placeholder='例如 小禾')
            if st.button('新建并进入', icon=':material/add:', width='stretch'):
                _enter(api.post(PROFILES, {'name': name.strip()})['id'])
                st.rerun()
            if image := paste_image('directory-paste'):
                _start_intake()
                st.session_state.intake_image = image
                st.rerun()
            st.caption('仅供课程演示，请使用合成资料。对话和识别会将相关信息发送给所配置的模型。')


def _sidebar(api, patient):
    pid = patient['id']
    state = st.session_state
    with st.sidebar:
        st.html(brand())
        st.caption('当前患者')
        st.button(literal_label(patient['name']), key='switch', icon=':material/swap_horiz:',
                  help='切换或新建患者', width='stretch', on_click=_enter, args=(None,))
        if st.button('新建会话', icon=':material/add:', key='new_session', type='primary', width='stretch'):
            open_session(api.post(f'{PROFILES}/{pid}/sessions', {})['id'])
            st.rerun()
        st.caption('历史会话')
        sessions = patient['sessions']
        with st.container(height=290 if len(sessions) > 6 else 'content', border=False, gap='small'):
            for session in sessions:
                sid = session['id']
                selected = sid == state.sid
                icon = 'hourglass_top' if chat_busy(pid, sid) else 'chat_bubble'
                title = literal_label(session['title']) or '新会话'
                st.button(title, icon=f':material/{icon}:', help=format_time(session['updated']),
                          type='secondary' if selected else 'tertiary', width='stretch',
                          key='session-' + sid, on_click=open_session, args=(sid,))
        st.divider()
        if 'pane' not in state:
            state.pane = state.layout
        state.layout = st.radio('工作区', ['双栏', '资料', '对话'], key='pane',
                                horizontal=True, label_visibility='collapsed')
        st.caption('模型渠道')
        st.text(state.channel)
        st.caption('请勿录入真实病历。对话与识别会调用所配置的模型，回复仅供健康教育参考。')


def _change_page():
    state = st.session_state
    if state.page != state.view:
        state.update(page=state.view, filter_text='', query='')


def _workspace(api, patient):
    state = st.session_state
    if state.get('sid') not in {s['id'] for s in patient['sessions']}:
        state.sid = patient['sessions'][0]['id']
    confirmation, edit_panel, desk = st.empty(), st.empty(), st.empty()
    if state.get('removal'):
        with confirmation.container(key='confirmation', border=True):
            confirm_removal(api, patient)
        return
    if editor := state.get('editor'):
        with edit_panel.container(key='editor', border=True):
            st.text(patient['name'])
            render_editor(api, patient, editor['kind'], editor['record'], editor['quick'])
        return
    _sidebar(api, patient)
    pane = state.layout
    if pane == '双栏':
        records, chat = desk.columns([1.05, 1], gap='medium')
    else:
        records = chat = desk.container()
    if pane != '对话':
        with records, st.container(key='records'):
            if 'view' not in state:
                state.view = state.page
            st.radio('资料页', list(PAGES), format_func=PAGES.get, key='view', on_change=_change_page,
                     horizontal=True, label_visibility='collapsed')
            page = state.page
            if page == 'memory':
                search = st.container()
            else:
                search, action = st.columns([2.5, 1.2], vertical_alignment='center')
                daily = page == 'profile'
                action.button('今日打卡' if daily else '新增记录', type='primary', width='stretch',
                              icon=':material/sunny:' if daily else ':material/add:', on_click=begin_edit,
                              args=('daily' if daily else 'plan',))
            if 'query' not in state:
                state.query = state.filter_text
            state.filter_text = search.text_input('搜索当前页', key='query', max_chars=300,
                                  placeholder='搜索会话或摘要' if page == 'memory' else '搜索标题、内容或日期',
                                  icon=':material/search:', label_visibility='collapsed')
            with st.container(key='sheet', height=580 if pane == '双栏' else 'content', border=False):
                render_records(patient, page, state.filter_text)
    if pane != '资料':
        with chat, st.container(key='conversation', border=True):
            render_chat(api, patient, state.sid, state.page, state.filter_text)


def main():
    state = st.session_state
    st.set_page_config(page_title='知衡 MediAssist · 健康工作台', page_icon=':material/spa:',
                       layout='wide', initial_sidebar_state='auto')
    style()
    api = _backend()
    if 'pending_pid' in state:
        _enter(state.pop('pending_pid'))
    if message := state.pop('notice', None):
        st.toast(message, icon=':material/check_circle:')
    intake, desk, directory = st.empty(), st.empty(), st.empty()
    if 'intake' in state:
        with intake.container(key='editor', border=True):
            render_intake(api)
    elif pid := state.get('pid'):
        with desk.container():
            _workspace(api, api.get(f'{PROFILES}/{pid}'))
    else:
        with directory.container():
            _directory(api, api.get(PROFILES)['profiles'])


if __name__ == '__main__':
    try:
        main()
    except ValueError as exc:
        st.error(str(exc))
        st.button('重新加载', icon=':material/refresh:')
        st.button('返回患者列表', on_click=_enter, args=(None,))
