"""Patient-entered questionnaires and repeatable report results. No diagnostic logic.

国家基本公共卫生服务规范（第三版）的高血压、2 型糖尿病随访表是医生随访表，
不是每日打卡表。这里拆分现值和目标，简化选择项。规范无冠心病随访表；
餐后 2 h 血糖、UACR 等为指南补充。数值边界用于录入校验，不是正常范围。
"""
from datetime import date
from decimal import Decimal
from itertools import groupby


PERSON = '国家基本公共卫生服务规范（第三版）·个人基本信息表'
EXAM = '国家基本公共卫生服务规范（第三版）·健康体检表'
DM = '国家基本公共卫生服务规范（第三版）·2 型糖尿病患者随访服务记录表'
HTN = '国家基本公共卫生服务规范（第三版）·高血压患者随访服务记录表'
GUIDE = '中国糖尿病防治指南（2024版）·补充'
CAD = '稳定性冠心病二级预防·简化记录'
LOCAL = 'MediAssist·自填扩展'
VISIT = 'FHIR R4 Encounter / Questionnaire·本地简化'
CONDITIONS = {'E11': '2 型糖尿病', 'I10': '高血压', 'I25': '冠心病',
              'E78.5': '血脂异常', 'N18.9': '慢性肾病'}
MAX_OBSERVATIONS = 100

# 扩展索引（非输入字段）：个人基本信息表另有民族、血型、文化程度、职业、
# 婚姻、医疗费用支付方式、暴露史、手术/外伤/输血史、遗传病史、残疾、生活环境；
# 体检表另有一般状况、职业病危害、脏器功能、查体、辅助检查、住院治疗情况、
# 主要用药、非免疫规划预防接种、健康评价和指导。不收集证件、电话等标识符。


def _item(key, label, kind, source, **attrs):
    return dict(key=key, label=label, type=kind, source=source, input='key', **attrs)


def _choice(key, label, options, source, *, multi=False, **attrs):
    if isinstance(options, str):
        options = {s: s for s in options.split()}
    return dict(key=key, label=label, type='multi' if multi else 'enum', source=source,
                options=options, input='tap', **attrs)


def _number(key, label, unit, low, high, source, *, step=1, input='key', **attrs):
    return dict(key=key, label=label, type='number', unit=unit, min=low, max=high,
                step=step, input=input, source=source, **attrs)


