"""Run against a temporary database with Playwright and installed Chrome."""

import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.request import urlopen

from playwright.sync_api import sync_playwright

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / "evidence"
OUT.mkdir(exist_ok=True)
URL = "http://127.0.0.1:18731"


def check():
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page(viewport={"width": 1320, "height": 920})
        page.set_default_timeout(6000)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(URL)

        def login(uid):
            page.locator("#user").select_option(uid)
            page.fill("#password", "demo123")
            page.click("form button")
            page.wait_for_selector("#question")

        def ask(q, expected):
            page.fill("#question", q)
            page.click("#ask")
            page.wait_for_function(
                "s=>document.querySelector('#ask')?.disabled===false && document.querySelector('#messages').innerText.includes(s)",
                arg=expected,
            )

        login("lin")
        ask("差旅住宿标准是多少？", "300 元")
        ask("高管薪酬上限是多少？", "权限受限")
        assert "12 万元" not in page.locator("#messages").inner_text()
        page.screenshot(path=OUT / "sales.png", full_page=True)
        page.click("#exit")
        login("zhou")
        ask("高管薪酬上限是多少？", "12 万元")
        page.click("summary")
        page.screenshot(path=OUT / "hr.png", full_page=True)
        ask("高管薪酬上限是多少？", "12 万元")
        ask("海外仓保险费率？", "知识缺口")
        page.click("#exit")
        login("admin")
        page.locator("nav button").nth(1).click()
        page.wait_for_selector("#rows button")
        page.screenshot(path=OUT / "units.png", full_page=True)
        page.locator("nav button").nth(2).click()
        page.wait_for_selector("#faq button")
        page.screenshot(path=OUT / "stats.png", full_page=True)
        page.locator("#faq button").first.click()
        page.wait_for_selector("#faq button:has-text('更新')")
        page.locator("nav button").nth(3).click()
        page.wait_for_selector("#commit")
        page.screenshot(path=OUT / "org.png", full_page=True)
        page.click("#exit")
        login("zhou")
        ask("高管薪酬上限是多少？", "FAQ")
        page.screenshot(path=OUT / "faq.png", full_page=True)
        assert not errors, errors
        browser.close()
        print("Chrome walkthrough passed")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        env = {k: v for k, v in os.environ.items() if not k.startswith("KB_")}
        proc = subprocess.Popen(
            [
                sys.executable,
                "-c",
                "import main,uvicorn,sys;main.DB=main.Path(sys.argv[1]);uvicorn.run(main.app,port=18731,log_level='warning')",
                str(Path(tmp) / "demo.db"),
            ],
            cwd=ROOT,
            env=env,
        )
        try:
            for _ in range(60):
                if proc.poll() is not None:
                    raise RuntimeError("Server failed")
                try:
                    with urlopen(URL, timeout=0.5):
                        break
                except OSError:
                    time.sleep(0.25)
            check()
        finally:
            proc.terminate()
            proc.wait()
