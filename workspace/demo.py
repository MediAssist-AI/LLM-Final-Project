"""Synthetic patient and offline screenshot fixtures. Never read patient data to render images."""
import argparse
import json
import random
from contextlib import closing
from datetime import date, timedelta
from pathlib import Path

DEMO_ID = 'demo-chen-yiran'
DEMO_NAME = '陈亦然（合成示例）'
EXAMPLES = {
    'medical': [('糖化与空腹血糖', 'hba1c.png'), ('空腹血糖与血脂', 'biochem.png'),
                ('肾功能与尿白蛋白', 'renal.png'), ('出院小结', 'discharge.png')],
    'basic': [('既往病史与健康档案', 'history.png')],
    'daily': [('健康设备日报', 'device.png')],
}


def outpatient_image():
    """One fictional outpatient encounter, including the result used in the follow-up demo."""
    from third_party.lablens.render import sheet

    img, draw, text = sheet(1120, 1340)
    ink, teal = '#193343', '#146454'
    text(560, 125, '示例市中心医院', 36, ink, 'mm', True)
    text(560, 190, '门 诊 病 历', 46, ink, 'mm', True)
    draw.line((55, 249, 1065, 249), fill=ink, width=3)
    text(60, 295, '陈*然       男       58 岁', 28)
    text(1060, 295, '全科医学科      就诊日期：2026-03-12', 28, anchor='rm')
    rows = [
        ('主诉', ['居家血糖波动 2 周，来院复查。']),
        ('现病史', ['近 2 周监测血糖有波动，今日至门诊复查糖化血红蛋白。']),
        ('既往史', ['2018 年 4 月确诊 2 型糖尿病，2015 年 9 月确诊高血压，',
                  '2023 年 5 月确诊冠心病。']),
        ('过敏史', ['对青霉素过敏。']),
        ('个人史', ['已戒烟，偶尔饮酒。']),
        ('家族史', ['父亲有高血压病史，母亲有糖尿病病史。']),
        ('体格检查', ['身高 165 cm，体重 72 kg，腰围 88 cm。',
                   '血压 138/86 mmHg，静息心率 76 次/分。']),
        ('辅助检查', ['2026-03-12  糖化血红蛋白  8.1 %  ↑  （参考区间 4.0–6.0 %）']),
        ('门诊诊断', ['2 型糖尿病、高血压、冠心病。']),
        ('随诊安排', ['下次随访日期：2026-06-12。']),
    ]
    y = 380
    for label, lines in rows:
        draw.line((55, y - 41, 1065, y - 41), fill='#D8E1E3', width=2)
        text(60, y, label, 28, teal, bold=True)
        for line in lines:
            text(244, y, line, 27, ink)
            y += 46
        y += 34
    draw.line((55, 1260, 1065, 1260), fill=ink, width=2)
    text(60, 1299, '门诊电子病历    /    合成示例', 23, teal)
    text(1060, 1299, '第 1 页，共 1 页', 23, ink, 'rm')
    return img


def followup_image():
    from third_party.lablens.render import render_image

    day = '2026-06-12'
    case = dict(date=day, fields=dict(institution='示例市中心医院', department='全科医学科', source='检验科'),
                observations=list(_observations(day, dict(hba1c=7.2))))
    return render_image(case, '陈*然       男       58 岁', '糖化血红蛋白', '全血')


def _daily(today):
    rng = random.Random(602)
    missed = set(rng.sample(range(14), 3))
    for i in range(14):
        day = today - timedelta(days=14 - i)
        yield dict(kind='daily', date=day.isoformat(), fields=dict(
            weight=rng.randint(715, 726) / 10, steps=rng.randrange(3200, 8601, 10),
            sleep=rng.randint(11, 16) / 2, exercise=rng.randrange(0, 46, 5),
            fbg=rng.randint(62, 76) / 10, pbg=rng.randint(85, 124) / 10,
            sbp=rng.randint(128, 146), dbp=rng.randint(78, 92), heart_rate=rng.randint(63, 82),
            med_taken='漏服' if i in missed else '按医嘱', chest='无'))