# Shared keys (e.g. weight) have one definition, even when multiple modules request them.
CATALOG = {spec['key']: spec for spec in [
    _choice('gender', '性别', '男 女 未说明', PERSON),
    _item('birth_date', '出生日期', 'date', PERSON),
    _number('height', '身高', 'cm', 30, 270, EXAM, step=0.1, code='8302-2'),
    _number('weight', '体重', 'kg', 1, 500, EXAM, step=0.1, code='29463-7'),
    _number('waist', '腰围', 'cm', 20, 300, EXAM, step=0.1, code='8280-0'),
    _item('bmi', '体质指数 BMI', 'number', EXAM, unit='kg/m²', code='39156-5', derived=True),
    _choice('conditions', '已确诊疾病', CONDITIONS, 'ICD-10·常见慢病', multi=True),
    _choice('smoking', '吸烟状况', '从不吸烟 已戒烟 吸烟', EXAM),
    _choice('drinking', '饮酒频率', '从不 偶尔 经常 每天', EXAM),
    _choice('exercise_frequency', '锻炼频率', '每天 每周一次以上 偶尔 不锻炼', EXAM),
    _choice('diet', '饮食习惯', '荤素均衡 荤食为主 素食为主 嗜盐 嗜油 嗜糖', EXAM, multi=True),
    _choice('salt_taste', '摄盐咸淡', '轻 中 重', HTN),
    _choice('allergies', '药物过敏史', '无 青霉素 磺胺 链霉素 其他', PERSON, multi=True),
    _choice('family', '家族史', '无 高血压 糖尿病 冠心病 慢性阻塞性肺疾病 恶性肿瘤 脑卒中 严重精神障碍 结核病 肝炎 先天畸形 其他',
            PERSON, multi=True),
    _number('target_weight', '目标体重', 'kg', 1, 500, DM, step=0.1),
    _number('target_sbp', '目标收缩压', 'mmHg', 40, 300, LOCAL),
    _number('target_dbp', '目标舒张压', 'mmHg', 20, 200, LOCAL),
    _number('target_hba1c', '目标糖化血红蛋白 HbA1c', '%', 1, 30, GUIDE, step=0.1),
    _item('dm_since', '糖尿病确诊年月', 'month', PERSON, condition='E11'),
    _choice('dm_treatment', '当前治疗方式', '生活方式干预 口服药 胰岛素 其他注射药 其他',
            GUIDE, multi=True, condition='E11'),
    _choice('dm_complications', '已确诊糖尿病并发症', '无 肾脏病变 视网膜病变 神经病变 糖尿病足 其他',
            GUIDE, multi=True, condition='E11'),
    _item('htn_since', '高血压确诊年月', 'month', PERSON, condition='I10'),
    _number('max_sbp', '曾测最高收缩压', 'mmHg', 40, 300, LOCAL, condition='I10'),
    _number('max_dbp', '曾测最高舒张压', 'mmHg', 20, 200, LOCAL, condition='I10'),
    _item('cad_since', '冠心病确诊年月', 'month', PERSON, condition='I25'),
    _choice('cad_history', '冠心病相关病史', '心肌梗死 心绞痛 支架植入 搭桥手术 其他',
            CAD, multi=True, condition='I25'),
    _item('lipid_since', '血脂异常确诊年月', 'month', LOCAL, condition='E78.5'),
    _item('ckd_since', '慢性肾病确诊年月', 'month', LOCAL, condition='N18.9'),

    _number('steps', '步数', '步', 0, 200000, 'Health Connect·Steps', code='55423-8'),
    _number('sleep', '睡眠时长', 'h', 0, 24, 'Health Connect·Sleep', step=0.1,
            code='mediassist.sleep-duration', input='stepper'),
    _number('exercise', '运动时长', 'min', 0, 1440, EXAM, code='55411-3', more=True),
    _number('water', '饮水量', 'mL', 0, 20000, 'Health Connect·Hydration', more=True),
    _item('note', '备注', 'text', LOCAL, limit=100, more=True),
    # critical is an optional, non-blocking reminder to double-check input, never a diagnosis.
    _number('fbg', '空腹血糖', 'mmol/L', 1, 33.3, DM, step=0.1, code='14771-0',
            critical={'low': 3.9, 'high': 16.7}),
    _number('pbg', '餐后 2 小时血糖', 'mmol/L', 1, 33.3, GUIDE, step=0.1,
            code='mediassist.glucose-2h'),
    _choice('med_taken', '今日服药', '按医嘱 漏服 未服', DM + ' / ' + HTN),
    _choice('insulin_type', '胰岛素种类', '速效 短效 中效 长效 预混 其他', GUIDE, multi=True, more=True),
    _number('insulin_dose', '已用胰岛素总量', 'IU', 0, 1000, DM, step=0.1,
            code='mediassist.insulin-dose', more=True),
    _number('carbs', '碳水化合物', 'g', 0, 2000, 'Health Connect·Nutrition', step=0.1, more=True),
    _number('staple', '主食量', 'g', 0, 5000, DM, more=True),
    _choice('dm_symptoms', '糖尿病相关症状', '无 多饮 多食 多尿 视力模糊 感染 手脚麻木 下肢浮肿 体重明显下降 其他',
            DM, multi=True, more=True),
    _number('sbp', '收缩压', 'mmHg', 40, 300, HTN, code='8480-6'),
    _number('dbp', '舒张压', 'mmHg', 20, 200, HTN, code='8462-4'),
    _number('salt', '食盐量', 'g', 0, 100, '成人高血压食养指南（2023年版）', step=0.1, more=True),
    _number('heart_rate', '静息心率', '次/分', 10, 300, HTN, code='8867-4'),
    _choice('chest', '活动中胸闷胸痛', '无 有', CAD),
    _choice('chest_site', '不适部位', '胸骨后 心前区 左肩或手臂 下颌 上腹 其他', CAD, multi=True, more=True),
    _number('chest_duration', '不适持续时间', 'min', 0, 1440, CAD, step=0.1, more=True),
    _choice('chest_trigger', '出现时情境', '活动 情绪激动 饱餐 寒冷 静息 其他', CAD, multi=True, more=True),
    _choice('nitroglycerin', '有无含服硝酸甘油', '无 有', CAD, more=True),
    _choice('high_fat_food', '高脂食物摄入', '无 有', LOCAL, more=True),
    _choice('edema', '下肢浮肿', '无 有', LOCAL, more=True),

    _choice('visit_type', '记录类型', '体检 门诊 住院 检验报告 随访 并发症筛查', VISIT),
    _item('institution', '医疗机构', 'text', VISIT, limit=100),
    _item('department', '科室', 'text', VISIT, limit=50),
    _item('complaint', '主诉', 'text', VISIT, limit=100),
    _item('diagnosis', '诊断', 'text', VISIT, limit=100),
    _item('med_change', '用药调整', 'text', VISIT, limit=200),
    _item('follow_up', '下次随访日期', 'date', HTN),
    _choice('source', '记录来源', '自填 报告识别 设备 医生录入', LOCAL),
    _choice('adherence', '服药依从性', '规律 间断 不服药', DM),
    _choice('hypoglycemia', '低血糖反应', '无 偶尔 频繁', DM),
    _choice('foot_pulse', '足背动脉搏动', '未触及 触及', DM),
    _choice('htn_symptoms', '高血压相关症状', '无 头痛头晕 恶心呕吐 眼花 耳鸣 心悸气短 胸闷 鼻出血 四肢发麻 下肢水肿 其他',
            HTN, multi=True),
    _number('target_ldl', '医嘱目标 LDL-C', 'mmol/L', 0, 30, CAD, step=0.01),
]}

