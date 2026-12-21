"""Browser acceptance for the cloud demo and the loopback Stop fixture."""

import argparse
from contextlib import contextmanager
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import tempfile
from time import monotonic, sleep
from urllib.request import urlopen

from playwright.sync_api import expect, sync_playwright


ROOT = Path(__file__).resolve().parents[1]
DEMO_QUESTION = "\u793a\u4f8b\u8d44\u6599\u7684\u4e3b\u9898\u662f\u4ec0\u4e48\uff1f"
SOURCE_ID = "demo-p001-c001"
OTHER_QUESTION = "Does the sample describe the weather?"
STOP_QUESTION = "Stop demonstration"
PARTIAL_TEXT = "Synthetic partial text for the cancellation check"


@contextmanager
def demo_server(entrypoint):
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        port = sock.getsockname()[1]
    url = f"http://127.0.0.1:{port}"
    env = {name: value for name, value in os.environ.items() if not name.upper().startswith("QWEN_")}
    env["PYTHONIOENCODING"] = "utf-8"
    with tempfile.TemporaryFile(mode="w+", encoding="utf-8") as log:
        process = subprocess.Popen(
            [sys.executable, "-m", "streamlit", "run", entrypoint,
             "--server.address", "127.0.0.1", "--server.port", str(port), "--server.headless", "true"],
            cwd=ROOT, env=env, stdout=log, stderr=subprocess.STDOUT,
            creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
        )
        try:
            deadline = monotonic() + 20
            while monotonic() < deadline and process.poll() is None:
                try:
                    with urlopen(url + "/_stcore/health", timeout=1) as response:
                        if response.read().strip() == b"ok":
                            break
                except OSError:
                    sleep(0.25)
            else:
                raise RuntimeError(f"{entrypoint} did not pass the health check")
            yield url
        except Exception:
            log.seek(0)
            print(log.read()[-6000:], file=sys.stderr)
            raise
        finally:
            if process.poll() is None:
                process.terminate()
                process.wait(timeout=10)


def ask(page, question):
    chat = page.locator('[data-testid="stChatInput"] textarea')
    chat.fill(question)
    chat.press("Enter")


def button(page, name):
    return page.get_by_role("button", name=name, exact=True)


def capture(page, artifacts, name):
    if artifacts is not None:
        page.screenshot(path=artifacts / name, animations="disabled")


