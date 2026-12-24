"""Offline editor regressions using real Flask routes and a temporary SQLite file."""
import tempfile
import unittest
from datetime import date, timedelta
from importlib.util import find_spec
from pathlib import Path
from unittest.mock import Mock, patch


APP = """
import streamlit as st
from workspace.st_records import render_editor

state = st.session_state
if 'editor' in state:
    args = state.editor
    render_editor(state.api, state.api.get(state.profile), args['kind'], args['record'], args['quick'])
else:
    st.text(state.get('notice', '已取消'))
"""


def widget(widgets, label):
    return next(w for w in widgets if w.label == label)


@unittest.skipUnless(find_spec('streamlit'), 'Streamlit is optional')
class RecordTests(unittest.TestCase):
    def setUp(self):
        from workspace.st_api import Api

        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.model = Mock()
        self.api = Api(Path(folder.name) / 'records.sqlite3', model=self.model)
        self.profile = '/api/profiles/' + self.api.post('/api/profiles', {'name': '合成示例'})['id']
        self.today = date.today().isoformat()

    def open_editor(self, kind, record=None, quick=False):
        from streamlit.testing.v1 import AppTest

        app = self.app = AppTest.from_string(APP, default_timeout=10)
        app.session_state['api'] = self.api
        app.session_state['profile'] = self.profile
        app.session_state['editor'] = dict(nonce='test', kind=kind, record=record, quick=quick)
        app.run()
        self.assertFalse(app.exception)
        return app

    def click(self, label):
        widget(self.app.button, label).click().run()
        self.assertFalse(self.app.exception)

    def records(self):
        return self.api.get(self.profile)['records']

    def test_conditions_mutually_exclusive_none_and_deselection(self):
        app = self.open_editor('basic')
        app.multiselect[0].select('E11').run()
        widget(app.text_input, '糖尿病确诊年月').set_value('2019-05')
        widget(app.multiselect, '家族史').select('无').run()
        widget(app.multiselect, '家族史').select('高血压').run()
        self.click('保存记录')
        record, = self.records()
        self.assertEqual(record['payload']['fields'], dict(conditions=['E11'], dm_since='2019-05', family=['高血压']))
        app = self.open_editor('basic', record)
        app.multiselect[0].unselect('E11').run()
        self.assertIn('糖尿病确诊年月', app.warning[0].value)
        self.click('保存记录')
        self.assertEqual(self.records()[0]['payload']['fields'], dict(conditions=[], family=['高血压']))

    def test_daily_preferences_and_date_switch_keep_pending_edits(self):
        self.api.put(self.profile + '/prefs', dict(hidden=['fbg']))
        app = self.open_editor('daily')
        widget(app.number_input, '体重 · kg').set_value(70.5)
        self.click('自定义')
        widget(app.selectbox, '饮水量显示位置').select('hidden').run()
        next(b for b in app.button if b.help == '下移体重').click().run()
        self.click('保存设置')
        prefs = self.api.get(self.profile)['prefs']
        self.assertEqual(set(prefs['hidden']), {'fbg', 'water'})
        self.assertEqual(prefs['order'][:2], ['steps', 'weight'])
        app.date_input[0].set_value(date.today() - timedelta(days=1)).run()
        self.assertIsNone(widget(app.number_input, '体重 · kg').value)
        app.date_input[0].set_value(date.today()).run()
        self.assertEqual(widget(app.number_input, '体重 · kg').value, 70.5)
        self.click('保存记录')
        self.assertEqual(self.records()[0]['payload']['fields'], {'weight': 70.5})

    def test_stale_update_does_not_overwrite_newer_version(self):
        url = self.profile + '/records'
        self.api.post(url, dict(kind='daily', date=self.today, fields=dict(steps=1234)))
        record, = self.records()
        app = self.open_editor('daily', record)
        self.api.put(url + '/' + record['id'], dict(kind='daily', date=self.today, fields=dict(steps=5000),
                                                   updated=record['updated']))
        widget(app.number_input, '步数 · 步').set_value(2000).run()
        self.click('保存记录')
        self.assertIn('记录已更新', app.error[0].value)
        self.assertEqual(self.records()[0]['payload']['fields'], {'steps': 5000})

    def test_review_keeps_manual_value_and_report_metadata(self):
        from PIL import Image

        row = dict(name='HbA1c', value=7.2, unit='%', ref_text='4-6', ref_low=4.0, ref_high=6.0,
                   flag='H', code='4548-4', at='2026-06-11')
        data = dict(date='2026-06-12', institution='示例医院', department='检验科', observations=[row])
        self.model.return_value = [dict(type='tool_use', name='fill', input=data)]
        app = self.open_editor('medical')
        widget(app.text_input, '医疗机构').set_value('自填医院')
        self.click('导入报告截图')
        with patch('workspace.demo.followup_image', return_value=Image.new('RGB', (16, 16))):
            app.radio[0].set_value('试用示例').run()
            self.model.assert_not_called()
            self.click('开始识别')
        conflict = next(b for b in app.checkbox if '自填医院' in b.label)
        self.assertFalse(conflict.value)
        self.click('填入表单')
        self.assertFalse(self.records())
        self.click('＋ 添加检查项目')
        [b for b in app.button if b.label == '移除项目'][1].click().run()
        self.click('保存记录')
        visit, = self.records()
        self.assertEqual(visit['date'], data['date'])
        self.assertEqual(visit['payload']['observations'], [row])
        self.assertEqual(visit['payload']['fields'], dict(institution='自填医院', department='检验科', source='报告识别'))
        self.model.assert_called_once()

    def test_daily_image_date_switch_rechecks_conflicts_with_target_record(self):
        from PIL import Image

        yesterday = (date.today() - timedelta(days=1)).isoformat()
        self.api.post(self.profile + '/records', dict(kind='daily', date=yesterday, fields={'weight': 70.3}))
        data = dict(date=yesterday, weight=71, steps=2222)
        self.model.return_value = [dict(type='tool_use', name='fill', input=data)]
        get = self.api.get

        def with_sample(path, **query):
            result = get(path, **query)
            if path.endswith('/forms'):
                result['examples'] = [dict(label='测试截图', url='/examples/followup.png')]
            return result

        with patch.object(self.api, 'get', side_effect=with_sample):
            app = self.open_editor('daily')
        widget(app.number_input, '步数 · 步').set_value(134)
        self.click('导入截图')
        with patch('workspace.demo.followup_image', return_value=Image.new('RGB', (16, 16))):
            app.radio[0].set_value('试用示例').run()
            self.click('开始识别')
        self.assertTrue(widget(app.button, '填入表单').disabled)
        self.click('切换到图片日期')
        self.assertFalse(next(w for w in app.checkbox if '70.3' in w.label).value)
        self.click('填入表单')
        self.click('保存记录')
        record, = self.records()
        self.assertEqual(record['date'], yesterday)
        self.assertEqual(record['payload']['fields'], dict(weight=70.3, steps=2222))
        self.model.assert_called_once()

    def test_advice_check_in_preserves_hidden_data_and_original_advice(self):
        url = self.profile + '/records'
        self.api.post(url, dict(kind='exercise', date=self.today, title='脚麻', body='先做足部评估。'))
        advice, = self.records()
        fields = dict(steps=3210, weight=76.4, exercise=40, note='已查足部')
        self.api.post(url, dict(kind='daily', date=self.today, fields=fields))
        self.api.put(self.profile + '/prefs', dict(hidden=['weight']))
        app = self.open_editor('daily', advice, quick=True)
        self.assertTrue(widget(app.checkbox, '已查足部').disabled)
        widget(app.checkbox, '今日未运动').check().run()
        widget(app.checkbox, '未跑步').check().run()
        self.click('保存打卡')
        daily, unchanged = self.records()
        self.assertEqual(advice, unchanged)
        self.assertEqual(daily['payload']['fields'], dict(fields, exercise=0, note='已查足部；未跑步'))
