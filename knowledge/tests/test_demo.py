import io
import json

import pytest
from docx import Document
from fastapi.testclient import TestClient

import engine
import main


@pytest.fixture
def client(tmp_path, monkeypatch):
    monkeypatch.setattr(main, "DB", tmp_path / "test.db")
    for name in ("KB_MODEL", "KB_CHAT_URL", "KB_DEMO_PASSWORD"):
        monkeypatch.delenv(name, raising=False)
    with TestClient(main.app) as c:
        yield c


def login(c, uid):
    assert c.post("/api/login", json={"user": uid, "password": "demo123"}).is_success


def ask(c, q, thread="test"):
    r = c.post("/api/chat", json={"question": q, "thread": thread})
    assert r.status_code == 200
    events = [json.loads(x[6:]) for x in r.text.splitlines() if x]
    return "".join(e.get("text", "") for e in events), events[-1]


def test_identity(client):
    assert client.get("/api/history").status_code == 401
    login(client, "lin")
    assert client.get("/api/units").status_code == 403
    assert client.delete("/api/units/1").status_code == 403
    client.post("/api/logout")
    assert client.get("/api/me").status_code == 401


def test_config(client):
    login(client, "admin")
    cfg = client.get("/api/org").json()
    cfg["depts"]["合规部"] = "总部"
    cfg["roles"]["巡检"] = ["read", "chat"]
    cfg["users"]["lin"]["role"] = "巡检"
    assert client.put("/api/org", json=cfg).is_success
    cfg["depts"]["总部"] = "合规部"
    assert client.put("/api/org", json=cfg).status_code == 422
    login(client, "lin")
    assert client.get("/api/units").is_success
    assert client.delete("/api/units/1").status_code == 403
    assert client.get("/api/org").status_code == 403


def test_local_model(client):
    import os

    if not os.getenv("TEST_KB_MODEL"):
        pytest.skip("start finetune/serve.py and set TEST_KB_MODEL=lora")
    login(client, "admin")
    cfg = client.get("/api/org").json()
    cfg["model"] = os.environ["TEST_KB_MODEL"]
    assert client.put("/api/org", json=cfg).is_success
    login(client, "lin")
    text, info = ask(client, "差旅住宿标准是多少？")
    print(text, info)
    assert "300" in text and info["mode"] == cfg["model"]
    assert ask(client, "高管薪酬上限是多少？")[1]["mode"] == "权限受限"


@pytest.mark.parametrize(
    "uid,expected", [("lin", False), ("zhou", True), ("chen", True)]
)
def test_grants(client, uid, expected):
    login(client, uid)
    text, info = ask(client, "高管薪酬上限是多少？")
    assert ("12 万元" in text) == expected
    assert bool(info["sources"]) == expected
    assert "300 元" in ask(client, "差旅住宿标准是多少？")[0]
    assert bool(ask(client, "个人培训")[1]["sources"]) == (uid == "lin")


def test_model_input_and_followup(client, monkeypatch):
    passed = []

    def capture(question, evidence):
        passed.append((question, evidence))
        return "固定响应", "测试", 15

    monkeypatch.setattr(engine, "generate", capture)
    login(client, "lin")
    ask(client, "差旅和高管薪酬")
    assert len(passed) == 1
    assert "12 万元" not in str(passed)
    ask(client, "那审批呢")
    assert "差旅" in passed[-1][0]
    login(client, "zhou")
    assert client.get("/api/history").json() == []


def test_faq_and_revoke(client):
    login(client, "zhou")
    for _ in range(2):
        ask(client, "高管薪酬")
    login(client, "admin")
    event = client.get("/api/stats").json()["faq"][0]["id"]
    assert client.put(f"/api/faq/{event}", json={"answer": "内部答案"}).is_success
    login(client, "lin")
    assert "内部答案" not in ask(client, "高管薪酬")[0]
    login(client, "zhou")
    assert ask(client, "高管薪酬")[0] == "内部答案"
    login(client, "admin")
    unit = next(r for r in client.get("/api/units").json() if r["id"] == 2)
    unit["grants"] = []
    assert client.put("/api/units/2", json=unit).is_success
    login(client, "zhou")
    assert ask(client, "高管薪酬")[1]["mode"] == "权限受限"


