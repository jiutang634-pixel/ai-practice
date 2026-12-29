import hashlib
import json
import os
import secrets
import sqlite3
import httpx
import time
from contextlib import asynccontextmanager
from datetime import date, timedelta
from decimal import Decimal
from io import BytesIO
from pathlib import Path
from uuid import uuid4

from fastapi import Depends, FastAPI, HTTPException, Request, Response, UploadFile
from fastapi.staticfiles import StaticFiles
from fastapi.responses import FileResponse
from openpyxl import Workbook

from trade import extract, preview, excel, recognize, FIELDS, amount

ROOT = Path(__file__).parent
DB = ROOT / ".local/orders.db"
USERS = {
    "lin": ("林晓", "华东", "经办"),
    "zhou": ("周宁", "华南", "经办"),
    "audit": ("陈远", "华东", "审批"),
    "admin": ("系统管理员", "总部", "管理"),
}
MATERIALS = {
    "STL-RB-400E-20": dict(
        name="HRB400E 螺纹钢", aliases="螺纹钢,螺纹刚,罗纹钢,HRB400E,钢筋,HRB4OOE"
    ),
    "CEM-425": dict(name="42.5 水泥", aliases="水泥,水尼,42.5水泥,P.O42.5"),
}


def dump(x):
    return json.dumps(x, ensure_ascii=False, sort_keys=True)