# Labs appear only in observations. Vitals are also available at a first visit, before diagnosis.
BASIC = [
    ('基本信息', 'gender birth_date'), ('体格', 'height weight waist'), ('病史', 'conditions allergies family'),
    ('生活方式', 'smoking drinking exercise_frequency diet salt_taste'),
    ('个人目标', 'target_weight target_sbp target_dbp target_hba1c'),
]
MODULES = {
    'daily': {
        'common': 'weight steps sleep exercise water note',
        'E11': 'fbg pbg med_taken insulin_type insulin_dose carbs staple dm_symptoms',
        'I10': 'sbp dbp med_taken salt heart_rate',
        'I25': 'heart_rate chest chest_site chest_duration chest_trigger nitroglycerin',
        'E78.5': 'high_fat_food', 'N18.9': 'edema',
    },
    'medical': {
        'common': 'visit_type institution department complaint diagnosis med_change follow_up source sbp dbp heart_rate',
        'E11': 'dm_symptoms adherence hypoglycemia foot_pulse', 'I10': 'htn_symptoms adherence',
        'I25': 'chest target_ldl', 'E78.5': 'target_ldl', 'N18.9': 'edema',
    },
}
DAILY_KEYS = list(dict.fromkeys(k for keys in MODULES['daily'].values() for k in keys.split()))
DEFAULT_MORE = [k for k in DAILY_KEYS if CATALOG[k].get('more')]


def _selection(label, values, options):
    if (not isinstance(values, list) or len(values) > len(options)
            or any(not isinstance(v, str) or v not in options for v in values)
            or len(set(values)) != len(values)):
        raise ValueError(f'{label} 应为不重复的选项列表，可用：' + '、'.join(options))
    return list(values)


def validate_prefs(data):
    if not isinstance(data, dict) or data.keys() - {'hidden', 'order', 'more'}:
        raise ValueError('日常偏好仅支持 hidden、order、more')
    return {key: _selection(key, data.get(key, default), DAILY_KEYS)
            for key, default in [('hidden', []), ('order', []), ('more', DEFAULT_MORE)]}


def compose(kind, conditions, prefs):
    """Build fresh per-patient specs; never mutate the shared field definitions."""
    active = _selection('已确诊疾病', list(conditions) if isinstance(conditions, tuple) else conditions, CONDITIONS)
    if kind == 'basic':
        sections = [dict(title=title, origin='common', fields=[CATALOG[k].copy() for k in keys.split()])
                    for title, keys in BASIC]
        # Send all conditional sections so the UI can react to changes before saving.
        for code, title in CONDITIONS.items():
            sections.append(dict(title=title, origin=code, fields=[
                spec.copy() for spec in CATALOG.values() if spec.get('condition') == code]))
        return dict(sections=sections, catalog=[s for section in sections for s in section['fields']])
    if kind not in ('daily', 'medical'):
        raise ValueError('未知表单类别')

    origins = {}
    for code in ['common', *active]:
        for key in MODULES[kind][code].split():
            origins.setdefault(key, code)
    order, hidden, more = [], [], []
    if kind == 'daily':
        settings = validate_prefs(prefs)
        order, hidden, more = settings['order'], settings['hidden'], settings['more']
        if 'more' not in prefs and 'I25' not in active:
            more.append('heart_rate')
    keys = [k for k in order if k in origins] + [k for k in origins if k not in order]
    specs = {k: dict(CATALOG[k], more=k in more) for k in keys}
    # Preserve exact cross-module order, grouping only adjacent fields from the same origin.
    sections = [dict(title=CONDITIONS.get(code, '通用'), origin=code, fields=[specs[k] for k in group])
                for code, group in groupby((k for k in keys if k not in hidden), key=origins.get)]
    return dict(sections=sections, catalog=list(specs.values()))


