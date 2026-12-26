import json
import os
import secrets
import sqlite3
import time
from collections import Counter
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import Depends, FastAPI, HTTPException, Request, Response, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

import engine

ROOT = Path(__file__).parent
DB = ROOT / ".local/demo.db"
USERS = {
    "lin": ("林晓", "销售部", "员工"),
    "zhou": ("周宁", "人力部", "员工"),
    "chen": ("陈远", "销售部", "管理层"),
    "admin": ("知识管理员", "数字中心", "管理员"),
}
GRANTS = ["global"] + sorted({"dept:"+d for _, d, _ in USERS.values()}) + \
         sorted({"role:"+r for _, _, r in USERS.values()}) + ["user:"+u for u in USERS]


def connect():
    db = sqlite3.connect(DB, timeout=8, check_same_thread=False)
    db.row_factory = sqlite3.Row
    return db


def init():
    DB.parent.mkdir(exist_ok=True)
    db = connect()
    with db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS units(
          id INTEGER PRIMARY KEY AUTOINCREMENT,title TEXT,section TEXT,body TEXT,grants TEXT,active INTEGER);
        CREATE TABLE IF NOT EXISTS sessions(token TEXT PRIMARY KEY,uid TEXT,expires REAL);
        CREATE TABLE IF NOT EXISTS audit(
          id INTEGER PRIMARY KEY,uid TEXT,thread TEXT,q TEXT,k TEXT,mode TEXT,refs TEXT,
          blocked TEXT,candidates TEXT,ms INTEGER,tokens INTEGER,created TEXT DEFAULT CURRENT_TIMESTAMP);
        CREATE TABLE IF NOT EXISTS faq(k TEXT PRIMARY KEY,answer TEXT,refs TEXT);
        CREATE TABLE IF NOT EXISTS meta(version INTEGER);
        """)
        if not db.execute("SELECT 1 FROM meta").fetchone():
            db.execute("INSERT INTO meta VALUES(1)")
            for title, section, body, grants in engine.SEED:
                insert(db, title, section, body, grants)
    db.close()


def insert(db, title, section, body, grants):
    db.execute("INSERT INTO units(title,section,body,grants,active) VALUES(?,?,?,?,1)",
               (title, section, body, json.dumps(grants)))


def invalidate(db):
    db.execute("DELETE FROM faq")
    db.execute("UPDATE meta SET version=version+1")


@asynccontextmanager
async def lifespan(app):
    init()
    yield


app = FastAPI(title="钢贸知识台", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=ROOT / "static"), name="static")


def database():
    db = connect()
    try:
        yield db
    finally:
        db.close()


def current(request: Request, db=Depends(database)):
    row = db.execute("SELECT uid FROM sessions WHERE token=? AND expires>?",
                     (request.cookies.get("sid"), time.time())).fetchone()
    if not row:
        raise HTTPException(401, "请重新登录")
    uid = row["uid"]
    name, dept, role = USERS[uid]
    return dict(id=uid, name=name, dept=dept, role=role)


def admin(user=Depends(current)):
    if user["role"] != "管理员":
        raise HTTPException(403, "需要管理员权限")
    return user


@app.get("/")
def home():
    return FileResponse(ROOT / "static/index.html")


class Login(BaseModel):
    user: str
    password: str


@app.post("/api/login")
def login(data: Login, request: Request, response: Response, db=Depends(database)):
    if data.user not in USERS or not secrets.compare_digest(
            data.password.encode(), os.getenv("KB_DEMO_PASSWORD", "demo123").encode()):
        raise HTTPException(401, "演示账号或口令错误")
    token = secrets.token_urlsafe(32)
    with db:
        db.execute("DELETE FROM sessions WHERE token=? OR expires<=?",
                   (request.cookies.get("sid"), time.time()))
        db.execute("INSERT INTO sessions VALUES(?,?,?)", (token, data.user, time.time()+28800))
    response.set_cookie("sid", token, httponly=True, samesite="strict", max_age=28800)
    return {"ok": True}


@app.post("/api/logout")
def logout(request: Request, response: Response, db=Depends(database)):
    with db:
        db.execute("DELETE FROM sessions WHERE token=?", (request.cookies.get("sid"),))
    response.delete_cookie("sid")
    return {"ok": True}


@app.get("/api/me")
def me(user=Depends(current)):
    return dict(**user, grants=GRANTS if user["role"] == "管理员" else [],
                model=bool(os.getenv("KB_CHAT_URL") and os.getenv("KB_MODEL")))


def units(db, active=False):
    sql = "SELECT * FROM units" + (" WHERE active=1" if active else "") + " ORDER BY id DESC"
    return [{**dict(r), "grants": json.loads(r["grants"])} for r in db.execute(sql)]


@app.get("/api/units", dependencies=[Depends(admin)])
def inventory(db=Depends(database)):
    return units(db)


class Unit(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    section: str = Field(min_length=1, max_length=120)
    body: str = Field(min_length=1, max_length=5000)
    grants: list[str] = []
    active: bool = True


@app.put("/api/units/{uid}", dependencies=[Depends(admin)])
def save(uid: int, data: Unit, db=Depends(database)):
    if set(data.grants) - set(GRANTS) or not data.body.strip():
        raise HTTPException(422, "请检查正文和授权对象")
    with db:
        args = (data.title, data.section, data.body, json.dumps(data.grants), data.active)
        if uid:
            if not db.execute("UPDATE units SET title=?,section=?,body=?,grants=?,active=? WHERE id=?",
                              (*args, uid)).rowcount:
                raise HTTPException(404, "资料已删除")
        else:
            db.execute("INSERT INTO units(title,section,body,grants,active) VALUES(?,?,?,?,?)", args)
        invalidate(db)
    return {"ok": True}


@app.delete("/api/units/{uid}", dependencies=[Depends(admin)])
def remove(uid: int, db=Depends(database)):
    with db:
        db.execute("DELETE FROM units WHERE id=?", (uid,))
        invalidate(db)
    return {"ok": True}


@app.post("/api/import", dependencies=[Depends(admin)])
def batch(files: list[UploadFile], db=Depends(database)):
    if len(files) > 20:
        raise HTTPException(422, "一次最多 20 份")
    results = []
    for f in files:
        name = Path(f.filename or "无文件名").name
        try:
            data = f.file.read(5_000_001)
            if len(data) > 5_000_000 or len(name) > 160:
                raise ValueError
            parts = engine.parse(name, data)
            if not parts or len(parts) > 500:
                raise ValueError
        except Exception:
            results.append(dict(name=name, count=0, error="请检查格式、大小或文本层"))
            continue
        with db:
            for i, part in enumerate(parts, 1):
                insert(db, name, f"片段 {i}", part, [])
            invalidate(db)
        results.append(dict(name=name, count=len(parts)))
    return results


class Ask(BaseModel):
    question: str = Field(min_length=1, max_length=300)
    thread: str = Field(default="default", max_length=64)


@app.get("/api/history")
def history(user=Depends(current), db=Depends(database)):
    return [dict(r) for r in db.execute(
        "SELECT q,thread FROM audit WHERE uid=? ORDER BY id DESC LIMIT 20", (user["id"],))]


@app.post("/api/chat")
def chat(data: Ask, user=Depends(current), db=Depends(database)):
    start = time.perf_counter()
    question = data.question.strip()
    if not question:
        raise HTTPException(422, "请输入问题")
    version = db.execute("SELECT version FROM meta").fetchone()[0]
    prev = db.execute("SELECT q FROM audit WHERE uid=? AND thread=? ORDER BY id DESC LIMIT 1",
                      (user["id"], data.thread)).fetchone()
    follow = prev and (question.startswith(("那", "还有", "它", "其中")) or question.endswith("呢"))
    query = (prev["q"]+" " if follow else "") + question
    key = engine.normalize(query)
    rows = units(db, True)
    faq = db.execute("SELECT * FROM faq WHERE k=?", (key,)).fetchone()
    visible = {r["id"]: r for r in rows if engine.allowed(r["grants"], user)}
    tokens = None
    if faq and all(i in visible for i in json.loads(faq["refs"])):
        ids = json.loads(faq["refs"])
        refs, blocked, candidates = [visible[i] for i in ids], [], ids
        steps, answer, mode = ["复核来源权限", "命中已审核 FAQ"], faq["answer"], "FAQ"
    else:
        refs, blocked, steps, candidates = engine.retrieve(query, rows, user)
        if refs:
            answer, mode, tokens = engine.generate(query, refs)
        elif blocked:
            answer, mode = "相关资料受限，请联系管理员申请查阅权限。", "权限受限"
        elif len(key) < 3:
            answer, mode = "请补充具体的业务对象或制度名称。", "待澄清"
        else:
            answer, mode = "当前知识库没有足够依据，问题已登记为知识缺口。", "未命中"
    if refs and blocked:
        answer += "\n部分参考资料因权限受限无法展示。"
    ids = [r["id"] for r in refs]
    ms = round((time.perf_counter()-start)*1000)
    with db:
        db.execute("BEGIN IMMEDIATE")
        if db.execute("SELECT version FROM meta").fetchone()[0] != version:
            raise HTTPException(409, "资料或权限已变化，请重新提问")
        db.execute("""INSERT INTO audit(uid,thread,q,k,mode,refs,blocked,candidates,ms,tokens)
                     VALUES(?,?,?,?,?,?,?,?,?,?)""",
                   (user["id"], data.thread, question, key, mode, json.dumps(ids),
                    json.dumps(blocked), json.dumps(candidates), ms, tokens))

    def stream():
        for i in range(0, len(answer), 12):
            yield 'data: '+json.dumps({"text": answer[i:i+12]})+'\n\n'
        sources = [{k: r[k] for k in ("id", "title", "section", "body")} for r in refs]
        yield 'data: '+json.dumps(dict(mode=mode, steps=steps, sources=sources, ms=ms))+'\n\n'
    return StreamingResponse(stream(), media_type="text/event-stream")


@app.get("/api/stats", dependencies=[Depends(admin)])
def stats(db=Depends(database)):
    rows = [dict(r) for r in db.execute("SELECT * FROM audit ORDER BY id DESC")]
    groups, hot, missing = {}, Counter(), Counter()
    for r in rows:
        ids = json.loads(r["refs"])
        hot.update(ids)
        if r["mode"] == "未命中":
            missing[r["q"]] += 1
        if ids and not json.loads(r["blocked"]) and r["k"] == engine.normalize(r["q"]):
            g = groups.setdefault(r["k"], dict(q=r["q"], count=0, id=r["id"]))
            g["count"] += 1
    published = {r["k"]:r["answer"] for r in db.execute("SELECT * FROM faq")}
    return dict(pv=len(rows), uv=len({r["uid"] for r in rows}), units=len(units(db,True)),
                latency=round(sum(r["ms"] for r in rows)/max(1,len(rows))),
                tokens=sum(r["tokens"] or 0 for r in rows) if any(r["tokens"] is not None for r in rows) else None,
                top=Counter(r["q"] for r in rows).most_common(6), hot=hot.most_common(6),
                gaps=missing.most_common(), recent=rows[:15],
                faq=[dict(**g,answer=published.get(k)) for k,g in groups.items() if g["count"]>=2])


class Review(BaseModel):
    answer: str = Field(max_length=2000)


@app.put("/api/faq/{event}", dependencies=[Depends(admin)])
def review(event: int, data: Review, db=Depends(database)):
    with db:
        db.execute("BEGIN IMMEDIATE")
        row = db.execute("SELECT * FROM audit WHERE id=?", (event,)).fetchone()
        if not row or not json.loads(row["refs"]) or json.loads(row["blocked"]):
            raise HTTPException(422, "缺少完整授权来源")
        if data.answer.strip():
            db.execute("INSERT OR REPLACE INTO faq VALUES(?,?,?)",
                       (row["k"], data.answer.strip(), row["refs"]))
        else:
            db.execute("DELETE FROM faq WHERE k=?", (row["k"],))
        db.execute("UPDATE meta SET version=version+1")
    return {"ok": True}
