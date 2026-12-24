"""Integration tests for the real Streamlit entry point with private, disposable SQLite files."""
import os
import tempfile
import unittest
from datetime import date
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import patch

ENTRY = Path(__file__).resolve().parents[1] / 'workspace' / 'streamlit_app.py'


@unittest.skipUnless(find_spec('streamlit'), 'Streamlit is optional')
class WorkbenchTests(unittest.TestCase):
    def setUp(self):
        import streamlit as st
        from streamlit.testing.v1 import AppTest
        from workspace.st_api import Api

        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        database = Path(folder.name) / 'temporary.sqlite3'
        self.enterContext(patch.dict(os.environ, MEDIASSIST_DB=str(database), MEDIASSIST_SEED='0'))
        self.addCleanup(st.config.set_option, 'server.address', st.get_option('server.address'))
        st.config.set_option('server.address', '127.0.0.1')
        self.enterContext(patch('workspace.st_api.ensure_examples'))
        self.enterContext(patch('workspace.harness.request_model', side_effect=AssertionError('unexpected request')))
        self.api = Api(database)
        self.app = AppTest.from_file(str(ENTRY), default_timeout=20).run()
        self.check()

    def check(self):
        self.assertFalse(self.app.exception)
        self.assertFalse(self.app.error)

    def click(self, label):
        next(b for b in self.app.button if b.label == label).click().run()
        self.check()

    def page(self, name):
        self.app.radio(key='view').set_value(name).run()
        self.check()
        self.assertEqual(self.app.session_state['page'], name)

    def create(self, alias='合成患者'):
        self.app.text_input(key='alias').input(alias)
        self.click('新建并进入')
        self.person = '/api/profiles/' + self.app.session_state['pid']
        return self.person

    def test_switching_profiles_and_sessions(self):
        first = self.create()
        sid = self.app.session_state['sid']
        self.click('新建会话')
        self.assertNotEqual(sid, self.app.session_state['sid'])
        self.page('memory')
        self.app.radio(key='pane').set_value('资料').run()
        self.assertFalse(self.app.chat_input)
        self.app.button(key='open-' + sid).click().run()
        self.assertEqual(self.app.session_state['sid'], sid)
        self.assertEqual(self.app.radio(key='pane').value, '对话')
        self.app.radio(key='pane').set_value('双栏').run()
        self.app.button(key='forget-' + sid).click().run()
        self.click('取消')
        self.assertEqual(len(self.api.get(first)['sessions']), 2)
        for _ in range(2):
            self.click('删除会话')
            self.click('确认删除')
        self.assertEqual(len(self.api.get(first)['sessions']), 1)
        self.app.text_input(key='query').input('仅属于第一位').run()
        self.app.button(key='switch').click().run()
        other = self.create('另一个昵称')
        self.assertNotEqual(first, other)
        self.assertEqual(self.app.session_state['page'], 'profile')
        self.assertEqual(self.app.text_input(key='query').value, '')
        self.assertEqual(self.app.session_state['sid'], self.api.get(other)['sessions'][0]['id'])

    def test_advice_checkin_search_and_versioned_deletion(self):
        base = self.create()
        self.page('advice')
        self.app.button(key='add-diet').click().run()
        self.app.text_input[0].input('饮食计划')
        self.app.text_area[0].input('按时吃饭')
        self.click('保存记录')
        advice, = self.api.get(base)['records']
        self.click('去打卡')
        self.app.checkbox[0].check().run()
        self.click('保存打卡')
        records = self.api.get(base)['records']
        self.assertIn(advice, records)
        daily, = [r for r in records if r['kind'] == 'daily']
        self.assertEqual(daily['date'], date.today().isoformat())
        self.assertIn('按时吃饭', daily['payload']['fields']['note'])
        self.app.text_input(key='query').input('无此关键词').run()
        self.assertTrue(self.app.info)
        self.app.text_input(key='query').input('饮食').run()
        self.click('删除')
        self.api.put(base + '/records/' + advice['id'],
                     dict(kind='diet', title='另一窗口修改', date=advice['date'],
                          updated=advice['updated'], body='保留'))
        next(b for b in self.app.button if b.label == '确认删除').click().run()
        self.assertIn('已更新', self.app.error[0].value)
        self.click('取消')
        self.page('profile')
        self.assertEqual(self.app.text_input(key='query').value, '')
        self.page('advice')
        self.click('删除')
        self.click('确认删除')
        self.assertEqual(self.api.get(base)['records'], [daily])

    def test_demo_and_comparison_with_originals(self):
        self.click('体验合成档案 · 陈亦然')
        base = '/api/profiles/' + self.app.session_state['pid']
        self.api.post(base + '/records', dict(kind='medical', date='2026-03-15', fields={},
                      observations=[dict(name='HbA1c', value=8.1, unit='%', at='2026-03-12')]))
        self.app.run()
        self.check()
        self.assertTrue(any('同指标比较' in box.label for box in self.app.expander))
        self.assertTrue(any('下降 0.9 个百分点' in block.body for block in self.app.get('html')))
        self.assertTrue(any('采集 2026-03-12' in t.value for t in self.app.caption))
        self.assertGreaterEqual(len(self.app.get('popover')), 3)
        self.app.text_input(key='query').input('2026-03-15').run()
        self.assertEqual(sum(b.label == '编辑' for b in self.app.button), 1)
        self.assertFalse(any('同指标比较' in box.label for box in self.app.expander))

    def test_enter_intake_without_persisting_unsaved_alias(self):
        self.app.text_input(key='alias').input('合成昵称').run()
        self.click('用病历截图建档')
        intake = self.app.session_state['intake']
        self.assertEqual(self.app.session_state['intake:' + intake]['alias'], '合成昵称')
        self.click('取消')
        self.assertFalse(self.api.get('/api/profiles')['profiles'])

    def test_cloud_sessions_have_separate_databases_and_work_without_secrets(self):
        import streamlit as st
        from streamlit.testing.v1 import AppTest
        st.config.set_option('server.address', '0.0.0.0')
        with patch('workspace.openai_api.settings', return_value=('', '', '')):
            self.app = AppTest.from_file(str(ENTRY), default_timeout=20).run()
            self.addCleanup(self.app.session_state['cloud_folder'].cleanup)
            self.create('仅第一位访客可见')
            self.app.run()
            self.check()
            first = self.app.session_state['cloud_api']
            second_app = AppTest.from_file(str(ENTRY), default_timeout=20).run()
            self.assertFalse(second_app.exception)
            self.addCleanup(second_app.session_state['cloud_folder'].cleanup)
            second = second_app.session_state['cloud_api']
            self.assertNotEqual(first.database, second.database)
            self.assertEqual(len(first.get('/api/profiles')['profiles']), 2)
            self.assertEqual(len(second.get('/api/profiles')['profiles']), 1)
            self.assertFalse(self.api.get('/api/profiles')['profiles'])
            self.assertIn('离线演示', self.app.session_state['channel'])
            with self.assertRaisesRegex(ValueError, '云端模型尚未配置'):
                first.post(self.person + '/sessions/' + self.app.session_state['sid'] + '/chat',
                           {'text': '你好'})
