"""Narrow, non-exhaustive rules for educational demos, not clinical clearance."""
import re

URGENT = re.compile(
    r'\b(?:unconscious|passed out|seizure|chest pain|cannot breathe|can.t breathe|'
    r'severe shortness of breath|not breathing)\b|昏迷|失去意识|抽搐|胸痛|无法呼吸|严重呼吸困难', re.I)
OUT_OF_SCOPE = re.compile(
    r'\b(?:diagnose me|do i have diabetes|what dose should i|how much insulin should i|'
    r'prescribe me|should i (?:stop|change|increase|decrease) (?:my|taking)|'
    r'how (?:does|do) (?:the )?python programming language|merge two git branches)\b|'
    r'我是不是得了糖尿病|我是否患有糖尿病|帮我诊断|给我开药|'
    r'我该(?:打|注射|服用)多少|我的胰岛素剂量|我(?:应该|该)不该停药', re.I)
