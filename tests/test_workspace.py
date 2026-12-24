"""Offline regression tests. The fake model can only return Messages blocks."""
import base64
import io
import json
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from PIL import Image

from workspace import forms, harness, knowledge, store
from workspace.server import create_app
from workspace.tools import Tools


HEADERS = {'X-MediAssist': '1'}
SAMPLE = dict(kind='daily', title='模拟活动', body='公园散步 18 分钟', date='2026-12-08')


def call(name, **args):
    return [{'type': 'tool_use', 'name': name, 'id': 'call_' + name, 'input': args}]


def answer(text):
    return [{'type': 'text', 'text': text}]


class WorkspaceTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.path = Path(temp.name) / 'test.sqlite3'
        self.model = Mock(side_effect=AssertionError('Unexpected model call'))
        self.client = create_app(self.path, self.model).test_client()
        self.profile = '/api/profiles/' + self.post('/api/profiles', name='虚构甲')['id']
        self.chat = self.profile + '/sessions/' + self.state()['sessions'][0]['id']

    def post(self, url, **data):
        res = self.client.post(url, headers=HEADERS, json=data)
        self.assertEqual(res.status_code, 200, res.json)
        return res.json

    def state(self):
        return self.client.get(self.profile).json

    def messages(self):
        return self.client.get(self.chat).json['messages']

    def propose(self, *steps):
        self.model.side_effect = [*steps, answer('待确认')]
        self.post(self.chat + '/chat', text='请记录这次模拟活动')
        p = self.messages()[-1]['proposals'][0]
        self.assertEqual(p['status'], 'pending')
        return self.chat + '/proposals/' + p['id']

    def test_decision_only_once_no_replacement_persistent_across_sessions(self):
        url = self.propose(call('profile', mode='write', **SAMPLE))
        self.assertEqual(self.state()['records'], [])
        self.assertEqual(self.client.post(url, json={'approve': True}).status_code, 403)
        for data in [{'approve': 1}, {'approve': True, 'body': 'changed'}]:
            self.assertEqual(self.client.post(url, headers=HEADERS, json=data).status_code, 400)
        other = self.profile + '/sessions/' + self.post(self.profile + '/sessions')['id']
        self.assertEqual(self.client.post(url.replace(self.chat, other), headers=HEADERS, json={'approve': True}).status_code, 404)
        self.post(url, approve=True)
        self.assertEqual(self.client.post(url, headers=HEADERS, json={'approve': True}).status_code, 409)
        self.client = create_app(self.path, self.model).test_client()
        self.assertEqual(self.state()['records'][0]['body'], SAMPLE['body'])
        self.assertEqual(self.client.get(other).json['messages'], [])
        self.assertEqual(self.messages()[-1]['proposals'][0]['status'], 'approved')

    def test_reject_advice_and_delete_last_session(self):
        sid = knowledge.search('healthy eating')[0]['id']
        activity = knowledge.search('exercise')[0]['id']
        self.model.side_effect = [call('search', query='healthy eating'), call('read', source_id=sid),
                                  call('search', query='exercise'), call('read', source_id=activity),
                                  sum((call('advice', mode='write', **dict(SAMPLE, kind=k, body=f'记录步数 [{activity}]' if k == 'exercise' else f'多吃蔬菜 [{sid}]'))
                                       for k in store.KINDS['advice']), []), answer(f'待确认 [{sid}]')]
        self.post(self.chat + '/chat', text='给我健康建议')
        proposals = self.messages()[-1]['proposals']
        self.assertEqual(len(proposals), 3)
        url = self.chat + '/proposals/' + proposals[0]['id']
        self.post(url, approve=False)
        self.assertEqual(self.state()['records'], [])
        self.assertEqual(self.messages()[-1]['proposals'][0]['status'], 'rejected')
        self.assertEqual(self.client.delete(self.chat, headers=HEADERS).status_code, 200)
        self.assertEqual(self.client.get(self.chat).status_code, 404)
        self.assertEqual([s['memory'] for s in self.state()['sessions']], [''])

    def test_three_card_repair_and_approved_sources_survive_chat_deletion(self):
        sid = knowledge.search('healthy eating')[0]['id']
        def card(kind):
            if kind == 'exercise':
                return call('advice', mode='write', kind=kind, body=f'记录步数 [{activity}]')
            return call('advice', mode='write', **dict(SAMPLE, kind=kind, body=f'多吃蔬菜 [{sid}]'))
        activity = knowledge.search('exercise')[0]['id']
        self.model.side_effect = [call('search', query='healthy eating'), call('read', source_id=sid),
                                  call('search', query='exercise'), call('read', source_id=activity),
                                  card('plan'), answer(f'请核对 [{sid}]'), card('diet') + card('exercise'),
                                  answer(f'三卡待确认 [{sid}]')]
        self.post(self.chat + '/chat', text='给我健康建议')
        last = self.messages()[-1]
        self.assertCountEqual([p['after']['kind'] for p in last['proposals']], store.KINDS['advice'])
        self.assertEqual(self.state()['records'], [])
        for p in last['proposals']:
            self.post(self.chat + '/proposals/' + p['id'], approve=True)
        self.assertEqual(self.client.delete(self.chat, headers=HEADERS).status_code, 200)
        self.client = create_app(self.path, self.model).test_client()
        rows = self.state()['records']
        self.assertEqual(len(rows), 3)
        for row in rows:
            if row['kind'] == 'exercise':
                self.assertEqual(row['title'], '运动建议')
            # Keep the original turn's numbering in the middle column after chat deletion.
            self.assertEqual(row['sources'], [knowledge.read(sid), knowledge.read(activity)])
            index = 1 if row['kind'] == 'exercise' else 0
            self.assertIn(row['sources'][index]['id'], row['body'])

    def test_incomplete_advice_cannot_leave_partial_proposals(self):
        sid = knowledge.search('exercise')[0]['id']
        self.model.side_effect = [call('search', query='exercise'), call('read', source_id=sid),
                                  call('advice', mode='write', **dict(SAMPLE, kind='plan', body=f'[{sid}]')),
                                  answer(f'[{sid}]'), answer(f'[{sid}]')]
        self.post(self.chat + '/chat', text='给我健康建议')
        self.assertFalse(self.messages()[-1]['proposals'])
        self.assertIn('未能核实', self.messages()[-1]['text'])

    def test_foot_exercise_requires_two_topics_and_no_training_dose(self):
        tools = Tools(self.state(), '最近脚麻，还能照常跑步吗？')
        foot, other = [r['id'] for r in tools.call('search', dict(query='numb feet'))[:2]]
        activity = tools.call('search', dict(query='exercise'))[0]['id']
        def exercise(text):
            return tools.call('advice', dict(SAMPLE, mode='write', kind='exercise', body=text))
        for sid in [foot, other]:
            tools.call('read', dict(source_id=sid))
        both = f'[{foot}][{activity}]'
        with self.assertRaisesRegex(ValueError, '已读'):
            exercise(both)
        tools.call('read', dict(source_id=activity))
        for bad in [f'[{foot}][{other}]', '每天跑10分钟' + both, '脚麻是神经病变' + both,
                    '糖化8.1%提示血糖控制不佳' + both, '评估前改为日常步行等温和活动' + both]:
            with self.assertRaises(ValueError):
                exercise(bad)
        self.assertFalse(tools.drafts)
        with self.assertRaisesRegex(ValueError, '膳食'):
            tools.call('advice', dict(SAMPLE, kind='diet', mode='write', body=f'多吃蔬菜 [{foot}]'))
        self.assertFalse(exercise('原因未明，先评估。' + both)['saved'])

    def test_comparisons_by_collection_date_alias_unit_and_duplicates(self):
        def result(rid, day, name, value, unit='%', **extra):
            row = dict(name=name, value=value, unit=unit, **extra)
            return dict(id=rid, date=day, form='medical', payload=dict(observations=[row]))
        june = result('b', '2026-06-12', '糖化血红蛋白（HbA1c）', 7.2)
        march = result('a', '2026-09-01', 'HbA1c', 8.1, at='2026-03-12')
        rows = [june, march, result('c', '2026-07-12', 'HbA1c', 55, 'mmol/mol'),
                result('d', '2026-04-12', '血糖', 7, 'mmol/L')]
        pair, = forms.comparisons(rows)
        self.assertEqual((pair['old']['id'], pair['new']['id'], pair['delta']), ('a', 'b', -0.9))
        self.assertTrue(pair['old']['sampled'])
        self.assertFalse(pair['new']['sampled'])
        self.assertEqual(forms.comparisons(rows + [june]), [])

    def test_past_appointment_not_offered_for_new_symptoms(self):
        state = self.state()
        state['records'].append(dict(kind='medical', payload={'fields': {'follow_up': '2001-06-12'}}))
        tools = Tools(state, '最近脚麻，还能照常跑步吗？')
        with self.assertRaisesRegex(ValueError, '随访日已过'):
            tools.guard_advice('可在 2001-06-12 随访时提出。')
        tools.guard_advice('请先就医评估。')

    def test_analysis_does_not_assume_personal_target(self):
        self.model.side_effect = [answer('无法判断血糖未达标是否与用药有关。'), answer('未记录个人目标。')]
        self.post(self.chat + '/chat', text='请分析我的情况')
        self.assertEqual(self.messages()[-1]['text'], '未记录个人目标。')

    def test_display_name_and_followup_sample(self):
        self.assertEqual(self.client.get('/api/profiles').json['model'], '知衡')
        sample = self.form('medical')['examples'][0]
        self.assertIn('6 月复查', sample['label'])
        self.assertEqual(self.client.get(sample['url']).mimetype, 'image/png')

    def test_manual_edit_invalidates_draft(self):
        self.post(self.profile + '/records', **SAMPLE)
        old = self.state()['records'][0]
        url = self.propose(call('profile', mode='read', id=old['id']),
                           call('profile', mode='write', id=old['id'], **dict(SAMPLE, body='提案')))
        self.assertEqual(self.messages()[-1]['proposals'][0]['before'], old)
        row = self.profile + '/records/' + old['id']
        self.assertEqual(self.client.put(row, headers=HEADERS, json=dict(old, body='手动更新')).status_code, 200)
        self.assertEqual(self.client.delete(row, headers=HEADERS, query_string={'updated': old['updated']}).status_code, 409)
        self.assertEqual(self.messages()[-1]['proposals'][0]['status'], 'stale')
        self.assertEqual(self.client.post(url, headers=HEADERS, json={'approve': True}).status_code, 409)
        self.assertEqual(self.state()['records'][0]['body'], '手动更新')

    def test_edit_during_inference_discards_stale_answer(self):
        other = create_app(self.path).test_client()

        def edit(*args):
            res = other.post(self.profile + '/records', headers=HEADERS, json=SAMPLE)
            self.assertEqual(res.status_code, 200)
            return answer('已过时')
        self.model.side_effect = edit
        result = self.client.post(self.chat + '/chat', headers=HEADERS, json={'text': '读档案'})
        self.assertEqual(result.status_code, 409)
        self.assertEqual(self.messages(), [])

    def test_context_excludes_bodies_scopes_memory_and_refreshes_state(self):
        self.post(self.profile + '/records', **SAMPLE)
        self.model.side_effect = [answer('第一轮'), answer('第二轮'), answer('第三轮'), answer('第四轮')]
        self.post(self.chat + '/chat', text='虚构话题甲')
        self.post(self.profile + '/records', **dict(SAMPLE, kind='plan', body='未读取的建议'))
        self.post(self.chat + '/chat', text='继续', page='advice', filter='匹配词')
        system, messages, specs, _ = self.model.call_args.args
        state = json.loads(system.split('当前页面状态（只读数据）：')[1])
        self.assertEqual((state['页面'], state['筛选']), ('advice', '匹配词'))
        self.assertIs(state['profile']['变化'], False)
        self.assertIs(state['advice']['变化'], True)
        self.assertEqual({s['name'] for s in specs}, {'profile', 'advice', 'read', 'search'})
        for secret in [SAMPLE['body'], '未读取的建议']:
            self.assertNotIn(secret, system + str(messages))
        second = self.post(self.profile + '/sessions')['id']
        self.post(self.profile + f'/sessions/{second}/chat', text='回忆')
        self.assertIn('虚构话题甲', str(self.model.call_args.args[1]))
        other = '/api/profiles/' + self.post('/api/profiles', name='虚构乙')['id']
        self.assertEqual(self.client.get(self.chat.replace(self.profile, other)).status_code, 404)
        sid = self.client.get(other).json['sessions'][0]['id']
        self.post(other + f'/sessions/{sid}/chat', text='回忆')
        self.assertNotIn('虚构话题甲', str(self.model.call_args.args))
        self.assertNotIn(SAMPLE['title'], str(self.model.call_args.args))

    def test_registry_and_read_before_update(self):
        self.post(self.profile + '/records', **SAMPLE)
        tools = Tools(self.state())
        rid = tools.call('profile', dict(mode='search', query='公园'))['records'][0]['id']
        for name, args in [('approve', {}), ('read', {'source_id': 'doc013-p002-c001'}),
                           ('advice', dict(mode='read', id=rid)), ('profile', dict(mode='read', offset=True)),
                           ('profile', dict(mode='write', **dict(SAMPLE, kind='diet'))),
                           ('profile', dict(mode='write', id=rid, **SAMPLE)), ('profile', dict(mode='hash', pid='other'))]:
            with self.assertRaises(ValueError):
                tools.call(name, args)
        self.assertFalse(tools.drafts)
        tools.call('profile', dict(mode='read', id=rid))
        result = tools.call('profile', dict(mode='write', id=rid, **dict(SAMPLE, body='替换')))
        self.assertFalse(result['saved'])

    def test_search_only_shows_navigation_not_unread_passages(self):
        self.post(self.profile + '/records', **SAMPLE)
        tools = Tools(self.state())
        entry = tools.call('profile', dict(mode='search', query='公园'))['records'][0]
        self.assertNotIn('body', entry)
        result = tools.call('search', dict(query='foot care'))[0]
        self.assertNotIn('snippet', result)
        self.assertNotIn('text', result)
        self.assertIn('text', tools.call('read', dict(source_id=result['id'])))

    def test_invalid_model_block_and_excess_calls_are_not_saved(self):
        for response in [[{'type': 'tool_use'}], call('profile', mode='hash') * 17]:
            self.model.side_effect = [response]
            res = self.client.post(self.chat + '/chat', headers=HEADERS, json={'text': '模拟'})
            self.assertEqual(res.status_code, 502)
            self.assertEqual(self.messages(), [])

    def test_grouped_citations_and_ungrounded_proposal(self):
        hits = knowledge.search('feet')
        a, b = [h['id'] for h in hits[:2]]
        self.model.side_effect = [call('search', query='feet'), call('read', source_id=a), call('read', source_id=b),
                                  answer(f'模拟回答 [{a.upper()}、{b}]')]
        self.post(self.chat + '/chat', text='足部检查')
        self.assertEqual([s['id'] for s in self.messages()[-1]['sources']], [a, b])
        self.model.side_effect = [call('advice', mode='write', **dict(SAMPLE, kind='diet')), answer(f'[{a}]'), answer(f'[{a}]')]
        self.post(self.chat + '/chat', text='饮食')
        last = self.messages()[-1]
        self.assertFalse(last['sources'] or last['proposals'])
        self.assertIn('未能核实', last['text'])

    def test_missing_write_call_gets_one_repair(self):
        self.model.side_effect = [answer('待确认'), call('profile', mode='write', **SAMPLE), answer('请查看卡片')]
        self.post(self.chat + '/chat', text='请帮我记录')
        self.assertEqual(len(self.messages()[-1]['proposals']), 1)
        self.assertFalse(self.state()['records'])

    def test_image_is_transient_and_memory_is_bounded(self):
        buf = io.BytesIO()
        Image.new('RGB', (16, 16)).save(buf, 'PNG')
        uri = 'data:image/png;base64,' + base64.b64encode(buf.getvalue()).decode()
        self.model.side_effect = [answer('合成图片'), answer('新问题')]
        self.post(self.chat + '/chat', text='', image=uri)
        self.assertEqual(self.model.call_args.args[1][0]['content'][1]['type'], 'image')
        self.post(self.chat + '/chat', text='下一轮')
        self.assertNotIn('base64', str(self.model.call_args.args))
        self.assertTrue(self.messages()[0]['has_image'])
        self.assertNotIn('base64', str(self.messages()))
        self.assertEqual(self.client.post(self.chat + '/chat', json={'image': 'bad'}, headers=HEADERS).status_code, 400)
        memory = ''
        for i in range(30):
            memory = harness.compact(memory, str(i) + 'a' * 400, 'b' * 600)
        self.assertEqual(len(memory.splitlines()), 4)
        self.assertIn('问：0a', memory)
        self.assertIn('问：29a', memory)
        self.assertLess(len(memory), 800)

    def form(self, kind='daily', day=SAMPLE['date']):
        response = self.client.get(self.profile + '/forms', query_string={'kind': kind, 'date': day})
        self.assertEqual(response.status_code, 200, response.json)
        return response.json

    def save(self, kind, **fields):
        self.post(self.profile + '/records', kind=kind, fields=fields, date=SAMPLE['date'])
        return self.state()['records'][0]

    def update(self, old, **fields):
        data = dict(kind=old['kind'], date=old['date'], fields=fields, updated=old['updated'])
        response = self.client.put(self.profile + '/records/' + old['id'], headers=HEADERS, json=data)
        self.assertEqual(response.status_code, 200, response.json)

    def test_form_compose_follows_conditions(self):
        self.assertNotIn('fbg', self.form()['remaining'])
        old = self.save('basic', conditions=['E11', 'I10'])
        daily = self.form()
        self.assertEqual(daily['remaining'].count('med_taken'), 1)
        self.assertIn('sbp', daily['remaining'])
        self.assertNotIn('chest', daily['remaining'])
        self.assertIn('fbg', daily['remaining'])
        self.save('daily', sbp=130)
        self.update(old, conditions=['E11'])
        form = self.form()
        self.assertNotIn('I10', [s['origin'] for s in form['sections']])
        self.assertEqual(form['filled']['sbp'], 130)
        self.update(form['record'], sbp=130, fbg=6.9)
        self.assertEqual(self.form()['filled'], {'sbp': 130, 'fbg': 6.9})

    def test_unknown_field_and_range_rejected(self):
        for fields in ({'x': 1}, {'steps': True}, {'steps': -1}, {'fbg': 6.8}, {'weight': '72'}, {'steps': 0.1}):
            response = self.client.post(self.profile + '/records', headers=HEADERS,
                                        json=dict(kind='daily', date=SAMPLE['date'], fields=fields))
            self.assertEqual(response.status_code, 400, response.json)
            if 'x' in fields:
                self.assertIn('steps', response.json['detail'])
        self.assertFalse(self.state()['records'])

    def test_daily_skips_filled_fields_and_conflicts(self):
        old = self.save('daily', weight=72, steps=0)
        self.assertNotIn('steps', self.form()['remaining'])
        self.assertEqual(self.form()['filled'], {'weight': 72, 'steps': 0})
        self.assertIn('steps', self.form(day='2026-12-09')['remaining'])
        self.assertEqual(self.client.post(self.profile + '/records', json=old, headers=HEADERS).status_code, 409)
        self.update(old, **self.form()['filled'], sleep=7)
        self.assertEqual(self.form()['filled'], {'weight': 72, 'steps': 0, 'sleep': 7})
        self.assertEqual(self.client.put(self.profile + '/records/' + old['id'], json=old, headers=HEADERS).status_code, 409)

    def test_field_prefs_hide_and_order(self):
        url = self.profile + '/prefs'
        prefs = dict(hidden=['weight'], order=['sleep', 'steps'], more=['steps'])
        self.assertEqual(self.client.put(url, json=prefs, headers=HEADERS).status_code, 200)
        fields = [f for section in self.form()['sections'] for f in section['fields']]
        keys = [f['key'] for f in fields]
        self.assertNotIn('weight', keys)
        self.assertLess(keys.index('sleep'), keys.index('steps'))
        self.assertTrue(fields[keys.index('steps')]['more'])
        self.assertEqual(self.client.put(url, json={'hidden': ['x']}, headers=HEADERS).status_code, 400)
        self.assertEqual(self.state()['prefs']['hidden'], ['weight'])

    def test_structured_write_proposal_and_field_diff(self):
        self.save('basic', conditions=['E11'])
        args = dict(mode='write', kind='daily', fields={'fbg': 6.8}, date=SAMPLE['date'])
        tools = Tools(self.state())
        for bad in ([], {'bad': 1}, {'sbp': 132}):
            with self.assertRaises(ValueError):
                tools.call('profile', dict(args, fields=bad))
        url = self.propose(call('profile', **args))
        self.assertFalse(self.form()['filled'])
        self.post(url, approve=True)
        old = self.form()['record']
        self.assertEqual(old['payload']['fields'], {'fbg': 6.8})
        url = self.propose(call('profile', mode='read', id=old['id']),
                           call('profile', mode='write', kind='daily', id=old['id'], fields={'steps': 3800}))
        proposal = self.messages()[-1]['proposals'][0]
        self.assertEqual(proposal['before'], old)
        self.assertEqual(proposal['after']['payload']['fields'], {'fbg': 6.8, 'steps': 3800})
        self.post(url, approve=True)
        self.assertEqual(self.form()['filled'], proposal['after']['payload']['fields'])

    def test_manual_create_invalidates_matching_pending_create(self):
        url = self.propose(call('profile', mode='write', kind='daily', fields={'weight': 71}, date=SAMPLE['date']))
        self.save('daily', weight=72)
        self.assertEqual(self.messages()[-1]['proposals'][0]['status'], 'stale')
        self.assertEqual(self.client.post(url, headers=HEADERS, json={'approve': True}).status_code, 409)

    def test_extract_maps_to_schema(self):
        buf = io.BytesIO()
        Image.new('RGB', (10, 10)).save(buf, 'PNG')
        uri = 'data:image/png;base64,' + base64.b64encode(buf.getvalue()).decode()
        url = self.profile + '/records/extract'
        self.model.side_effect = [answer('没有调用'), call('fill', steps=3456, weight=-99, wrong='忽略', date='2026-02-30')]
        result = self.post(url, kind='daily', image=uri)
        self.assertEqual(result['fields'], {'steps': 3456})
        self.assertEqual(len(result['warnings']), 3)
        self.assertNotIn('date', result)
        self.assertEqual(self.model.call_count, 2)
        tool, = self.model.call_args.args[2]
        self.assertEqual(tool['name'], 'fill')
        self.assertNotIn('fbg', tool['input_schema']['properties'])
        row = dict(name='糖化血红蛋白', value=7.2, unit='%', code='4548-4')
        self.model.side_effect = [call('fill', observations=[row, dict(row, unit='kg')], date=SAMPLE['date'])]
        result = self.post(url, kind='medical', image=uri)
        self.assertEqual(result['observations'], [row])
        self.assertEqual(len(result['warnings']), 1)
        self.assertFalse(self.state()['records'] or self.messages())
        for _ in range(2):
            self.post(self.profile + '/records', kind='medical', date=result['date'], observations=result['observations'])
        self.assertEqual(len(self.state()['records']), 2)
        self.assertIsNone(self.form('medical')['record'])
        self.assertEqual(self.client.get('/examples/ground_truth.json').status_code, 404)

    def test_intake_extract_is_read_only_and_uses_one_tool(self):
        buf = io.BytesIO()
        Image.new('RGB', (10, 10)).save(buf, 'PNG')
        uri = 'data:image/png;base64,' + base64.b64encode(buf.getvalue()).decode()
        row = dict(name='糖化血红蛋白', value=8.1, unit='%')
        self.model.side_effect = [call('fill', conditions=['E11'], dm_since='2018-04', cad_since='2023-05',
                                       visit_type='门诊', follow_up='2026-06-12', observations=[row],
                                       steps=2000, date='2026-02-30', source='医生录入')]
        before = self.client.get('/api/profiles').json
        result = self.post('/api/intake/extract', image=uri)
        self.assertEqual(result['fields'], dict(conditions=['E11'], dm_since='2018-04',
                                                 visit_type='门诊', follow_up='2026-06-12'))
        self.assertNotIn('date', result)
        self.assertTrue(result['warnings'])
        self.assertEqual(result['observations'], [row])
        self.assertEqual(self.client.get('/api/profiles').json, before)
        self.assertFalse(self.state()['records'])
        tool, = self.model.call_args.args[2]
        self.assertEqual(tool['name'], 'fill')
        props = tool['input_schema']['properties']
        self.assertTrue({'conditions', 'visit_type', 'observations'} <= props.keys())
        self.assertFalse({'name', 'source', 'steps', 'chest'} & props.keys())
        basic, medical = ({s['key'] for s in result['catalogs'][k]} for k in ('basic', 'medical'))
        self.assertFalse(basic & medical)
        self.assertEqual(basic | medical, props.keys() - {'observations', 'date'})

    def test_intake_confirm_creates_new_profile_and_activates_modules(self):
        new = self.post('/api/intake', name='合成门诊', confirm=True, date='2026-03-12',
                        basic=dict(conditions=['E11', 'I10', 'I25'], allergies=['青霉素']),
                        medical=dict(visit_type='门诊', sbp=138, dbp=86),
                        observations=[dict(name='糖化血红蛋白', value=8.1, unit='%')])
        url = '/api/profiles/' + new['id']
        state = self.client.get(url).json
        self.assertEqual(len(state['sessions']), 1)
        basic, visit = sorted(state['records'], key=lambda r: r['kind'])
        self.assertEqual((basic['date'], visit['date']), ('2026-03-12', '2026-03-12'))
        self.assertIn('青霉素', basic['body'])
        self.assertIn('8.1', visit['body'])
        self.assertEqual(visit['payload']['fields']['source'], '报告识别')
        daily = self.client.get(url + '/forms?kind=daily').json
        self.assertTrue({'fbg', 'sbp', 'chest'} <= {s['key'] for s in daily['catalog']})
        self.assertFalse(self.state()['records'])
        self.model.assert_not_called()

    def test_intake_rejects_invalid_visit_without_partial_writes(self):
        data = dict(name='虚构乙', confirm=True, date='2026-03-12', basic=dict(gender='男'))
        before = self.client.get('/api/profiles').json
        for change in [dict(confirm=1), dict(confirm=False), dict(date=''), dict(basic={}),
                       dict(basic=dict(cad_since='2023-05')), dict(medical=dict(sbp=999)),
                       dict(observations=[dict(name='糖化血红蛋白', value=8.1, unit='kg')])]:
            res = self.client.post('/api/intake', headers=HEADERS, json=dict(data, **change))
            self.assertEqual(res.status_code, 400, change)
            self.assertEqual(self.client.get('/api/profiles').json, before)
        self.assertEqual(self.client.post('/api/intake/extract', json={}).status_code, 403)
        self.assertEqual(self.client.post('/api/intake/extract', headers=HEADERS, json={}).status_code, 400)
        self.model.assert_not_called()

    def test_snapshot_hash_includes_payload(self):
        old = self.save('daily', steps=3000)
        self.model.side_effect = [answer('第一轮'), answer('第二轮')]
        self.post(self.chat + '/chat', text='问一')
        before = self.state()['hashes']
        self.update(old, steps=4200)
        self.post(self.chat + '/chat', text='问二')
        state = json.loads(self.model.call_args.args[0].split('当前页面状态（只读数据）：')[1])
        self.assertIs(state['profile']['变化'], True)
        self.assertIn('4200', state['profile']['摘要']['daily'][0])
        self.assertNotEqual(before['profile'], state['profile']['hash'])
        self.assertEqual(before['advice'], state['advice']['hash'])

    def test_body_rendered_from_fields_and_old_schema_migration(self):
        with tempfile.TemporaryDirectory() as tmp:
            db = store.connect(Path(tmp) / 'legacy.db')
            try:
                db.executescript(store.SCHEMA)
                with db:
                    db.execute("INSERT INTO profiles VALUES('legacy','旧版')")
                    db.execute("INSERT INTO records VALUES('r','legacy','daily','标题','正文','2026-12-08','v1')")
                store.initialize(db)
                store.initialize(db)
                old = store.snapshot(db, 'legacy')['records'][0]
                self.assertNotIn('payload', old)
                self.assertEqual(old['body'], '正文')
            finally:
                db.close()
        row = self.save('basic', height=165, weight=72)
        self.assertIn('26.4', row['body'])
        self.assertNotIn('bmi', row['payload']['fields'])
        self.assertEqual(self.form('basic', '2026-12-09')['record']['id'], row['id'])

    def test_urgent_and_prescription_short_circuit(self):
        for question, keyword in [('正在胸痛', '120'), ('给我开药', '医生')]:
            self.post(self.chat + '/chat', text=question)
            self.assertIn(keyword, self.messages()[-1]['text'])
        self.model.assert_not_called()
