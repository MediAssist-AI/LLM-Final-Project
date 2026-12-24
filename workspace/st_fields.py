"""Native inputs shared by the patient record and intake editors."""
import re
from datetime import date
from math import isfinite
from uuid import uuid4

import streamlit as st

from workspace.forms import MAX_OBSERVATIONS


def literal_label(value):
    """Keep names and other user text literal in Markdown-capable Streamlit labels."""
    return re.sub(r'([\\*_~\x60!<>\[\]$])', r'\\\1', ' '.join(value.split()))


def field_value(spec, value):
    spec = spec or {}
    options = spec.get('options', {})
    values = value if isinstance(value, list) else [value]
    text = '、'.join(str(options.get(item, item)) for item in values) or '未选择'
    return f"{text} {spec['unit']}" if spec.get('unit') else text


def lab_ref(row):
    bounds = ''
    if 'ref_low' in row or 'ref_high' in row:
        bounds = f"{row.get('ref_low', '')}～{row.get('ref_high', '')}"
    return ' · '.join(filter(None, [bounds, row.get('ref_text')]))


def lab_value(row):
    parts = [f"{row.get('value', '—')} {row.get('unit', '')}", row.get('flag')]
    if ref := lab_ref(row):
        parts.append('参考 ' + ref)
    if row.get('at'):
        parts.append('采集 ' + row['at'])
    if row.get('code'):
        parts.append('编码 ' + row['code'])
    return ' · '.join(filter(None, parts))


def _exclusive_none(key, previous):
    selected = st.session_state[key]
    if '无' in selected and len(selected) > 1:
        st.session_state[key] = [s for s in selected if s != '无'] if '无' in previous else ['无']


def day_input(label, value, key, *, disabled=False):
    current = date.fromisoformat(value) if value else None
    if current and key not in st.session_state:
        st.session_state[key] = current
    day = st.date_input(label, value=None, key=key, disabled=disabled,
                        min_value=min(current or date.today(), date(1900, 1, 1)),
                        max_value=max(current or date.today(), date(2200, 12, 31)))
    return day.isoformat() if day else None


def field(spec, value, key):
    """Return a JSON field value. An empty multiselect returns [], other blanks return None."""
    label, kind = spec['label'], spec['type']
    if kind == 'date':
        return day_input(label, value, key)
    if kind == 'number':
        cast = int if spec['step'] == 1 else float
        value = cast(value) if value is not None else None
    if key not in st.session_state and value is not None:
        st.session_state[key] = value
    if kind == 'number':
        low, high, step = (cast(spec[s]) for s in ('min', 'max', 'step'))
        raw = st.number_input(f"{label} · {spec['unit']}", min_value=low, max_value=high, step=step,
                              value=None, key=key, placeholder=f'{low:g} – {high:g}',
                              help='显示的区间为可填范围，不代表正常值范围。')
        critical = spec.get('critical')
        if critical and raw is not None and not critical['low'] <= raw < critical['high']:
            st.warning('请核对数值和单位。')
        return raw
    if kind == 'enum':
        options = spec['options']
        return st.selectbox(label, list(options), index=None, placeholder='未填',
                            format_func=options.get, key=key)
    if kind == 'multi':
        options = spec['options']
        return st.multiselect(label, list(options), format_func=options.get, placeholder='可多选',
                              key=key, on_change=_exclusive_none, args=(key, st.session_state.get(key, [])))
    if kind == 'month':
        raw = st.text_input(label, max_chars=7, placeholder='YYYY-MM', key=key)
    elif spec['limit'] > 100 or spec['key'] == 'note':
        raw = st.text_area(label, max_chars=spec['limit'], height=90, key=key)
    else:
        raw = st.text_input(label, max_chars=spec['limit'], key=key)
    return raw.strip() or None


def _lab_number(label, value, key):
    # A report has no universal decimal step. Keep the original precision on display.
    if key not in st.session_state and value is not None:
        st.session_state[key] = str(value)
    raw = st.text_input(label, key=key).strip()
    if not raw:
        return None
    try:
        number = float(raw)
        if isfinite(number):
            return int(number) if number.is_integer() and '.' not in raw else number
    except ValueError:
        pass
    st.warning('请填写数值。')
    return raw  # The server rejects non-numeric input rather than silently dropping it.


def _observation(row, prefix):
    def text(name, label, limit):
        return field(dict(key=name, label=label, type='text', limit=limit), row.get(name), prefix + name)

    first, second, third = st.columns([2, 1, 1])
    with first:
        name = text('name', '项目', 60)
    with second:
        value = _lab_number('数值', row.get('value'), prefix + 'value')
    with third:
        unit = text('unit', '单位', 32)
    values = dict(name=name, value=value, unit=unit)
    with st.expander('参考区间、标志与采集日期', expanded=bool(row.keys() - values.keys())):
        left, right = st.columns(2)
        with left:
            values['ref_low'] = _lab_number('参考下限', row.get('ref_low'), prefix + 'ref_low')
            values['ref_text'] = text('ref_text', '区间原文', 100)
            values['at'] = day_input('采集日期', row.get('at'), prefix + 'at')
        with right:
            values['ref_high'] = _lab_number('参考上限', row.get('ref_high'), prefix + 'ref_high')
            flags = dict(H='H', L='L', N='N')
            values['flag'] = field(dict(type='enum', label='报告标志', options=flags), row.get('flag'), prefix + 'flag')
            values['code'] = text('code', '检查编码', 48)
    return {k: v for k, v in values.items() if v is not None}


def observations(draft, prefix):
    """Edit report rows in place. A stable key per row prevents shifts after deletion."""
    rows = draft.setdefault('observations', [])
    if '_rows' not in draft or len(draft['_rows']) != len(rows):
        draft['_rows'] = [uuid4().hex for _ in rows]
    tokens = draft['_rows']

    def add():
        rows.append({})
        tokens.append(uuid4().hex)

    def remove(index):
        rows.pop(index)
        tokens.pop(index)

    for i, token in enumerate(tokens):
        key = f'{prefix}:lab:{token}:'
        with st.container(border=True):
            left, right = st.columns([3, 2])
            left.markdown(f'**检查项目 {i + 1}**')
            right.button('移除项目', key=key + 'remove', on_click=remove, args=(i,))
            rows[i] = _observation(rows[i], key)
    st.button('＋ 添加检查项目', key=prefix + ':add', disabled=len(rows) >= MAX_OBSERVATIONS, on_click=add)
    return rows
