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
URL = "http://127.0.0.1:18732"


def check():
    with sync_playwright() as pw:
        browser = pw.chromium.launch(channel="chrome", headless=True)
        page = browser.new_page(viewport={"width": 1320, "height": 920})
        page.set_default_timeout(6000)
        errors = []
        page.on("pageerror", lambda e: errors.append(str(e)))
        page.goto(URL)

        sys.path.insert(0, str(ROOT))
        from test_trade import image_data

        page.fill("#pwd", "demo123")
        page.click("form button")
        page.click("#float")
        page.click("#example")
        page.click("#send")
        page.wait_for_selector("#fprice.bad")
        page.click("#size")
        page.fill("#text", "单价3500")
        page.click("#send")
        page.wait_for_function(
            "document.querySelector('#amount').textContent.includes('700,000')"
        )
        page.click("#save")
        page.wait_for_selector("#saved button")
        page.click("#size")
        page.click("#size")
        assert page.input_value("#fprice") == "3500"
        page.screenshot(path=OUT / "sale.png", full_page=True)
        page.on("dialog", lambda d: d.accept())
        page.click("#submit")
        page.wait_for_selector("#list button")
        page.click("#list button")
        page.screenshot(path=OUT / "detail.png")
        page.click("#back")
        page.click("#launch")
        page.set_input_files(
            "#upload",
            dict(name="ticket.png", mimeType="image/png", buffer=image_data()),
        )
        page.wait_for_selector("#apply", timeout=90000)
        page.click("#apply")
        page.wait_for_selector("#warning.bad")
        assert "220,000" in page.inner_text("#amount")
        page.screenshot(path=OUT / "ocr.png")
        file = page.request.get(URL + "/api/template").body()
        page.set_input_files(
            "#upload",
            dict(name="orders.xlsx", mimeType="application/octet-stream", buffer=file),
        )
        page.click("#multi")
        page.wait_for_function(
            "document.querySelectorAll('#batch summary').length===2 && [...document.querySelectorAll('#batch summary')].every(s=>s.textContent.includes('已提交'))"
        )
        page.screenshot(path=OUT / "batch.png")
        assert not errors, errors
        browser.close()
        print("Orders Chrome workflow passed")


if __name__ == "__main__":
    with tempfile.TemporaryDirectory() as tmp:
        env = {k: v for k, v in os.environ.items() if not k.startswith("ORDER_")}
        proc = subprocess.Popen(
            [
                sys.executable,
                "-c",
                "import main,uvicorn,sys;main.DB=main.Path(sys.argv[1]);uvicorn.run(main.app,port=18732,log_level='warning')",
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