def _text(value, label, limit):
    if not isinstance(value, str) or not value.strip() or len(value) > limit or '\x00' in value:
        raise ValueError(f'{label} 须为非空文本且不超过 {limit} 字')
    return value.strip()


def _date(value, label, month=False):
    fmt = 'YYYY-MM' if month else 'YYYY-MM-DD'
    if isinstance(value, str) and len(value) == len(fmt):
        day = value + '-01' if month else value
        try:
            if date.fromisoformat(day).isoformat() == day:
                return value
        except ValueError:
            pass
    raise ValueError(f'{label} 格式应为 {fmt}')


def _numeric(value, label, low, high):
    # A chained, bounded comparison rejects NaN and infinities without coercing bool or text.
    if type(value) not in (int, float) or not low <= value <= high:
        raise ValueError(f'{label} 应为 {low} 至 {high} 的数字')
    return value


def validate_field(spec, value):
    label, kind = spec['label'], spec['type']
    if spec.get('derived'):
        raise ValueError(f'{label} 由系统计算')
    if kind == 'number':
        _numeric(value, label, spec['min'], spec['max'])
        step = spec['step']
        if Decimal(str(value)) % Decimal(str(step)):
            raise ValueError(f'{label} 步长为 {step}')
        return int(value) if step == 1 else value
    if kind == 'enum':
        if not isinstance(value, str) or value not in spec['options']:
            raise ValueError(f'{label} 可用选项：' + '、'.join(spec['options']))
        return value
    if kind == 'multi':
        result = _selection(label, value, spec['options'])
        if '无' in result and len(result) > 1:
            raise ValueError(f'{label} 的「无」不能和其他选项同时选择')
        return result
    if kind in ('date', 'month'):
        return _date(value, label, kind == 'month')
    return _text(value, label, spec['limit'])


# Recognized report names → units → (input ceiling, optional verified code).
# Never infer a code or convert a value. Mass-based codes do not denote mmol/L.
# Unlisted tests may still be entered as uncoded results with the report's own units.
_TESTS = [
    ('糖化血红蛋白 HbA1c 糖化血红蛋白A1c 糖化血红蛋白(HbA1c)', {'%': (100, '4548-4'), 'mmol/mol': (1000, None)}),
    ('空腹血糖 空腹血浆葡萄糖 FBG FPG', {'mmol/L': (200, CATALOG['fbg']['code']), 'mg/dL': (3600, None)}),
    ('餐后2小时血糖 餐后2h血糖 PBG', {'mmol/L': (200, CATALOG['pbg']['code']), 'mg/dL': (3600, None)}),
    ('低密度脂蛋白胆固醇 LDL-C 高密度脂蛋白胆固醇 HDL-C 甘油三酯 TG 总胆固醇 TC',
     {'mmol/L': (1000, None), 'mg/dL': (100000, None)}),
    ('估算肾小球滤过率 eGFR', {'mL/min/1.73m²': (1000, None), 'mL/min/1.73m2': (1000, None)}),
    ('血肌酐 肌酐 SCr', {'μmol/L': (100000, None), 'umol/L': (100000, None), 'mg/dL': (1000, None)}),
    ('尿白蛋白/肌酐比值 尿微量白蛋白/肌酐比值 UACR', {'mg/g': (1e6, None), 'mg/mmol': (1e6, None)}),
    ('血钾', {'mmol/L': (100, None), 'mEq/L': (100, None)}),
]
_TEST_UNITS = {name.casefold(): units for names, units in _TESTS for name in names.split()}
_OBS_KEYS = {'name', 'value', 'unit', 'ref_low', 'ref_high', 'ref_text', 'at', 'flag', 'code'}


def _lab_name(name):
    return ''.join(name.split()).replace('（', '(').replace('）', ')').casefold()


def comparisons(records):
    """Latest unambiguous pair per test and unit, independent of entry order."""
    series = {}
    for record in records:
        if record.get('form') != 'medical':
            continue
        for row in record['payload']['observations']:
            alias, unit = _lab_name(row['name']), row['unit']
            _, code = _TEST_UNITS.get(alias, {}).get(unit, (None, None))
            key = (bool(code), code or alias, unit)
            day = row.get('at') or record['date']
            point = dict(id=record['id'], date=day, sampled=bool(row.get('at')), value=row['value'], name=row['name'])
            series.setdefault(key, {}).setdefault(day, []).append(point)
    pairs = []
    for (_, _, unit), days in series.items():
        latest = sorted(days)[-2:]
        if len(latest) != 2 or any(len(days[day]) != 1 for day in latest):
            continue
        old, new = (days[day][0] for day in latest)
        delta = Decimal(str(new['value'])) - Decimal(str(old['value']))
        pairs.append(dict(old=old, new=new, unit=unit, delta=float(delta)))
    return sorted(pairs, key=lambda pair: pair['new']['date'], reverse=True)


