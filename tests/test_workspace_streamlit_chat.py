"""Exercise the Streamlit conversation through the same offline API as the web demo."""
import tempfile
import unittest
from concurrent.futures import wait
from importlib.util import find_spec
from pathlib import Path
from threading import Event
from unittest.mock import Mock, patch


APP = """
import streamlit as st
from workspace.st_chat import render_chat, chat_busy

api = st.session_state.api
patient = api.get(st.session_state.profile)
sid = st.session_state.sid
st.session_state.busy = chat_busy(patient['id'], sid)
with st.container():
    render_chat(api, patient, sid, 'advice', '随访')
"""


@unittest.skipUnless(find_spec('streamlit'), 'Streamlit is optional')
class ChatTests(unittest.TestCase):
    def setUp(self):
        from streamlit.testing.v1 import AppTest
        from workspace.st_api import Api

        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.model = Mock(return_value=[{'type': 'text', 'text': '这是模拟回复。'}])
        self.api = Api(Path(folder.name) / 'chat.sqlite3', model=self.model)
        self.profile = '/api/profiles/' + self.api.post('/api/profiles', {'name': '虚构患者'})['id']
        self.sid = self.api.get(self.profile)['sessions'][0]['id']
        self.url = self.profile + '/sessions/' + self.sid
        self.app = AppTest.from_string(APP, default_timeout=10)
        self.app.session_state['api'] = self.api
        self.app.session_state['profile'] = self.profile
        self.app.session_state['sid'] = self.sid
        self.app.run()
        self.assertFalse(self.app.exception)

    def finish(self):
        jobs = self.app.session_state['chat_jobs']
        if jobs:
            _, incomplete = wait([j['future'] for j in jobs.values()], timeout=5)
            self.assertFalse(incomplete)
            self.app.run()  # AppTest has no browser timer to fire the fragment.
        self.assertFalse(self.app.exception)
        self.assertFalse(self.app.session_state['chat_jobs'])

    def test_prefill_navigation_and_no_duplicate_sends(self):
        started, release = Event(), Event()

        def slow_reply(*args):
            started.set()
            release.wait(timeout=5)
            return self.model.return_value

        self.model.side_effect = slow_reply
        other = self.api.post(self.profile + '/sessions', {})['id']
        prompt = self.app.button[0].label
        self.app.button[0].click().run()
        self.assertEqual(self.app.chat_input[0].proto.value, prompt)
        self.model.assert_not_called()
        try:
            self.app.chat_input[0].set_value(prompt).run()
            self.assertTrue(started.wait(timeout=3))
            self.assertTrue(self.app.session_state['busy'])
            self.assertTrue(self.app.chat_input[0].disabled)
            self.app.session_state['sid'] = other
            self.app.run()
            self.assertFalse(self.app.session_state['busy'])
            self.assertFalse(self.app.chat_message)
        finally:
            release.set()
        self.app.session_state['sid'] = self.sid
        self.finish()
        self.model.assert_called_once()
        system = self.model.call_args.args[0]
        self.assertIn('"页面":"advice"', system)
        self.assertIn('"筛选":"随访"', system)
        self.assertEqual(len(self.app.chat_message), 2)
        self.assertEqual(self.api.get(self.url)['messages'][0]['text'], prompt)

    def test_proposal_only_saved_after_approval(self):
        step = [dict(type='tool_use', name='profile', id='daily',
                     input=dict(mode='write', kind='daily', fields={'steps': 1500}))]
        reply = [dict(type='text', text='请确认。')]
        self.model.side_effect = [step, reply, step, reply]
        for action, status in [('拒绝', 'rejected'), ('同意写入', 'approved')]:
            self.app.chat_input[0].set_value('请记录今天走了 1500 步').run()
            self.finish()
            self.assertFalse(self.api.get(self.profile)['records'])
            # Streamlit 1.50's AppTest classifies expanders with icons as status blocks.
            self.assertTrue(any('工具调用' in e.label for e in [*self.app.expander, *self.app.status]))
            self.assertTrue(any('1500' in h.proto.body for h in self.app.get('html')))
            next(b for b in self.app.button if b.label == action).click().run()
            self.assertFalse(self.app.exception)
            self.assertEqual(self.api.get(self.url)['messages'][-1]['proposals'][0]['status'], status)
        self.assertEqual(self.api.get(self.profile)['records'][0]['payload']['fields'], {'steps': 1500})

    def test_error_restores_draft_and_leaves_no_messages(self):
        from workspace.harness import RouterError

        self.model.side_effect = RouterError('测试模型离线')
        self.app.chat_input[0].set_value('测试草稿').run()
        self.finish()
        self.assertIn('测试模型离线', self.app.error[0].value)
        self.assertEqual(self.app.chat_input[0].proto.value, '测试草稿')
        self.assertFalse(self.api.get(self.url)['messages'])

    def test_advice_can_be_decided_individually_with_original_sources(self):
        from workspace import knowledge

        def tool(name, **data):
            return dict(type='tool_use', name=name, id=name + data.get('kind', ''), input=data)

        food = knowledge.search('healthy eating')[0]['id']
        exercise = knowledge.search('exercise')[0]['id']
        self.model.side_effect = [
            [tool('search', query='healthy eating')], [tool('read', source_id=food)],
            [tool('search', query='exercise')], [tool('read', source_id=exercise)],
            [tool('advice', mode='write', kind='plan', body=f'记录膳食 [{food}]'),
             tool('advice', mode='write', kind='diet', body=f'多吃蔬菜 [{food}]'),
             tool('advice', mode='write', kind='exercise', body=f'记录步数 [{exercise}]')],
            [dict(type='text', text=f'三张建议待确认 [{food}]')],
        ]
        self.app.chat_input[0].set_value('请给我健康建议').run()
        self.finish()
        html = ''.join(h.proto.body for h in self.app.get('html'))
        self.assertIn('查看原文 2', html)
        self.assertIn('返回引用处', html)
        approvals = [b for b in self.app.button if b.label == '同意写入']
        self.assertEqual(len(approvals), 3)
        approvals[2].click().run()
        self.assertFalse(self.app.exception)
        card, = self.api.get(self.profile)['records']
        self.assertEqual(card['kind'], 'exercise')
        self.assertEqual([s['id'] for s in card['sources']], [food, exercise])
        proposals = self.api.get(self.url)['messages'][-1]['proposals']
        self.assertEqual([p['status'] for p in proposals], ['pending', 'pending', 'approved'])

    def test_image_only_turn_uses_backend_default_question(self):
        from PIL import Image

        with patch('workspace.demo.outpatient_image', return_value=Image.new('RGB', (20, 20))):
            uri = self.api.image('/examples/outpatient.png')
        with patch('workspace.st_chat.paste_image', side_effect=lambda k: uri if k.endswith(':0') else None):
            self.app.run()
            next(b for b in self.app.button if b.label == '仅发送图片').click().run()
            self.finish()
        message = self.api.get(self.url)['messages'][0]
        self.assertTrue(message['has_image'])
        self.assertEqual(message['text'], '请提取这张报告的内容。')
        self.assertNotIn('image', message)
        self.assertFalse(any(b.label == '仅发送图片' for b in self.app.button))

    def test_citation_disclosure_and_field_diffs(self):
        from workspace.st_chat import _cited_html, _field_changes

        sources = [dict(id='doc1-p1-c1', title='A', text='first'),
                   dict(id='doc1-p1-c2', title='<B>', text='second', url='javascript:example')]
        html = _cited_html('**测试** <img> [DOC1-P1-C2] [doc9-p2-c1]', sources)
        for value in ('<strong>测试</strong>', '&lt;img&gt;', '查看原文 2', 'second', '[doc9-p2-c1]'):
            self.assertIn(value, html)
        self.assertNotIn('javascript:', html)
        old = dict(fields={'steps': 12, 'note': '旧备注'})
        new = dict(fields={'steps': 0}, observations=[dict(name='A', value=7, unit='%', ref_low=0, code='X')])
        changes = list(_field_changes(old, new, self.api.get(self.profile)['catalog']))
        self.assertEqual(len(changes), 3)
        self.assertIn('0', changes[0][2])
        self.assertIsNone(changes[1][2])
        self.assertIn('参考 0～', changes[2][2])
        self.assertIn('编码 X', changes[2][2])
