"""Four per-turn capabilities. No database connection or approval capability here."""
import re
from datetime import date
from functools import partial

from . import forms, knowledge
from .store import KINDS, conditions, current_form, dumps, field, record


OBSERVATIONS = dict(type='array', maxItems=100, description='仅 medical：逐行抄录检验项目，保留原单位，不推算。',
    items=dict(type='object', required=['name', 'value', 'unit'], additionalProperties=False, properties={
        'name': {'type': 'string'}, 'value': {'type': 'number'}, 'unit': {'type': 'string'},
        'ref_low': {'type': 'number'}, 'ref_high': {'type': 'number'}, 'ref_text': {'type': 'string'},
        'flag': {'type': 'string', 'enum': ['H', 'L', 'N']}, 'at': {'type': 'string', 'description': 'YYYY-MM-DD'}}))


def field_schema(spec):
    kind, label = spec['type'], spec['label']
    if kind == 'number':
        return dict(type='number', description=label + ' ' + spec.get('unit', ''),
                    minimum=spec['min'], maximum=spec['max'])
    if kind in ('enum', 'multi'):
        rule = dict(type='string', enum=list(spec['options']))
        if kind == 'multi':
            rule = dict(type='array', items=rule, uniqueItems=True)
        return dict(rule, description=label + ' ' + dumps(spec['options']))
    return dict(type='string', description=label + {'date': ' YYYY-MM-DD', 'month': ' YYYY-MM'}.get(kind, ''))


def string(description, **limits):
    return {'type': 'string', 'description': description, **limits}


def citations(text):
    return set(re.findall(r'doc\d+[\w-]*', text.lower(), re.ASCII))