def check_cloud(browser, url, artifacts):
    page = browser.new_page(viewport={"width": 1365, "height": 980})
    page.goto(url)
    expect(page.get_by_role("heading", name="MediAssist AI")).to_be_visible(timeout=15000)

    button(page, "Run the built-in example (Chinese)").click()
    citation = page.get_by_text("View cited source text", exact=True)
    expect(citation).to_be_visible(timeout=12000)
    citation.click()
    expect(page.get_by_text(re.compile(r"demo-p001-c001 .* Page 1"))).to_be_visible()
    capture(page, artifacts, "01-qa-citation.png")

    ask(page, OTHER_QUESTION)
    expect(page.locator('[data-testid="stAlert"]').filter(has_text="\u6ca1\u6709\u8986\u76d6")).to_be_visible(timeout=12000)

    sidebar = page.locator('[data-testid="stSidebar"]')
    button(sidebar, "New chat").first.click()
    expect(citation).to_have_count(0)
    old_thread = button(sidebar, DEMO_QUESTION)
    old_thread.click()
    expect(citation).to_be_visible(timeout=12000)
    old_thread.hover()
    sidebar.get_by_test_id("stPopoverButton").first.click()
    title = page.get_by_role("textbox", name="Chat name")
    expect(title).to_have_value(DEMO_QUESTION)
    title.fill("Citation rehearsal")
    button(page, "Rename").click()
    thread = button(sidebar, "Citation rehearsal")
    expect(thread).to_be_visible()
    expect(citation).to_be_visible()
    popover = page.get_by_test_id("stPopoverBody")
    page.get_by_role("heading", name="MediAssist AI").click()
    expect(popover).to_be_hidden()
    capture(page, artifacts, "02-chat-history.png")
    thread.hover()
    sidebar.get_by_test_id("stPopoverButton").first.click()
    expect(popover).to_be_visible()
    expect(title).to_have_value("Citation rehearsal")
    button(popover, "Delete").click()
    expect(thread).to_have_count(0)
    expect(citation).to_have_count(0)

    page.get_by_role("tab", name="Evidence tools").click()
    source = page.get_by_role("textbox", name="Source ID")
    source.fill(SOURCE_ID)
    button(page, "Search").click()
    expect(page.get_by_text(re.compile(r"demo-p001-c001 .* Page 1"))).to_be_visible()
    capture(page, artifacts, "03-evidence-tool.png")
    source.fill("unknown-demo-source")
    button(page, "Search").click()
    expect(page.get_by_text("No source was found.", exact=True)).to_be_visible()

    page.get_by_text("Search the knowledge base", exact=True).click()
    search = page.get_by_role("textbox", name="Search question")
    button(page, "Search").click()
    expect(page.get_by_text(re.compile(r"\(INVALID_INPUT\)"))).to_be_visible()
    search.fill(DEMO_QUESTION)
    button(page, "Search").click()
    expect(page.get_by_text(re.compile(r"demo-p001-c001 .* Page 1"))).to_be_visible()

    page.get_by_role("tab", name="PDF summary").click()
    expect(page.get_by_text(re.compile("25 MiB and 30 pages"))).to_be_visible()
    button(page, "Summarize the built-in two-page sample").click()
    for number in (1, 2):
        expect(page.get_by_text(f"Original page(s): {number}", exact=True)).to_be_visible()
    with page.expect_download() as download:
        button(page, "Download the two-page sample PDF").click()
    with tempfile.TemporaryDirectory(prefix="mediassist-sample-") as tmp:
        sample = artifacts / "reading-card.pdf" if artifacts else Path(tmp) / "reading-card.pdf"
        download.value.save_as(sample)
        uploader = page.locator('input[type="file"]')
        uploader.set_input_files(sample)
        expect(page.get_by_role("heading", name="reading-card.pdf")).to_have_count(0)
        expect(page.get_by_text(re.compile(r"Selected file: 1\.9 KiB"))).to_be_visible()
        button(page, "Generate summary").click()
        expect(page.get_by_role("heading", name="reading-card.pdf")).to_be_visible()
        for number in (1, 2):
            expect(page.get_by_text(f"Original page(s): {number}", exact=True)).to_be_visible()
        if artifacts is not None:
            page.set_viewport_size({"width": 1365, "height": 1250})
            expect(page.get_by_text("Original page(s): 2", exact=True)).to_be_in_viewport()
            capture(page, artifacts, "04-pdf-summary.png")
        uploader.set_input_files(
            {"name":"invalid.pdf", "mimeType":"application/pdf", "buffer":b"Broken PDF"}
        )
        button(page, "Generate summary").click()
        expect(page.get_by_text(re.compile(r"\(PDF_INVALID\)"))).to_be_visible()
        expect(page.get_by_role("heading", name="reading-card.pdf")).to_have_count(0)
        uploader.set_input_files(
            {"name":"too-large.pdf", "mimeType":"application/pdf", "buffer":b"0" * (26 * 1024**2)}
        )
        expect(page.get_by_text(re.compile(r"must be|maximum|too large", re.I)).last).to_be_visible()
        expect(button(page, "Generate summary")).to_be_disabled()
    page.get_by_role("tab", name="Knowledge Q&A").click()
    simulate = button(page, "Simulate slow answer")
    simulate.click()
    stop = button(page, "Stop")
    expect(stop).to_be_visible(timeout=5000)
    expect(simulate).to_be_disabled()
    expect(page.get_by_text(re.compile("15 seconds without a model"))).to_be_visible()
    stop.click()
    expect(page.get_by_text("Generation stopped.", exact=True)).to_be_visible(timeout=6000)
    expect(citation).to_have_count(0)
    expect(stop).to_have_count(0)
    expect(simulate).to_be_enabled()
    button(page, "Run the built-in example (Chinese)").click()
    expect(citation).to_be_visible(timeout=5000)
    simulate.click()
    expect(stop).to_be_visible(timeout=5000)
    expect(page.get_by_text("View cited source text", exact=True)).to_have_count(2, timeout=21000)
    expect(stop).to_have_count(0)
    page.get_by_role("combobox").click()
    page.get_by_role("option", name="简体中文", exact=True).click()
    expect(button(page, "模拟慢速回答")).to_be_visible()
    page.get_by_role("tab", name="PDF 摘要").click()
    button(page, "使用内置两页示例生成摘要").click()
    expect(page.get_by_role("heading", name="离线演示", exact=True)).to_be_visible()
    expect(page.get_by_text("原文页码：2", exact=True)).to_be_visible()
    expect(page.get_by_text("Offline demonstration", exact=True)).to_have_count(0)
    page.locator('input[type="file"]').set_input_files(ROOT / "docs/demo/reading-card.pdf")
    expect(page.get_by_text("已选择文件：1.9 KiB。", exact=True)).to_be_visible()
    button(page, "生成摘要").click()
    expect(page.get_by_role("heading", name="离线演示", exact=True)).to_be_visible()
    expect(page.get_by_text("原文页码：2", exact=True)).to_be_visible()
    capture(page, artifacts, "07-zh-pdf.png")
    page.get_by_role("tab", name="知识问答").click()
    button(sidebar, "新建对话").first.click()
    expect(page.get_by_text("查看引用原文", exact=True)).to_have_count(0)
    expect(button(sidebar, "新建对话")).to_have_count(2)
    button(page, "模拟慢速回答").click()
    expect(button(page, "停止")).to_be_visible()
    capture(page, artifacts, "06-simulated-answer.png")
    button(page, "停止").click()
    expect(page.get_by_text("已停止生成。", exact=True)).to_be_visible()
    button(sidebar, DEMO_QUESTION).last.hover()
    sidebar.get_by_test_id("stPopoverButton").filter(visible=True).last.click(timeout=6000)
    expect(page.get_by_role("textbox", name="对话名称")).to_have_value(DEMO_QUESTION)
    capture(page, artifacts, "08-title-prefill.png")
    page.close()
    print("Cloud: Q&A, citation, refusal, history, both evidence tools, and PDF checks passed.")