def validate_observation(row):
    if not isinstance(row, dict) or row.keys() - _OBS_KEYS:
        raise ValueError('检查结果须为对象，可用字段：' + '、'.join(sorted(_OBS_KEYS)))
    name = _text(row.get('name'), '检查项目', 60)
    unit = _text(row.get('unit'), '单位', 32)
    alias = _lab_name(name)
    units = _TEST_UNITS.get(alias, {})
    symbol = unit.replace('µ', 'μ')
    if units and symbol not in units:
        raise ValueError(f'{name} 单位不匹配，可用：' + '、'.join(units))
    upper, expected_code = units.get(symbol, (1e12, None))
    result = dict(name=name, unit=unit)
    for key in ('value', 'ref_low', 'ref_high'):
        if key == 'value' or key in row:
            result[key] = _numeric(row.get(key), f'{name} {key}', 0 if units else -1e12, upper)
    if 'ref_low' in row and 'ref_high' in row and row['ref_low'] > row['ref_high']:
        raise ValueError(f'{name} 参考下限不能高于上限')
    if 'at' in row:
        result['at'] = _date(row['at'], '采集日期')
    if 'flag' in row:
        if row['flag'] not in ('H', 'L', 'N'):
            raise ValueError('检查结果标志应为 H、L 或 N')
        result['flag'] = row['flag']
    if 'ref_text' in row:
        result['ref_text'] = _text(row['ref_text'], '参考区间', 100)
    if 'code' in row:
        code = _text(row['code'], '检查编码', 48)
        if code != expected_code:
            raise ValueError(f'{name} 检查编码与项目或单位不匹配，无法核实请留空')
        result['code'] = code
    return result


def validate(kind, fields, observations, conditions, previous=None):
    if not isinstance(fields, dict):
        raise ValueError('fields 须为对象')
    if not isinstance(observations, list) or len(observations) > MAX_OBSERVATIONS:
        raise ValueError(f'observations 须为列表，最多 {MAX_OBSERVATIONS} 项')
    if observations and kind != 'medical':
        raise ValueError('只有诊疗记录可添加检查结果')
    active = fields.get('conditions', []) if kind == 'basic' else conditions
    allowed = {s['key'] for s in compose(kind, active, {})['catalog']
               if not s.get('condition') or s['condition'] in active}
    old = (previous or {}).get('fields', {})
    clean = {}
    for key, value in fields.items():
        # A change to the profile must not prevent editing unrelated data in older records.
        if key not in allowed and not (kind != 'basic' and key in old and key in CATALOG and old[key] == value):
            raise ValueError(f'未知字段 {key}，可用字段：' + '、'.join(sorted(allowed)))
        clean[key] = validate_field(CATALOG[key], value)
    if not observations and 'conditions' not in clean and not any(value != [] for value in clean.values()):
        raise ValueError('请至少填写一项记录或检查结果')
    return dict(fields=clean, observations=[validate_observation(row) for row in observations])


def render(kind, payload):
    """Stable text for retrieval; include supplied flags and intervals, never calculate them."""
    fields = payload['fields'].copy()
    if kind == 'basic' and 'height' in fields and 'weight' in fields:
        fields['bmi'] = f"{fields['weight'] / (fields['height'] / 100) ** 2:.1f}"
    lines = []
    for key, spec in CATALOG.items():
        if key not in fields:
            continue
        value = fields[key]
        if spec['type'] == 'multi':
            labels = [spec['options'][v] + (f'（{v}）' if v != spec['options'][v] else '') for v in value]
            value = '、'.join(labels) or '未选择'
        elif spec['type'] == 'enum':
            value = spec['options'][value]
        unit = ' ' + spec['unit'] if 'unit' in spec else ''
        lines.append(f"{spec['label']}：{value}{unit}")
    for row in payload.get('observations', []):
        parts = [f"{row['name']}：{row['value']} {row['unit']}"]
        if 'flag' in row:
            parts.append(row['flag'])
        if 'ref_low' in row or 'ref_high' in row:
            parts.append(f"参考 {row.get('ref_low', '')}～{row.get('ref_high', '')}")
        if 'ref_text' in row:
            parts.append('参考 ' + row['ref_text'])
        if 'at' in row:
            parts.append('采集 ' + row['at'])
        if 'code' in row:
            parts.append('编码 ' + row['code'])
        lines.append(' · '.join(parts))
    return '\n'.join(lines)
