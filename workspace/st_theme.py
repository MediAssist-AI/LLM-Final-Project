"""Use the original workbench's botanical artwork and colour tokens."""
import base64
from functools import lru_cache
from pathlib import Path
import re

import streamlit as st

HERE = Path(__file__).resolve().parent
STATIC = HERE / 'static'


@lru_cache(maxsize=24)
def asset(name, colour=None):
    source = (STATIC / 'index.html').read_text(encoding='utf-8')
    symbol = re.search(r'<symbol id="' + re.escape(name) + r'"(.*?)</symbol>', source, re.S)
    if not symbol:
        raise ValueError('未知图标')
    colour = colour or ('#147363' if name == 'mark' else '#76bba3')
    tag = '<svg xmlns="http://www.w3.org/2000/svg" fill="none" stroke="currentColor" stroke-width="1.7"'
    if name in ('botany', 'mark'):
        tag = '<svg xmlns="http://www.w3.org/2000/svg"'
    svg = (tag + symbol[1] + '</svg>').replace('currentColor', colour)
    return 'data:image/svg+xml;base64,' + base64.b64encode(svg.encode()).decode()


def brand():
    return f'<div class="ma-brand"><img alt="" src="{asset("mark", "#94dabc")}">MediAssist</div>'


def style():
    tokens = (STATIC / 'style.css').read_text(encoding='utf-8').split('}', 1)[0] + '}'
    css = (HERE / 'streamlit.css').read_text(encoding='utf-8')
    st.html('<style>' + tokens + css + '</style>')