class Tools:
    def __init__(self, patient, question=''):
        self.patient = patient
        self.foot_symptoms = bool(re.search(r'(脚|足|下肢).{0,6}(麻|刺痛|伤口|破损|溃疡|水[泡疱]|感觉减退)', question))
        self.events, self.drafts = [], []
        self.profile_read = False
        self.past_visits = set()
        for row in patient['records']:
            fields = (row.get('payload') or {}).get('fields', {})
            follow_up = fields.get('follow_up')
            if follow_up and follow_up < date.today().isoformat():
                self.past_visits.add(follow_up)
        self.allowed, self.seen, self.sources = set(), set(), {}
        self.registry = {}
        self.add('search', '检索 CDC/NIDDK 糖尿病教育库。用简短英文关键词，漏项可换词再查。按相关性降序，只返回定位信息，必须 read 才有原文。',
                 {'query': string('检索词', maxLength=300)}, ['query'], self.search)
        self.add('read', '按 search 返回的 id 或已读原文的相邻 id，读取医学原文及出处。',
                 {'source_id': string('候选 id')}, ['source_id'], self.read)
        self.active = conditions(patient['records'])
        for name, kinds in KINDS.items():
            props = {
                'mode': string('操作', enum=['hash', 'search', 'read', 'write']),
                'id': string('本页的记录 id'), 'query': string('查找标题、日期或正文中的词'),
                'offset': {'type': 'integer', 'minimum': 0}, 'kind': string('类别', enum=list(kinds)),
                'title': string('标题', maxLength=100), 'body': string('正文', maxLength=4000),
                'date': string('YYYY-MM-DD，新增未指明时使用今天')}
            label = ('AI 建议：新方案必须在同一轮一次给全，在一条消息中并行调用三次 advice(mode=write)，'
                     'kind 分别为 plan 慢病管理计划、diet 饮食、exercise 运动，各一张。每张独立提供短标题 title、'
                     '正文 body（结合个人情况给可打卡的具体行动，紧跟本轮已 read 的 [原文id]，每张至少一处，运动卡须引用运动资料，不能只在回答引用）。'
                     '正文只用一句行动加一句依据，建议约60字，含引用最多160字。饮食卡必须另查 healthy eating，引用膳食原文给出具体食物或进餐行动，不能只写控糖、服药。新增默认今天。已有建议按 id 单独修改。')
            if name == 'advice' and self.foot_symptoms:
                label += ('足部症状尚未评估：不能将症状确诊为神经病变，不能开运动量或替代训练。'
                          '运动卡分别引用足部文章和运动文章，说明评估前不能确定个人安全性。不要复述病史。')
            if name == 'profile':
                catalogs = {k: forms.compose(k, self.active, {})['catalog'] for k in kinds}
                fields = {f['key']: field_schema(f) for group in catalogs.values() for f in group}
                props.update(fields=dict(type='object', properties=fields, additionalProperties=False), observations=OBSERVATIONS)
                label = ('患者档案：basic 基础、medical 诊疗、daily 日常。write 用 kind/date/fields，multi 用数组。'
                         '仅填明确提供的项，修改时仅传变化项，多选需完整列表。检验报告用 observations 追加。'
                         '基础档案唯一，日常每日一份，已有则按 id 修改。title/body 仅兼容旧笔记。字段表：\n'
                         + '\n'.join(k + ' → ' + '、'.join(f['key'] for f in group) for k, group in catalogs.items()))
            else:
                props['body'] = string('一两句话，每个行动紧跟已读的 [原文id]', maxLength=160)
            self.add(name, label + '\nhash 查版本；search 用 query 定位；read 按 id 读取完整条目，省略 id 按 kind 分页读取。'
                     'write 只提议写入；新增省略 id，修改先 read 再传 id。绝不代表已保存。', props, ['mode'], partial(self.collection, name))

    def add(self, name, description, properties, required, handler):
        schema = dict(type='object', properties=properties, required=required, additionalProperties=False)
        self.registry[name] = (dict(name=name, description=description, input_schema=schema), handler)

    @property
    def specs(self):
        return [spec for spec, _ in self.registry.values()]

    def call(self, name, args):
        if not isinstance(name, str) or name not in self.registry or not isinstance(args, dict):
            raise ValueError('未注册的工具或无效参数')
        spec, handler = self.registry[name]
        schema = spec['input_schema']
        if not set(schema['required']) <= set(args) <= set(schema['properties']):
            raise ValueError('缺少参数或有多余字段，请检查工具定义')
        args = args.copy()
        for key, value in args.items():
            rule = schema['properties'][key]
            if rule['type'] == 'string':
                args[key] = field(args, key, rule.get('maxLength', 128))
                if 'enum' in rule and args[key] not in rule['enum']:
                    raise ValueError('不支持的类别或操作')
            elif rule['type'] in ('object', 'array'):
                if args.get('mode') != 'write' or not isinstance(value, dict if key == 'fields' else list):
                    raise ValueError('fields 应为对象，observations 应为列表，仅用于 write')
            elif type(value) is not int or value < 0:
                raise ValueError('无效偏移量')
        result, detail = handler(args)
        self.events.append(dict(name=name, detail=detail))
        return result

    def search(self, args):
        results = knowledge.search(args['query'])
        self.allowed.update(row['id'] for row in results)
        # Expose navigation cues, not medical statements from unopened passages.
        candidates = [{k: r[k] for k in ('id', 'title', 'page', 'organization', 'matches')} for r in results]
        return candidates, f"{args['query']} · {len(results)} 条候选"

    def read(self, args):
        source_id = args['source_id']
        if source_id not in self.allowed:
            raise ValueError('请先 search 并使用真实候选 id')
        source = knowledge.read(source_id)
        self.sources[source_id] = source
        self.allowed.update(source[k] for k in ('previous_id', 'next_id') if source.get(k))
        return source, f"{source['title']} · p.{source['page']} · {source_id}"

    def check_exercise_sources(self, refs):
        # Topic coverage is a minimum check, not a judgment of clinical entailment.
        foot, activity = set(), set()
        for ref in refs & self.sources.keys():
            source = self.sources[ref]
            if re.search(r'\b(feet|foot)\b', source['title'], re.I):
                foot.add(source['document_id'])
            if re.search(r'\b(exercise|physical activity|being active|physically active)\b',
                         source['title'] + ' ' + source['text'], re.I):
                activity.add(source['document_id'])
        if not self.foot_symptoms:
            if not activity:
                raise ValueError('运动卡需要本轮已读的运动资料，请检索 being active。')
            return
        if not foot or not activity - foot:
            raise ValueError('请分别查阅并引用足部风险文章和另一篇运动资料（可搜索 being active）。')

    def guard_advice(self, text):
        if not self.foot_symptoms:
            return
        if any(day in text for day in self.past_visits):
            raise ValueError('档案里的随访日已过。不要用过去的预约安排本次评估，也不要假设已复诊。')
        if re.search(r'(?:血糖|糖化|HbA1c).{0,30}控制(?:不佳|不好|差|不良|未达标)', text, re.I):
            raise ValueError('不要从一次结果推断长期控制或归因，只说本次报告的参考区间和标记。')
        if re.search(r'(?:脚|足).{0,6}麻(?:木)?(?:就是|是|表明|说明|属于)(?:糖尿病|周围|外周|性)*神经', text):
            raise ValueError('不能从脚麻推定病因，请说明原因未明、需评估。')
        if re.search(r'\d+\s*(?:分钟|公里|千米|步|组|次/周)|'
                     r'(?:替代运动|改为|改成|换成|可先|可以|试试|建议|先做|选择).{0,10}'
                     r'(?:走|步行|散步|游泳|骑|单车|拉伸|温和活动|低强度运动)', text):
            raise ValueError('足部症状未评估，不提供训练量或替代训练安排。请说明证据局限与就医时机。')

    def collection(self, name, args):
        mode, rid = args['mode'], args.get('id')
        items = [r for r in self.patient['records'] if r['kind'] in KINDS[name]]
        version = self.patient['hashes'][name]
        if mode == 'hash':
            return {'hash': version, 'count': len(items)}, f'检查版本 · {version[:10]}'
        old = next((r for r in items if r['id'] == rid), None)
        if rid and old is None:
            raise ValueError('当前资料中不存在该记录')
        if mode == 'write':
            if old and rid not in self.seen:
                raise ValueError('修改前先按 id 完整 read 现有条目')
            if old and old['kind'] != args.get('kind'):
                raise ValueError('不能更换记录类别')
            data = {'date': old['date'] if old else date.today().isoformat(), **args}
            if 'fields' in args or 'observations' in args:
                if old and not old.get('form'):
                    raise ValueError('旧笔记请使用 title/body，或另建结构化记录')
                if old:
                    previous = old['payload']
                    data['fields'] = {**previous['fields'], **args.get('fields', {})}
                    if old['kind'] == 'basic' and 'conditions' in args.get('fields', {}):
                        active = forms.validate_field(forms.CATALOG['conditions'], args['fields']['conditions'])
                        for key in previous['fields'].keys() - args['fields'].keys():
                            required = forms.CATALOG[key].get('condition')
                            if required and required not in active:
                                del data['fields'][key]
                    data['observations'] = previous.get('observations', []) + args.get('observations', [])
            if name == 'advice' and 'title' not in data:
                labels = {'plan': '慢病管理计划', 'diet': '饮食建议', 'exercise': '运动建议'}
                data['title'] = old['title'] if old else labels.get(data.get('kind'))
            draft = record(data, self.active, old)
            if draft.get('form'):
                existing = current_form(items, draft['kind'], draft['date'])
                if existing and existing['id'] != rid:
                    raise ValueError('已有记录，请先 read 再修改 id=' + existing['id'])
            if name == 'advice':
                if not self.profile_read and any(r['kind'] in KINDS['profile'] for r in self.patient['records']):
                    raise ValueError('请先 profile read 读取个人记录，再拟建议。')
                refs = citations(draft['body'])
                if not refs or not refs <= self.sources.keys():
                    raise ValueError('本卡正文必须引用本轮已读原文，例如 [原文id]。已读：' + '、'.join(self.sources))
                if len(draft['body']) > 160:
                    raise ValueError('建议过长，请精简到 160 字以内，保留一两项行动和对应出处。')
                self.guard_advice(draft['title'] + '：' + draft['body'])
                if draft['kind'] == 'diet':
                    diet_terms = r'healthy eating|nutritio|vegetable|fruit|meal|carb|whole grain|sugary drink|sodium|portion|dietary'
                    if not (re.search(r'餐|饭|吃|喝|食|菜|果|糖饮|饮料|蛋白|碳水|谷物|盐|油|饮水', draft['body'])
                            and any(re.search(diet_terms, self.sources[ref]['text'], re.I) for ref in refs)):
                        raise ValueError('饮食卡需提供具体饮食行动并引用膳食段落。请 search healthy eating，再 read 原文，仅补交饮食卡。')
                if draft['kind'] == 'exercise':
                    self.check_exercise_sources(refs)
                if any(d['kind'] == draft['kind'] for _, d in self.drafts):
                    raise ValueError('该类建议已提交，不要重复。')
            if len(self.drafts) >= 4 or (old, draft) in self.drafts:
                raise ValueError('提案已存在或达到本轮上限')
            self.drafts.append((old, draft))
            result = {'status': 'pending_user_approval', 'saved': False}
            if name == 'advice' and not old:
                pending = {d['kind'] for original, d in self.drafts if not original}
                missing = [k for k in KINDS['advice'] if k not in pending]
                result['尚缺类别'] = missing
                if not missing:
                    result['下一步'] = '三卡齐全，不再调用工具。只用两三句回答核心问题，每个依据紧跟引用，最后提示卡片待确认。不要重复卡片内容或完整病史。'
            return result, '待授权 · ' + draft['title']
        if mode == 'read' and old:
            self.profile_read |= name == 'profile'
            self.seen.add(rid)
            return old, '读取 · ' + old['title']
        if 'kind' in args:
            items = [r for r in items if r['kind'] == args['kind']]
        if mode == 'search':
            query = field(args, 'query', 128).casefold()
            items = [{k: r[k] for k in ('id', 'date', 'title', 'kind')} for r in items
                     if query in (r['date'] + r['title'] + r['body']).casefold()]
        start = args.get('offset', 0)
        page = items[start:start + (10 if mode == 'search' else 3)]
        if mode == 'read':
            self.profile_read |= name == 'profile' and bool(page)
            self.seen.update(r['id'] for r in page)
        end = start + len(page)
        result = {'hash': version, 'records': page, 'next_offset': end if end < len(items) else None}
        if mode == 'read' and name == 'profile':
            pairs = forms.comparisons(items)
            if pairs:
                result['同指标比较（百分比差值为百分点）'] = [p for p in pairs if {p['old']['id'], p['new']['id']} <= self.seen]
        category = args.get('kind', name)
        return result, f'{mode} · {category} · {len(page)}/{len(items)} 条'
