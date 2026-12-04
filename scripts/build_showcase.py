"""Build a portable Pages site and a matching QR code."""
import argparse
from html import escape
from pathlib import Path
import shutil
from urllib.parse import urlsplit

import segno

ROOT = Path(__file__).resolve().parents[1]


def web_url(value: str) -> str:
    url = urlsplit(value)
    if url.scheme not in {"https", "http"} or not url.hostname or url.username or url.password:
        raise argparse.ArgumentTypeError("Provide a complete HTTP(S) URL without credentials.")
    return value


def build(output: Path, page_url: str, demo_url: str | None) -> None:
    source = ROOT / "site"
    output.mkdir(parents=True, exist_ok=True)
    link = demo_url or "#walkthrough"
    target = demo_url or page_url.rstrip("/") + "/#walkthrough"
    is_local = urlsplit(target).hostname in {"127.0.0.1", "localhost", "::1"}
    caption = "本机演示地址" if is_local else ("扫码打开 Demo" if demo_url else "扫码观看录屏")
    html = (source / "index.html").read_text(encoding="utf-8")
    for key, value in {"DEMO_LINK": link, "DEMO_LABEL": "打开交互 Demo" if demo_url else "打开备用演示",
                       "QR_LABEL": caption}.items():
        html = html.replace("{{" + key + "}}", escape(value, quote=True))
    (output / "index.html").write_text(html, encoding="utf-8")
    segno.make_qr(target, error="m").save(output / "demo-qr.png", scale=6, border=4)
    shutil.copyfile(source / "walkthrough.mp4", output / "walkthrough.mp4")
    (output / ".nojekyll").touch()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--page-url", type=web_url, required=True)
    parser.add_argument("--demo-url", type=web_url)
    args = parser.parse_args()
    build(args.output, args.page_url, args.demo_url)