def init():
    DB.parent.mkdir(exist_ok=True)
    db = sqlite3.connect(DB)
    with db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS master(kind TEXT,k TEXT,data TEXT,PRIMARY KEY(kind,k));
        CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY,uid TEXT,expiry REAL);
        CREATE TABLE IF NOT EXISTS drafts(id TEXT PRIMARY KEY,uid TEXT,v INTEGER,data TEXT,submitted TEXT);
        CREATE TABLE IF NOT EXISTS orders(no TEXT PRIMARY KEY,dept TEXT,uid TEXT,ref TEXT,doc TEXT,status TEXT,UNIQUE(dept,ref));
        CREATE TABLE IF NOT EXISTS logs(id INTEGER PRIMARY KEY,uid TEXT,event TEXT,object TEXT,note TEXT,ts TEXT DEFAULT CURRENT_TIMESTAMP);
        """)
        for k, v in MATERIALS.items():
            db.execute(
                "INSERT OR IGNORE INTO master VALUES('material',?,?)", (k, dump(v))
            )
        for k, dept, kind, name, project, addr, sku, cap, used in [
            (
                "2026-WZ-089",
                "华东",
                "销售",
                "中建八局",
                "科技城项目",
                "一号工地",
                "STL-RB-400E-20",
                1000000,
                250000,
            ),
            (
                "2026-CG-012",
                "华东",
                "采购",
                "北辰水泥厂",
                "新港项目",
                "二号仓",
                "CEM-425",
                300000,
                150000,
            ),
            (
                "2026-HN-001",
                "华南",
                "销售",
                "华南建工",
                "南湾项目",
                "南湾工地",
                "STL-RB-400E-20",
                500000,
                0,
            ),
        ]:
            c = dict(
                dept=dept,
                kind=kind,
                name=name,
                project=project,
                address=addr,
                sku=sku,
                limit=str(cap),
                used=str(used),
                count=3 if used else 0,
                max_count=10,
                expiry=(date.today() + timedelta(days=365)).isoformat(),
                contact="王经理",
            )
            db.execute(
                "INSERT OR IGNORE INTO master VALUES('contract',?,?)", (k, dump(c))
            )
    db.close()


@asynccontextmanager
async def lifespan(app):
    init()
    yield


app = FastAPI(title="北辰商贸 · 订单中心", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")


@app.get("/")
def home():
    return FileResponse(ROOT / "static/index.html")


def connection():
    db = sqlite3.connect(DB, timeout=12, check_same_thread=False)
    db.row_factory = sqlite3.Row
    try:
        yield db
    finally:
        db.close()


def require(cond, message="无操作权限", code=403):
    if not cond:
        raise HTTPException(code, message)


def log(db, u, event, obj, note=""):
    db.execute(
        "INSERT INTO logs(uid,event,object,note) VALUES(?,?,?,?)",
        (u["uid"], event, obj, note),
    )


@app.post("/api/login")
def login(data: dict, res: Response, req: Request, db=Depends(connection)):
    uid = data.get("uid")
    require(
        uid in USERS and data.get("password") == os.getenv("ORDER_PASSWORD", "demo123"),
        "登录失败",
        401,
    )
    token = secrets.token_urlsafe(32)
    with db:
        db.execute(
            "DELETE FROM sessions WHERE token=? OR expiry<?",
            (req.cookies.get("order_sid"), time.time()),
        )
        db.execute(
            "INSERT INTO sessions VALUES(?,?,?)", (token, uid, time.time() + 28800)
        )
    res.set_cookie("order_sid", token, httponly=True, samesite="strict")
    return True


def current(req: Request, db=Depends(connection)):
    row = db.execute(
        "SELECT uid FROM sessions WHERE token=? AND expiry>?",
        (req.cookies.get("order_sid"), time.time()),
    ).fetchone()
    require(row, "需要登录", 401)
    uid = row[0]
    name, dept, role = USERS[uid]
    return dict(uid=uid, name=name, dept=dept, role=role)


@app.post("/api/logout")
def logout(req: Request, res: Response, db=Depends(connection)):
    with db:
        db.execute(
            "DELETE FROM sessions WHERE token=?", (req.cookies.get("order_sid"),)
        )
    res.delete_cookie("order_sid")
    return True


def catalog(db, u):
    cs, ms = {}, {}
    for kind, k, s in db.execute("SELECT * FROM master"):
        obj = json.loads(s)
        if kind == "material":
            ms[k] = obj
        elif u["role"] == "管理" or u["dept"] == obj["dept"]:
            cs[k] = obj
    return cs, ms


@app.get("/api/state")
def state(u=Depends(current), db=Depends(connection)):
    cs, ms = catalog(db, u)
    orders = [
        dict(r)
        for r in db.execute(
            "SELECT * FROM orders WHERE dept=? OR ? ORDER BY rowid DESC",
            (u["dept"], u["role"] == "管理"),
        )
    ]
    for r in orders:
        r["doc"] = json.loads(r["doc"])
    drafts = [
        dict(id=k, v=v, fields=json.loads(d))
        for k, v, d in db.execute(
            "SELECT id,v,data FROM drafts WHERE uid=? AND submitted IS NULL ORDER BY rowid DESC",
            (u["uid"],),
        )
    ]
    logs = (
        [dict(r) for r in db.execute("SELECT * FROM logs ORDER BY id DESC LIMIT 100")]
        if u["role"] == "管理"
        else []
    )
    return dict(
        user=u, contracts=cs, materials=ms, orders=orders, drafts=drafts, logs=logs
    )


@app.put("/api/master")
def edit(data: dict, u=Depends(current), db=Depends(connection)):
    require(u["role"] == "管理")
    with db:
        db.execute("BEGIN IMMEDIATE")
        kind, key = data["kind"], data["key"]
        cs, ms = catalog(db, u)
        require(
            kind in ("contract", "material")
            and key in (cs if kind == "contract" else ms),
            "主数据不存在",
            404,
        )
        obj = (cs if kind == "contract" else ms)[key]
        if kind == "contract":
            try:
                limit = amount(data["limit"])
                count = int(data["max_count"])
                valid = limit >= amount(obj["used"]) and count >= obj["count"]
            except Exception:
                valid = False
            require(valid, "额度不得低于已用量", 422)
            obj.update(limit=str(limit), max_count=count)
        else:
            obj.update(aliases=str(data["aliases"]))
        db.execute(
            "UPDATE master SET data=? WHERE kind=? AND k=?", (dump(obj), kind, key)
        )
        log(db, u, "维护主数据", key, dump(obj))
    return True


def analyze(text, fields, cs, ms):
    changes = extract(text, cs, ms)
    if changes.get("contract") and changes["contract"] != fields.get("contract"):
        fields.pop("address", None)
    fields.update(changes)
    if "total" in fields and fields.get("qty"):
        try:
            fields["price"] = str(
                amount(Decimal(fields.pop("total")) / Decimal(fields["qty"]))
            )
        except Exception:
            fields["price"] = ""
    return preview(fields, cs, ms)


@app.post("/api/preview")
def show(data: dict, u=Depends(current), db=Depends(connection)):
    require(u["role"] == "经办")
    text = data.get("text", "")
    require(isinstance(text, str) and len(text) <= 1000, "描述限 1000 字", 422)
    result = analyze(text, data.get("fields", {}), *catalog(db, u))
    if text and data.get("ai"):
        try:
            resp = httpx.post(
                "http://127.0.0.1:8733/trade", json={"text": text}, timeout=120
            )
            resp.raise_for_status()
            result["suggestion"] = resp.json()["text"]
            result["steps"].insert(0, "Qwen 提取建议（请人工核对）")
        except httpx.HTTPError:
            result["steps"].insert(0, "本地模型不可用，使用业务规则")
    return result


@app.post("/api/draft")
def save(data: dict, u=Depends(current), db=Depends(connection)):
    require(u["role"] == "经办")
    with db:
        db.execute("BEGIN IMMEDIATE")
        doc = preview(data["fields"], *catalog(db, u))
        uid = data.get("id") or uuid4().hex
        if data.get("id"):
            ok = db.execute(
                "UPDATE drafts SET data=?,v=v+1 WHERE id=? AND uid=? AND v=? AND submitted IS NULL",
                (dump(doc["fields"]), uid, u["uid"], data.get("v")),
            ).rowcount
            require(ok, "草稿已变化，请重新载入", 409)
        else:
            db.execute(
                "INSERT INTO drafts VALUES(?,?,1,?,NULL)",
                (uid, u["uid"], dump(doc["fields"])),
            )
        v = db.execute("SELECT v FROM drafts WHERE id=?", (uid,)).fetchone()[0]
        log(db, u, "保存草稿", uid, str(data.get("text", ""))[:500])
    return dict(id=uid, v=v, **doc)


def occupy(db, key, c, money, delta=1):
    c["used"] = str(amount(c["used"]) + amount(money))
    c["count"] += delta
    db.execute("UPDATE master SET data=? WHERE kind='contract' AND k=?", (dump(c), key))


@app.post("/api/submit")
def submit(data: dict, u=Depends(current), db=Depends(connection)):
    require(u["role"] == "经办" and data.get("confirm") is True)
    with db:
        db.execute("BEGIN IMMEDIATE")
        draft = db.execute(
            "SELECT * FROM drafts WHERE id=? AND uid=?", (data["id"], u["uid"])
        ).fetchone()
        require(draft)
        require(data.get("v") == draft["v"], "草稿版本不符", 409)
        if draft["submitted"]:
            return {"no": draft["submitted"], "duplicate": True}
        fields = json.loads(draft["data"])
        doc = preview(fields, *catalog(db, u))
        require(not doc["errors"], doc["message"], 422)
        ref = fields["ref"] or draft["id"]
        old = db.execute(
            "SELECT * FROM orders WHERE dept=? AND ref=?", (u["dept"], ref)
        ).fetchone()
        if old:
            require(
                json.loads(old["doc"])["fields"] == fields,
                "同一外部单号对应不同内容",
                409,
            )
            db.execute(
                "UPDATE drafts SET submitted=? WHERE id=?", (old["no"], draft["id"])
            )
            return {"no": old["no"], "duplicate": True}
        reason = str(data.get("reason", "")).strip()
        require(
            not doc["over"] or reason, "额度变化或不足，请重新核对并提供复核说明", 409
        )
        c = doc["master"]
        if not doc["over"]:
            occupy(db, fields["contract"], c.copy(), doc["amount"])
        status = "待特批" if doc["over"] else "已提交"
        no = (
            ("XSDD" if c["kind"] == "销售" else "CGDD")
            + date.today().strftime("-%Y%m%d-")
            + uuid4().hex[:10].upper()
        )
        doc.update(
            reason=reason,
            operator=u["name"],
            department=u["dept"],
            business="国内传统贸易 · 直发 · 传统贸易",
            created=time.strftime("%Y-%m-%d %H:%M:%S"),
            draft=draft["id"],
        )
        db.execute(
            "INSERT INTO orders VALUES(?,?,?,?,?,?)",
            (no, u["dept"], u["uid"], ref, dump(doc), status),
        )
        db.execute("UPDATE drafts SET submitted=? WHERE id=?", (no, draft["id"]))
        log(db, u, status, no, draft["id"])
        return dict(no=no, status=status, duplicate=False)


@app.post("/api/review")
def review(data: dict, u=Depends(current), db=Depends(connection)):
    require(u["role"] == "审批")
    action = data["action"]
    require(action in ("通过", "退回", "驳回"))
    with db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute(
            "SELECT * FROM orders WHERE no=? AND dept=?", (data["no"], u["dept"])
        ).fetchone()
        require(row)
        require(row["status"] in ("已提交", "待特批"), "已处理", 409)
        doc = json.loads(row["doc"])
        key = doc["fields"]["contract"]
        c = catalog(db, u)[0][key]
        if row["status"] == "待特批" and action == "通过":
            require(
                amount(c["used"]) + amount(doc["amount"]) <= amount(c["limit"])
                and c["count"] < c["max_count"],
                "请先由管理员追加额度",
                409,
            )
            occupy(db, key, c, doc["amount"])
        if row["status"] == "已提交" and action != "通过":
            occupy(db, key, c, -amount(doc["amount"]), -1)
        if action == "退回":
            corrected = {**doc["fields"], "ref": row["no"] + "-修订"}
            db.execute(
                "INSERT INTO drafts VALUES(?,?,1,?,NULL)",
                (uuid4().hex, row["uid"], dump(corrected)),
            )
        db.execute("UPDATE orders SET status=? WHERE no=?", (action, row["no"]))
        log(db, u, action, row["no"], str(data.get("reason", "")))
    return True


@app.get("/api/template")
def template(u=Depends(current)):
    w = Workbook()
    w.active.append(FIELDS)
    for i in range(2):
        w.active.append(
            [
                "2026-WZ-089",
                "钢筋",
                i + 2,
                3500,
                (date.today() + timedelta(days=2)).isoformat(),
                "一号工地",
                f"BATCH-{i}",
            ]
        )
    stream = BytesIO()
    w.save(stream)
    return Response(
        stream.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": "attachment; filename=orders.xlsx"},
    )


@app.post("/api/import")
def read(file: UploadFile, u=Depends(current), db=Depends(connection)):
    require(u["role"] == "经办")
    data = file.file.read(6_000_001)
    require(len(data) <= 6_000_000, "文件过大", 413)
    cs, ms = catalog(db, u)
    try:
        if file.filename.lower().endswith(".xlsx"):
            docs = []
            for i, f in enumerate(excel(data)):
                if not f["ref"]:
                    f["ref"] = hashlib.sha256(data).hexdigest() + f"-{i}"
                docs.append(preview(f, cs, ms))
            return {"rows": docs}
        text, confidence = recognize(data)
    except Exception as exc:
        raise HTTPException(422, "读取失败，请检查图片清晰度或 Excel 模板") from exc
    with db:
        log(db, u, "图片识别", hashlib.sha256(data).hexdigest())
    return dict(text=text, confidence=confidence, doc=analyze(text, {}, cs, ms))