def test_import(client):
    login(client, "admin")
    doc = Document()
    doc.add_paragraph("冷轧钢卷退货")
    buf = io.BytesIO()
    doc.save(buf)
    result = client.post(
        "/api/import",
        files=[
            ("files", ("steel.md", "# 第一节\n热卷规格\n\n# 第二节\n尺寸".encode())),
            ("files", ("bad.pdf", b"broken")),
            ("files", ("rules.docx", buf.getvalue())),
            ("files", ("rule.txt", "回收标准".encode())),
        ],
    )
    assert [r["count"] for r in result.json()] == [2, 0, 1, 1]
    unit = client.get("/api/units").json()[0]
    assert ask(client, "回收标准")[1]["mode"] == "权限受限"
    unit.update(grants=["global"])
    assert client.put("/api/units/" + str(unit["id"]), json=unit).is_success
    assert "回收标准" in ask(client, "回收标准")[0]
    client.delete("/api/units/" + str(unit["id"]))
    assert ask(client, "回收标准")[1]["mode"] == "未命中"


def test_stats_and_rewrite(client):
    login(client, "lin")
    text, meta = ask(client, "住宾馆能报多少？")
    assert "300 元" in text and "同义词" in str(meta)
    assert ask(client, "海外仓保险费率")[1]["mode"] == "未命中"
    login(client, "zhou")
    ask(client, "差旅住宿")
    login(client, "admin")
    stats = client.get("/api/stats").json()
    assert (stats["pv"], stats["uv"], len(stats["gaps"])) == (3, 2, 1)


def test_model_adapter_and_fallback(monkeypatch):
    monkeypatch.setenv("KB_CHAT_URL", "https://example.invalid/chat/completions")
    monkeypatch.setenv("KB_MODEL", "fixture")

    def fake(url, **kwargs):
        assert "资料\nonly permitted" in kwargs["json"]["messages"][1]["content"]
        return engine.httpx.Response(
            200,
            request=engine.httpx.Request("POST", url),
            json={
                "choices": [{"message": {"content": "answer"}}],
                "usage": {"total_tokens": 7},
            },
        )

    evidence = [{"body": "only permitted"}]
    monkeypatch.setattr(engine.httpx, "post", fake)
    assert engine.generate("query", evidence) == ("answer", "模型回答", 7)

    def fail(*args, **kwargs):
        raise engine.httpx.ReadTimeout("timeout")

    monkeypatch.setattr(engine.httpx, "post", fail)
    assert engine.generate("query", evidence) == (
        "only permitted",
        "模型不可用 · 原文摘录",
        None,
    )


def test_real_pdf_text():
    from pypdf import PdfWriter
    from pypdf.generic import DictionaryObject, NameObject, DecodedStreamObject

    pdf = PdfWriter()
    page = pdf.add_blank_page(width=200, height=200)
    font = DictionaryObject(
        {
            NameObject("/Type"): NameObject("/Font"),
            NameObject("/Subtype"): NameObject("/Type1"),
            NameObject("/BaseFont"): NameObject("/Helvetica"),
        }
    )
    page[NameObject("/Resources")] = DictionaryObject(
        {NameObject("/Font"): DictionaryObject({NameObject("/F1"): font})}
    )
    stream = DecodedStreamObject()
    stream.set_data(b"BT /F1 12 Tf 20 120 Td (Steel HRB400E) Tj ET")
    page[NameObject("/Contents")] = stream
    buffer = io.BytesIO()
    pdf.write(buffer)
    assert engine.parse("steel.pdf", buffer.getvalue()) == ["Steel HRB400E"]


def test_create_disable_and_clarify(client):
    login(client, "admin")
    assert ask(client, "啥")[1]["mode"] == "待澄清"
    obj = dict(title="质检", section="条款", body="样品封存两周", grants=["global"])
    assert client.put("/api/units/0", json=obj).is_success
    assert "两周" in ask(client, "样品封存")[0]
    uid = client.get("/api/units").json()[0]["id"]
    assert client.put(f"/api/units/{uid}", json={**obj, "active": False}).is_success
    assert ask(client, "样品封存")[1]["mode"] == "未命中"
