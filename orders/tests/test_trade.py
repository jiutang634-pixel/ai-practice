import io
import os
from concurrent.futures import ThreadPoolExecutor

import pytest
from fastapi.testclient import TestClient
from PIL import Image, ImageFont, ImageDraw
import main

SALE = "给中建八局科技城项目下200吨HRB400E螺纹钢，走2026-WZ-089合同，后天送到一号工地"
BUY = "采购 2026-CG-012 水泥500吨，金额22万元，明天送到二号仓"


def image_data():
    im = Image.new("RGB", (960, 530), "white")
    draw = ImageDraw.Draw(im)
    font = ImageFont.truetype(os.getenv("OCR_FONT", "msyh.ttc"), 42)
    for i, text in enumerate(
        ["合同 2026-CG-012", "42.5 水泥 500吨", "金额 22 万元", "明天送到二号仓"]
    ):
        draw.text((60, 42 + 105 * i), text, font=font, fill="black")
    f = io.BytesIO()
    im.save(f, "PNG")
    return f.getvalue()


def login(c, uid="lin"):
    assert c.post("/api/login", json={"uid": uid, "password": "demo123"}).is_success


@pytest.fixture
def c(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DB", tmp_path / "db")
    monkeypatch.delenv("ORDER_PASSWORD", raising=False)
    with TestClient(main.app) as client:
        login(client)
        yield client


def make(c, text=SALE + " 单价3500"):
    fields = c.post("/api/preview", json={"text": text}).json()["fields"]
    return c.post("/api/draft", json={"fields": fields}).json()


def send(c, d, **kwargs):
    return c.post(
        "/api/submit", json=dict(id=d["id"], v=d["v"], confirm=True, **kwargs)
    )


def test_missing(c):
    d = make(c, SALE)
    assert list(d["errors"]) == ["price"]
    assert send(c, d).status_code == 422
    p = c.post("/api/preview", json={"fields": d["fields"], "text": "3500"}).json()
    assert p["amount"] == "700000.00" and not p["errors"]
    assert not c.get("/api/state").json()["orders"]


def test_race_on_same_contract(c):
    drafts = [make(c), make(c)]
    with ThreadPoolExecutor(2) as pool:
        outcomes = list(pool.map(lambda d: send(c, d).status_code, drafts))
    assert sorted(outcomes) == [200, 409]
    assert len(c.get("/api/state").json()["orders"]) == 1


def test_amount_boundary_and_dates(c):
    fields = make(c)["fields"]

    def check(**changes):
        return c.post("/api/preview", json={"fields": {**fields, **changes}}).json()

    assert not check(qty="1", price="750000")["over"]
    assert check(qty="1", price="750000.01")["over"]
    assert "due" in check(due="2000-01-01")["errors"]
    assert "qty" in check(qty="-1")["errors"]
    assert "material" in check(material="水泥")["errors"]


def test_concurrent(c):
    d = make(c)
    with ThreadPoolExecutor(2) as pool:
        results = list(pool.map(lambda _: send(c, d).json(), range(2)))
    assert results[0]["no"] == results[1]["no"]
    state = c.get("/api/state").json()
    assert len(state["orders"]) == 1
    assert state["contracts"]["2026-WZ-089"]["used"] == "950000.00"
    assert send(c, make(c)).status_code == 409
    login(c, "zhou")
    assert not c.get("/api/state").json()["orders"]
    assert send(c, d).status_code == 403


def test_over(c):
    d = make(c, BUY)
    assert d["over"] and d["amount"] == "220000.00"
    assert send(c, d).status_code == 409
    r = send(c, d, reason="追加采购").json()
    assert r["status"] == "待特批"
    review = dict(no=r["no"], action="通过")
    login(c, "audit")
    assert c.post("/api/review", json=review).status_code == 409
    login(c, "admin")
    assert c.put(
        "/api/master",
        json=dict(kind="contract", key="2026-CG-012", limit=400000, max_count=10),
    ).is_success
    login(c, "audit")
    assert c.post("/api/review", json=review).is_success
    assert c.post("/api/review", json=review).status_code == 409


def test_excel(c):
    data = c.get("/api/template").content
    rows = c.post("/api/import", files={"file": ("example.xlsx", data)}).json()["rows"]
    assert len(rows) == 2
    for _ in range(2):
        for row in rows:
            assert not row["errors"]
            assert send(c, c.post("/api/draft", json=row).json()).is_success
    assert len(c.get("/api/state").json()["orders"]) == 2


def test_return_and_version(c):
    d = make(c)
    new = c.post("/api/draft", json=d).json()
    assert send(c, d).status_code == 409
    no = send(c, new).json()["no"]
    login(c, "audit")
    assert c.post("/api/review", json=dict(action="退回", no=no)).is_success
    login(c)
    state = c.get("/api/state").json()
    assert len(state["drafts"]) == 1 and state["contracts"]["2026-WZ-089"]["count"] == 3


def test_ocr(c):
    doc = c.post("/api/import", files={"file": ("test.png", image_data())}).json()
    print(doc)
    assert doc["doc"]["over"] and doc["doc"]["amount"] == "220000.00"
