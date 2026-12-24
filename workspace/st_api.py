"""Local Streamlit adapter. Every action goes through the existing Flask routes."""
import base64
from contextlib import closing
from datetime import datetime
from functools import lru_cache
from pathlib import Path
from tempfile import TemporaryDirectory

import httpx
import streamlit.components.v1 as components

from workspace import demo, harness, server, store

KINDS = {
    'basic': '基础档案', 'medical': '诊疗记录', 'daily': '日常记录',
    'plan': '慢病管理计划', 'diet': '饮食建议', 'exercise': '运动建议',
}
DATA = Path(__file__).resolve().parents[1] / 'data'
MAX_IMAGE = 4 * 1024**2


def format_time(timestamp):
    return datetime.fromisoformat(timestamp).astimezone().strftime('%Y-%m-%d %H:%M')


def ensure_examples():
    """Create only missing synthetic fixtures on a fresh checkout, never replace existing files."""
    destination = DATA / 'demo'
    names = [name for group in demo.EXAMPLES.values() for _, name in group]
    if all((destination / name).is_file() for name in names):
        return
    from third_party.lablens.render import available_font
    try:
        available_font()
    except RuntimeError:
        return  # Manual entry and uploads still work on machines with no CJK fonts.
    destination.mkdir(exist_ok=True, parents=True)
    with TemporaryDirectory(dir=destination) as temp:
        demo.generate(Path(temp))
        for file in Path(temp).iterdir():
            try:
                with (destination / file.name).open('xb') as new_file:
                    new_file.write(file.read_bytes())
            except FileExistsError:
                pass


def _validate(uri):
    if not isinstance(uri, str) or not uri or len(uri) > 4 * ((MAX_IMAGE + 2) // 3) + 32:
        raise ValueError('请使用 4 MB 以内的 PNG 或 JPEG 图片')
    harness.prepare_image(uri)
    return uri


def data_uri(upload):
    if getattr(upload, 'size', 0) > MAX_IMAGE or upload.type not in ('image/png', 'image/jpeg'):
        raise ValueError('请使用 4 MB 以内的 PNG 或 JPEG 图片')
    return _validate('data:' + upload.type + ';base64,' +
                     base64.b64encode(upload.getvalue()).decode('ascii'))


def image_bytes(uri):
    return base64.b64decode(uri.split(',', 1)[1], validate=True)


@lru_cache(maxsize=1)
def _paste_component():
    return components.declare_component('mediassist_paste', path=str(Path(__file__).with_name('paste')))


def paste_image(key):
    """An explicit, focused paste target. Never reads the clipboard in the background."""
    value = _paste_component()(key=key, default=None)
    return _validate(value) if value else None


class Api:
    """One shareable WSGI app, no shared cookies, patient state or database connections."""

    def __init__(self, database, model=None, seed=False):
        self.database = Path(database)
        self.app = server.create_app(path=self.database, model=model or harness.request_model)
        if seed:
            self.seed()

    def seed(self):
        with closing(store.connect(self.database)) as db, db:
            return demo.seed(db)

    def _request(self, method, path, **options):
        if not path.startswith(('/api/', '/examples/')) or '..' in path:
            raise ValueError('无效的工作台路径')
        transport = httpx.WSGITransport(app=self.app)
        with httpx.Client(transport=transport, base_url='http://127.0.0.1',
                          headers={'X-MediAssist': '1'}, trust_env=False) as client:
            response = client.request(method, path, **options)
        if not response.is_success:
            detail = '工作台请求失败，请刷新后重试'
            if response.headers.get('content-type', '').startswith('application/json'):
                detail = response.json().get('detail') or detail
            raise ValueError(detail)
        return response

    def get(self, path, **query):
        return self._request('GET', path, params=query).json()

    def post(self, path, payload):
        return self._request('POST', path, json=payload).json()

    def put(self, path, payload):
        return self._request('PUT', path, json=payload).json()

    def delete(self, path, **query):
        return self._request('DELETE', path, params=query).json()

    def image(self, path):
        try:
            response = self._request('GET', path)
        except ValueError:
            if path in ('/examples/outpatient.png', '/examples/followup.png'):
                from third_party.lablens.render import available_font
                try:
                    available_font()
                except RuntimeError as exc:
                    raise ValueError(str(exc)) from None
            raise
        if response.headers.get('content-type') != 'image/png':
            raise ValueError('无法读取示例图片')
        return _validate('data:image/png;base64,' + base64.b64encode(response.content).decode('ascii'))
