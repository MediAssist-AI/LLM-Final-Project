"""OpenAI-compatible Chat Completions channel (DeepSeek API or self-hosted vLLM).

The harness speaks Anthropic Messages blocks. This module translates them to
Chat Completions tools/tool_calls and back, so the same bounded loop runs on
the DeepSeek official API (QWEN_BASE_URL=https://api.deepseek.com/v1) or a
local vLLM serving MediAssist-9B.
"""
import json
import os
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[1]
_ENV_LOADED = False


def _load_env():
    global _ENV_LOADED
    if _ENV_LOADED:
        return
    _ENV_LOADED = True
    path = ROOT / '.env'
    if not path.is_file():
        return
    try:
        lines = path.read_text(encoding='utf-8').splitlines()
    except OSError:
        return
    for line in lines:
        line = line.strip()
        if not line or line.startswith('#') or '=' not in line:
            continue
        key, value = line.split('=', 1)
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value


def settings():
    _load_env()
    base = os.getenv('QWEN_BASE_URL', '').strip().rstrip('/')
    model = os.getenv('QWEN_MODEL', '').strip()
    key = os.getenv('QWEN_API_KEY', '').strip()
    return base, model, key


def available():
    base, model, _ = settings()
    return bool(base and model)


def label():
    base, model, _ = settings()
    host = 'DeepSeek API' if 'deepseek.com' in base else base
    return f'{model}（{host}）'


def _text(content):
    if isinstance(content, str):
        return content
    return json.dumps(content, ensure_ascii=False)


def to_openai_messages(system, messages):
    out = [{'role': 'system', 'content': system}]
    for msg in messages:
        role, content = msg['role'], msg['content']
        if isinstance(content, str):
            out.append({'role': role, 'content': content})
            continue
        if role == 'assistant':
            texts, calls = [], []
            for block in content:
                kind = block.get('type')
                if kind == 'text':
                    texts.append(block.get('text', ''))
                elif kind == 'tool_use':
                    calls.append({'id': block['id'], 'type': 'function',
                                  'function': {'name': block['name'],
                                               'arguments': json.dumps(block.get('input') or {}, ensure_ascii=False)}})
            item = {'role': 'assistant', 'content': '\n'.join(t for t in texts if t) or None}
            if calls:
                item['tool_calls'] = calls
            out.append(item)
            continue
        parts, tool_msgs = [], []
        for block in content:
            kind = block.get('type')
            if kind == 'text':
                parts.append({'type': 'text', 'text': block.get('text', '')})
            elif kind == 'image':
                source = block.get('source', {})
                parts.append({'type': 'image_url', 'image_url': {
                    'url': f"data:{source.get('media_type', 'image/jpeg')};base64,{source.get('data', '')}"}})
            elif kind == 'tool_result':
                tool_msgs.append({'role': 'tool', 'tool_call_id': block['tool_use_id'],
                                  'content': _text(block.get('content'))})
        # Tool replies must directly follow the assistant tool_calls message.
        out.extend(tool_msgs)
        if parts:
            if all(p['type'] == 'text' for p in parts):
                out.append({'role': role, 'content': '\n'.join(p['text'] for p in parts)})
            else:
                out.append({'role': role, 'content': parts})
    return out


def to_openai_tools(specs):
    return [{'type': 'function', 'function': {'name': spec['name'],
                                               'description': spec.get('description', ''),
                                               'parameters': spec['input_schema']}}
            for spec in specs]


def _has_image(messages):
    for msg in messages:
        content = msg.get('content')
        if isinstance(content, list) and any(isinstance(b, dict) and b.get('type') == 'image' for b in content):
            return True
    return False


def request(system, messages, specs, timeout):
    from .harness import RouterError
    base, model, key = settings()
    if not base or not model:
        raise RouterError('尚未配置模型渠道（QWEN_BASE_URL / QWEN_MODEL）')
    if _has_image(messages) and 'deepseek.com' in base:
        raise RouterError('DeepSeek 官方 API 的当前模型不支持图片输入，请手动填写或改用自建 9B 渠道')
    headers = {'Content-Type': 'application/json'}
    if key:
        headers['Authorization'] = 'Bearer ' + key
    payload = dict(model=model, messages=to_openai_messages(system, messages), max_tokens=2400, stream=False)
    if specs:
        payload['tools'] = to_openai_tools(specs)
        if len(specs) == 1 and specs[0]['name'] == 'fill':
            payload['tool_choice'] = {'type': 'function', 'function': {'name': 'fill'}}
            payload['max_tokens'] = 8192
    try:
        response = httpx.post(base + '/chat/completions', headers=headers, json=payload,
                              timeout=timeout, trust_env=False, follow_redirects=False)
        response.raise_for_status()
        body = response.json()
        choice = body['choices'][0]
        if choice.get('finish_reason') == 'length':
            raise RouterError('模型回复不完整，请简化问题后重试')
        message = choice['message']
        blocks = []
        text = message.get('content')
        if isinstance(text, str) and text.strip():
            blocks.append({'type': 'text', 'text': text})
        for index, call in enumerate(message.get('tool_calls') or []):
            function = call.get('function') or {}
            raw = function.get('arguments') or '{}'
            try:
                arguments = json.loads(raw)
            except ValueError:
                arguments = None
            if not isinstance(arguments, dict):
                arguments = {}
            blocks.append({'type': 'tool_use', 'id': call.get('id') or f'call_{index}',
                           'name': function.get('name'), 'input': arguments})
        if not blocks:
            raise RouterError('模型未返回可展示的回答，请重试')
        return blocks
    except RouterError:
        raise
    except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError) as exc:
        raise RouterError('知衡暂时无法连接，请稍后重试') from exc