def check_stop(browser, url, artifacts):
    page = browser.new_page(viewport={"width": 1365, "height": 980})
    page.goto(url)
    expect(page.get_by_role("heading", name="MediAssist AI")).to_be_visible(timeout=15000)
    ask(page, STOP_QUESTION)
    stop = button(page, "Stop")
    expect(stop).to_be_visible(timeout=12000)
    expect(page.get_by_text(PARTIAL_TEXT)).to_have_count(0)
    stop.click()
    expect(page.get_by_text("Generation stopped.", exact=True)).to_be_visible(timeout=12000)
    expect(stop).to_have_count(0)
    expect(page.get_by_text(PARTIAL_TEXT)).to_have_count(0)
    capture(page, artifacts, "05-stop-generation.png")
    button(page, "Run the built-in example (Chinese)").click()
    expect(page.get_by_text("View cited source text", exact=True)).to_be_visible(timeout=12000)
    page.close()
    print("Stop: cancellation, no partial answer, and follow-up Q&A passed.")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--browser-channel", help="Installed Chromium channel such as msedge")
    parser.add_argument("--artifacts", type=Path, help="Optional folder for screenshots and sample PDF")
    args = parser.parse_args()
    if args.artifacts is not None:
        args.artifacts.mkdir(parents=True, exist_ok=True)
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(channel=args.browser_channel)
        try:
            with demo_server("cloud/streamlit_app.py") as url:
                check_cloud(browser, url, args.artifacts)
            with demo_server("scripts/stop_demo.py") as url:
                check_stop(browser, url, args.artifacts)
        finally:
            browser.close()