def _observations(day, measurements):
    # JSON subset of YAML: only names, units and reference bounds from LabLens.
    path = Path(__file__).resolve().parents[1] / 'third_party/lablens/indicators_biochem.yaml'
    items = json.loads(path.read_text(encoding='utf-8'))
    items['glu'].update(name='空腹血糖', code='14771-0')
    items['hba1c'].update(code='4548-4')
    items['egfr'].update(unit='mL/min/1.73m²')
    items['k'].update(name='血钾')
    # Fixture-only intervals, not clinical cutoffs. BNP is not NT-proBNP.
    items['uacr'] = dict(name='尿白蛋白/肌酐比值', unit='mg/g', ref_high=30)
    items['bnp'] = dict(name='B型利钠肽', unit='pg/mL', ref_high=100)
    for key, value in measurements.items():
        spec = items[key]
        lo, hi = spec.get('ref_low'), spec.get('ref_high')
        flag = 'L' if lo is not None and value < lo else 'H' if hi is not None and value > hi else 'N'
        ref = f'≤ {hi}' if lo is None else f'≥ {lo}' if hi is None else f'{lo} - {hi}'
        fields = {k: v for k, v in spec.items() if k != 'source' and v is not None}
        yield dict(fields, value=value, flag=flag, ref_text=ref, at=day)


def _records(today):
    """Single source for the seed, PNGs and per-image ground truth."""
    yield dict(kind='basic', date='2026-09-14', fields=dict(
        gender='男', birth_date='1968-03-12', height=165, weight=72, waist=88,
        conditions=['E11', 'I10', 'I25'], dm_since='2018-04', htn_since='2015-09', cad_since='2023-05',
        smoking='已戒烟', drinking='偶尔', salt_taste='中', allergies=['青霉素'], family=['高血压', '糖尿病'],
        target_hba1c=7.0, target_sbp=130, target_dbp=80))
    hospital = '示例市中心医院'
    diagnosis = '2型糖尿病、高血压、冠心病'
    yield dict(kind='medical', date='2026-09-14', fields=dict(
        visit_type='门诊', institution=hospital, department='全科医学科', complaint='初诊建档，近期居家血糖波动。',
        diagnosis=diagnosis, med_change='已核对既往用药，未调整。', follow_up='2026-11-10', source='医生录入'))
    day = '2026-11-10'
    yield dict(kind='medical', date=day, fields=dict(
        visit_type='住院', institution=hospital, department='心血管内科', complaint='复诊时诉活动后胸闷，休息后缓解。',
        diagnosis=diagnosis, med_change='住院期间核对用药，出院时未调整。', follow_up='2026-12-08', source='医生录入'),
        observations=list(_observations(day, dict(ctni=0.012, bnp=68, ckmb=2.4))))
    day = '2026-12-08'
    yield dict(kind='medical', date=day, fields=dict(
        visit_type='检验报告', institution=hospital, department='检验科', source='报告识别'),
        observations=list(_observations(day, dict(hba1c=7.2, glu=6.9, ldl_c=3.4, tg=2.1, hdl_c=1.0,
                                                  egfr=92, crea=78, uacr=18, k=4.2))))
    yield from _daily(today)


def seed(db, today: date | None = None):
    """Insert once by reserved ID, atomically, without committing any outer transaction."""
    from . import store

    db.execute('SAVEPOINT demo_seed')
    try:
        inserted = db.execute('INSERT INTO profiles(id,name) VALUES(?,?) ON CONFLICT(id) DO NOTHING',
                              (DEMO_ID, DEMO_NAME))
        if inserted.rowcount:
            store.new_session(db, DEMO_ID)
            for record in _records(today or date.today()):
                store.save_record(db, DEMO_ID, record)
    except BaseException:
        db.execute('ROLLBACK TO demo_seed')
        raise
    finally:
        db.execute('RELEASE demo_seed')
    return DEMO_ID


def _summary(fields):
    from jinja2 import Template

    template = Template('''主诉|{{ complaint }}
入院诊断|{{ diagnosis }}
诊疗经过|完成心肌标志物检查及观察，出院时未再诉胸闷。
出院诊断|{{ diagnosis }}
出院医嘱|{{ med_change }}
随诊建议|下次随访日期：{{ follow_up }}''')
    return [line.split('|', 1) for line in template.render(**fields).splitlines()]


