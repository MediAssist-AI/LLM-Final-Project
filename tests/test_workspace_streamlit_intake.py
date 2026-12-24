"""Offline intake UI regression tests with the real workspace API and an isolated SQLite file."""
import tempfile
import unittest
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import Mock, patch


APP = """
import streamlit as st
from workspace.st_intake import render_intake

if 'intake' in st.session_state:
    render_intake(st.session_state.api)
else:
    st.text(st.session_state.get('notice', '已取消'))
"""


@unittest.skipUnless(find_spec('streamlit'), 'Streamlit is optional')
class IntakeTests(unittest.TestCase):
    def setUp(self):
        from PIL import Image
        from streamlit.testing.v1 import AppTest
        from workspace.st_api import Api

        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        # The image still travels through the sample route and image validation,
        # without depending on an installed Chinese font to render the fixture.
        image = patch('workspace.demo.outpatient_image', return_value=Image.new('RGB', (16, 16)))
        image.start()
        self.addCleanup(image.stop)
        self.row = dict(name='糖化血红蛋白', unit='%', value=8.1, ref_low=0, ref_high=6,
                        flag='H', ref_text='0-6', at='2026-03-12', code='4548-4')
        self.extracted = dict(conditions=['E11', 'I10'], gender='男', dm_since='2018-04', htn_since='2015-09',
                              visit_type='门诊', sbp=130, date='2026-03-12', observations=[self.row])
        self.model = Mock(return_value=[dict(type='tool_use', name='fill', input=self.extracted)])
        self.api = Api(Path(folder.name) / 'intake.sqlite3', model=self.model)
        self.app = AppTest.from_string(APP, default_timeout=10)
        self.app.session_state['api'] = self.api
        self.app.session_state['intake'] = 'test'
        self.app.session_state['intake_alias'] = '合成门诊'
        self.app.session_state['intake_sample'] = True
        self.app.run()
        self.assertFalse(self.app.exception)
        self.model.assert_not_called()

    def click(self, label):
        next(b for b in self.app.button if b.label == label).click().run()
        self.assertFalse(self.app.exception)

    def test_review_then_confirm(self):
        self.click('开始识别')
        self.assertFalse(self.api.get('/api/profiles')['profiles'])
        app = self.app
        app.checkbox(key='intake:test:keep:gender').uncheck()
        app.text_input(key='intake:test:field:dm_since').set_value('2019-01')
        app.text_input(key='intake:test:field:htn_since').set_value('invalid')
        self.click('确认建档并进入')
        self.assertIn('高血压确诊年月', app.error[0].value)
        self.assertFalse(self.api.get('/api/profiles')['profiles'])
        app.multiselect(key='intake:test:conditions').set_value(['E11']).run()
        self.assertNotIn('高血压确诊年月', [w.label for w in app.text_input])
        self.click('确认建档并进入')
        self.assertNotIn('intake', app.session_state)
        self.assertNotIn('intake:test', app.session_state)
        patient = self.api.get('/api/profiles/' + app.session_state['pending_pid'])
        self.assertEqual(patient['name'], '合成门诊')
        basic, visit = sorted(patient['records'], key=lambda r: r['kind'])
        self.assertEqual(basic['payload']['fields'], dict(conditions=['E11'], dm_since='2019-01'))
        self.assertEqual(visit['payload']['fields'], dict(visit_type='门诊', sbp=130, source='报告识别'))
        self.assertEqual(visit['payload']['observations'], [self.row])
        self.model.assert_called_once()

    def test_missing_date_replace_and_cancel(self):
        del self.extracted['date']
        self.click('开始识别')
        self.assertTrue(self.app.warning)
        self.click('移除项目')
        self.assertFalse(self.app.session_state['intake:test']['review']['observations'])
        self.click('确认建档并进入')
        self.assertIn('就诊日期', self.app.error[0].value)
        self.click('换一张')
        self.assertNotIn('intake:test', self.app.session_state)
        self.assertTrue(next(b for b in self.app.button if b.label == '开始识别').disabled)
        self.click('取消')
        self.assertNotIn('intake', self.app.session_state)
        self.assertFalse(self.api.get('/api/profiles')['profiles'])

    def test_retry_uses_the_same_image_without_creating_a_patient(self):
        from workspace.harness import RouterError

        self.model.side_effect = [RouterError('测试识别失败'), self.model.return_value]
        self.click('开始识别')
        self.assertIn('测试识别失败', self.app.error[0].value)
        self.click('重试识别')
        self.assertFalse(self.app.error)
        self.assertEqual(self.model.call_count, 2)
        self.assertEqual(self.model.call_args_list[0], self.model.call_args_list[1])
        self.click('取消')
        self.assertNotIn('intake:test', self.app.session_state)
        self.assertFalse(self.api.get('/api/profiles')['profiles'])