def _screen(case):
    from third_party.lablens.render import sheet

    f = case['fields']
    if case['kind'] == 'basic':
        title = '健康档案  /  既往病史'
        rows = [
            ('性别  /  出生日期', f"{f['gender']}    {f['birth_date']}"),
            ('身高  /  体重  /  腰围', f"{f['height']} cm    {f['weight']} kg    {f['waist']} cm"),
            ('2型糖尿病  ·  确诊年月', f['dm_since']), ('高血压  ·  确诊年月', f['htn_since']),
            ('冠心病  ·  确诊年月', f['cad_since']), ('吸烟状况', f['smoking']),
            ('饮酒频率', f['drinking']), ('摄盐咸淡', f['salt_taste']),
            ('药物过敏史', '、'.join(f['allergies'])), ('家族史', '、'.join(f['family'])),
            ('目标糖化血红蛋白', f"{f['target_hba1c']} %"),
            ('目标血压', f"{f['target_sbp']} / {f['target_dbp']} mmHg"),
        ]
    else:
        title = '健康设备  /  每日记录'
        rows = [
            ('体重', f"{f['weight']} kg"), ('步数', f"{f['steps']} 步"),
            ('睡眠时长', f"{f['sleep']} 小时"), ('运动时长', f"{f['exercise']} 分钟"),
            ('空腹血糖', f"{f['fbg']} mmol/L"), ('餐后 2 小时血糖', f"{f['pbg']} mmol/L"),
            ('收缩压', f"{f['sbp']} mmHg"), ('舒张压', f"{f['dbp']} mmHg"),
            ('静息心率', f"{f['heart_rate']} 次/分"), ('今日服药（自记）', f['med_taken']),
            ('活动中胸闷胸痛（自记）', f['chest']),
        ]
    end = 258 + 86 * len(rows)
    img, draw, text = sheet(900, end + 60, '#EEF5F4')
    draw.rounded_rectangle((42, 109, 52, 158), 5, fill='#00896D')
    text(76, 133, title, 39, bold=True)
    text(45, 205, f"陈*然      {case['date']}", 28, '#435C62')
    draw.rounded_rectangle((36, 258, 864, end), 25, fill='white')
    for i, (label, value) in enumerate(rows):
        y = 301 + i * 86
        if i:
            draw.line((72, y - 43, 828, y - 43), '#D8E4E4', 2)
        text(72, y, label, 31, '#435C62')
        text(828, y, value, 31, anchor='rm', bold=True)
    return img


def generate(directory: Path, today: date | None = None):
    """Render OCR examples from fixture data only; never open a database."""
    from third_party.lablens.render import render_image

    basic, _, discharge, report, *days = _records(today or date.today())
    directory.mkdir(parents=True, exist_ok=True)
    truth = {'history.png': basic, 'device.png': days[-1], 'discharge.png': discharge}
    for name in ('history.png', 'device.png'):
        _screen(truth[name]).save(directory / name)

    def patient(case):
        born = date.fromisoformat(basic['fields']['birth_date'])
        day = date.fromisoformat(case['date'])
        age = day.year - born.year - ((day.month, day.day) < (born.month, born.day))
        return f"姓名：陈*然       性别：{basic['fields']['gender']}       年龄：{age} 岁"

    summary = _summary(discharge['fields'])
    render_image(discharge, patient(discharge) + '     住院号：SYN-000123', '心肌标志物', '血清',
                 summary).save(directory / 'discharge.png')
    # Glucose appears in both relevant panels, but only once in the combined visit.
    panels = [('hba1c.png', '糖化与空腹血糖', '全血、血清', {'糖化血红蛋白', '空腹血糖'}),
              ('biochem.png', '空腹血糖与血脂', '血清', {'空腹血糖', '低密度脂蛋白胆固醇', '甘油三酯', '高密度脂蛋白胆固醇'}),
              ('renal.png', '肾功能与尿白蛋白', '血清、尿液', {'估算肾小球滤过率', '肌酐', '尿白蛋白/肌酐比值', '血钾'})]
    for filename, label, specimen, names in panels:
        items = [item for item in report['observations'] if item['name'] in names]
        truth[filename] = dict(report, observations=items)
        render_image(truth[filename], patient(report), label, specimen).save(directory / filename)
    (directory / 'ground_truth.json').write_text(json.dumps(truth, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--db', type=Path, help='SQLite file for --seed')
    parser.add_argument('--seed', action='store_true', help='create the synthetic profile if absent')
    parser.add_argument('--generate', type=Path, metavar='DIR', help='write demo images and ground truth')
    args = parser.parse_args()
    if args.seed != bool(args.db) or not (args.seed or args.generate):
        parser.error('specify --db PATH --seed and/or --generate DIR')
    if args.generate:
        generate(args.generate)
    if args.seed:
        from . import store

        args.db.parent.mkdir(parents=True, exist_ok=True)
        with closing(store.connect(args.db)) as db:
            store.initialize(db)
            print(seed(db))


if __name__ == '__main__':
    main()
