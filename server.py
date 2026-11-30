"""Same-origin Chinese organic chemistry workspace."""

import contextlib
import hashlib
import hmac
import json
import os
import random
import re
import secrets
import sqlite3
import tempfile
import threading
import time
from pathlib import Path
from urllib.parse import quote, urlsplit
from typing import Never

from fastapi import (
    Depends,
    FastAPI,
    File,
    Form,
    HTTPException,
    Query,
    Request,
    Response,
    UploadFile,
)
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field

import billing
import equations
import exercise_figures
import exercise_teaching
import materials
import question_files
import retrieval
import store
import structures
import subquestions
import tutor
import vectors

MIB = 1024 * 1024
MAX_UPLOAD = materials.LIMIT_BYTES
COURSE = "有机化学"
COOKIE = "zhida_session"


def jsonstr(value):
    return json.dumps(value, ensure_ascii=False, separators=(",", ":"))


def fail(status, message) -> Never:
    raise HTTPException(status, message)


def init():
    with store.database() as db:
        store.init(db)
        materials.init(db)
        question_files.init(db)
        vectors.init(db)
        db.commit()
        repair_stored_judgements(db)
        db.commit()
        materials.recover(db)


def index_worker(stop):
    import logging

    while not stop.is_set():
        try:
            with store.database() as db:
                count = vectors.index_pending(db) if vectors.ready() else 0
            stop.wait(0.04 if count else 6)
        except (sqlite3.Error, OSError, RuntimeError, ValueError) as exc:
            logging.getLogger("uvicorn.error").warning(
                "本地索引暂缓，类型 %s", type(exc).__name__
            )
            stop.wait(12)


@contextlib.asynccontextmanager
async def lifespan(app):
    init()
    stop = threading.Event()
    worker = threading.Thread(target=index_worker, args=(stop,), daemon=True)
    worker.start()
    yield
    stop.set()
    worker.join(timeout=5)


app = FastAPI(
    title="知答 RAG · 有机化学",
    lifespan=lifespan,
    docs_url=None,
    redoc_url=None,
    openapi_url=None,
)


@app.exception_handler(ValueError)
async def bad_input(request, exc):
    return JSONResponse({"detail": str(exc)[:300]}, 400)


@app.exception_handler(FileNotFoundError)
async def not_found(request, exc):
    return JSONResponse({"detail": "资料不存在或无权访问"}, 404)


@app.exception_handler(billing.BillingError)
async def model_error(request, exc):
    return JSONResponse({"detail": str(exc)}, 503)


@app.exception_handler(RequestValidationError)
async def schema_error(request, exc):
    return JSONResponse({"detail": "提交的字段、类型或长度不符合要求。"}, 422)


class RequestGuard:
    """Enforce streamed request sizes as well as Content-Length before file parsing."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http":
            return await self.app(scope, receive, send)
        headers = dict(scope["headers"])
        method = scope["method"]
        path = scope["path"]
        if method in ("POST", "PUT", "PATCH", "DELETE"):
            origin = headers.get(b"origin", b"").decode("latin1")
            if (
                origin
                and urlsplit(origin).netloc.lower()
                != headers.get(b"host", b"").decode("latin1").lower()
            ):
                return await JSONResponse({"detail": "请求来源与当前站点不一致"}, 403)(
                    scope, receive, send
                )
            if headers.get(b"sec-fetch-site") == b"cross-site":
                return await JSONResponse({"detail": "请从本站提交"}, 403)(
                    scope, receive, send
                )
            maximum = (
                MAX_UPLOAD + 128 * 1024
                if (path == "/api/docs" or path.endswith("/version"))
                else question_files.MAX_BYTES + 128 * 1024
                if path == "/api/question-attachments"
                else 2 * MIB
            )
            length = headers.get(b"content-length", b"0")
            if not length.isdigit() or int(length) > maximum:
                return await JSONResponse({"detail": "文件或请求过大"}, 413)(
                    scope, receive, send
                )
            # Buffer only on disk for larger bodies; a chunked stream cannot bypass the limit.
            if b"content-length" not in headers:
                with tempfile.SpooledTemporaryFile(max_size=MIB) as tmp:
                    size = 0
                    while True:
                        msg = await receive()
                        if msg["type"] == "http.disconnect":
                            return
                        data = msg.get("body", b"")
                        size += len(data)
                        if size > maximum:
                            return await JSONResponse(
                                {"detail": "文件或请求过大"}, 413
                            )(scope, receive, send)
                        tmp.write(data)
                        if not msg.get("more_body", False):
                            break
                    tmp.seek(0)

                    async def replay():
                        b = tmp.read(64 * 1024)
                        return {
                            "type": "http.request",
                            "body": b,
                            "more_body": tmp.tell() < size,
                        }

                    return await self.app(scope, replay, send)
        return await self.app(scope, receive, send)


app.add_middleware(RequestGuard)


@app.middleware("http")
async def security_headers(request, call_next):
    res = await call_next(request)
    res.headers["X-Content-Type-Options"] = "nosniff"
    res.headers["Referrer-Policy"] = "same-origin"
    res.headers["X-Frame-Options"] = "DENY"
    res.headers["Content-Security-Policy"] = (
        "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; connect-src 'self'; font-src 'self'; frame-ancestors 'none'; object-src 'none'; base-uri 'none'; form-action 'self'"
    )
    if request.url.path.startswith("/api/") or request.url.path in ("/", "/index.html"):
        res.headers["Cache-Control"] = "no-store"
    elif request.url.path.startswith("/assets/") and res.status_code in (200, 304):
        res.headers["Cache-Control"] = "public, max-age=31536000, immutable"
    elif request.url.path.endswith((".js", ".css")):
        res.headers["Cache-Control"] = "no-cache"
    return res


class Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Credentials(Body):
    username: str = Field(min_length=2, max_length=40)
    password: str = Field(min_length=8, max_length=128)


def uid_for(request: Request):
    raw = request.cookies.get(COOKIE, "")
    if len(raw) != 43:
        fail(401, "请先登录学习账户")
    with store.database() as db:
        row = db.execute(
            "SELECT uid FROM sessions WHERE token=? AND expires>?",
            (store.token_digest(raw), time.time()),
        ).fetchone()
    if not row:
        fail(401, "会话已过期，请重新登录")
    return row[0]


User = Depends(uid_for)


def user_view(db, uid):
    row = db.execute("SELECT id,username FROM users WHERE id=?", (uid,)).fetchone()
    return {**dict(row), "course": COURSE}


def session(db, uid, res):
    raw = secrets.token_urlsafe(32)
    age = 14 * 86400
    db.execute("DELETE FROM sessions WHERE expires<=?", (time.time(),))
    db.execute(
        "INSERT INTO sessions VALUES(?,?,?)",
        (store.token_digest(raw), uid, int(time.time()) + age),
    )
    secure = (
        os.getenv("COOKIE_SECURE", "1" if os.getenv("APP_ENV") == "production" else "0")
        == "1"
    )
    res.set_cookie(
        COOKIE, raw, httponly=True, samesite="lax", secure=secure, max_age=age
    )
    return user_view(db, uid)


def limit_auth(request, action):
    addr = request.client.host if request.client else "local"
    bucket = action + hashlib.sha256(addr.encode()).hexdigest()
    now = int(time.time())
    with store.database() as db:
        db.execute("BEGIN IMMEDIATE")
        db.execute("DELETE FROM login_limits WHERE until<?", (now,))
        db.execute(
            """INSERT INTO login_limits VALUES(?,1,?) ON CONFLICT(bucket) DO UPDATE SET count=count+1""",
            (bucket, now + 300),
        )
        count = db.execute(
            "SELECT count FROM login_limits WHERE bucket=?", (bucket,)
        ).fetchone()[0]
    if count > 35:
        fail(429, "尝试次数过多，请在五分钟后重试。")


@app.get("/api/health")
def health():
    with store.database() as db:
        db.execute("SELECT v FROM schema_history").fetchone()
    return {"status": "ok"}


@app.post("/api/register")
def register(payload: Credentials, request: Request, response: Response):
    limit_auth(request, "register")
    name = payload.username.strip()
    if not re.fullmatch(r"[\w.\-]{2,40}", name):
        fail(400, "用户名请用 2 至 40 个汉字、字母、数字、点、横线或下划线。")
    salt, digest = store.salt_and_hash(payload.password)
    with store.database() as db:
        try:
            uid = db.execute(
                "INSERT INTO users(username,salt,password_hash) VALUES(?,?,?)",
                (name, salt, digest),
            ).lastrowid
        except sqlite3.IntegrityError:
            fail(409, "用户名已被使用")
        return session(db, uid, response)


@app.post("/api/login")
def login(payload: Credentials, request: Request, response: Response):
    limit_auth(request, "login")
    with store.database() as db:
        user = db.execute(
            "SELECT * FROM users WHERE username=?", (payload.username.strip(),)
        ).fetchone()
        _, hashed = store.salt_and_hash(
            payload.password, user["salt"] if user else bytes(16)
        )
        if not user or not hmac.compare_digest(hashed, user["password_hash"]):
            fail(401, "用户名或密码错误")
        return session(db, user["id"], response)


@app.post("/api/logout")
def logout(request: Request, response: Response):
    with store.database() as db:
        db.execute(
            "DELETE FROM sessions WHERE token=?",
            (store.token_digest(request.cookies.get(COOKIE, "")),),
        )
    response.delete_cookie(COOKIE)
    return {"ok": True}


@app.get("/api/me")
def me(uid: int = User):
    with store.database() as db:
        return user_view(db, uid)


@app.get("/api/chapters")
def get_chapters(uid: int = User):
    with store.database() as db:
        return retrieval.chapters(db, uid)


class Scope(Body):
    levels: dict[str, str]


@app.put("/api/scope")
def set_scope(body: Scope, uid: int = User):
    with store.database() as db:
        known = {str(c["id"]) for c in materials.list_chapters(db)}
        if set(body.levels) - known or set(body.levels.values()) - set(
            retrieval.LEVELS
        ):
            fail(400, "章节或学习档位无效")
        db.executemany(
            "INSERT OR REPLACE INTO scope VALUES(?,?,?)",
            [(uid, c, w) for c, w in body.levels.items()],
        )
    return {"ok": True}


@app.get("/api/docs")
def list_docs(uid: int = User):
    with store.database() as db:
        return materials.list_docs(db, uid)


def upload_file(uid, f, kind, chaps, docid=None):
    name = Path((f.filename or "").replace("\\", "/")).name.strip()
    suffix = Path(name).suffix.lower()
    if (
        not name
        or len(name) > 180
        or suffix not in (".pdf", ".docx", ".pptx", ".md", ".txt")
    ):
        fail(
            400,
            "支持 PDF、PPTX、DOCX、Markdown 和 TXT；旧版 PPT 请转存为 PPTX 或 PDF。",
        )
    if kind not in ("teacher", "personal"):
        fail(400, "请选择教师资料或个人笔记")
    if (
        not isinstance(chaps, list)
        or len(chaps) > 500
        or any(not isinstance(c, (int, str)) for c in chaps)
    ):
        fail(400, "章节应为有效编号列表")
    with tempfile.NamedTemporaryFile(suffix=suffix, dir=store.data_dir()) as tmp:
        total = 0
        while data := f.file.read(MIB):
            total += len(data)
            if total > MAX_UPLOAD:
                fail(413, "单份资料最大 32 MiB")
            tmp.write(data)
        tmp.flush()
        if not total:
            fail(400, "文件为空")
        with store.database() as db:
            return materials.upload(
                db, uid, Path(tmp.name), name, kind, list(map(str, chaps)), doc_id=docid
            )


@app.post("/api/docs")
def new_doc(
    file: UploadFile = File(...),
    kind: str = Form("personal"),
    chapters: str = Form("[]"),
    uid: int = User,
):
    try:
        ids = json.loads(chapters)
    except ValueError:
        fail(400, "章节格式有误")
    return upload_file(uid, file, kind, ids)


class DocPatch(Body):
    name: str | None = Field(default=None, min_length=1, max_length=180)
    chapters: list[str] | None = None


@app.patch("/api/docs/{docid}")
def patch_doc(docid: int, body: DocPatch, uid: int = User):
    with store.database() as db:
        return materials.update(db, uid, docid, name=body.name, chapters=body.chapters)


@app.post("/api/docs/{docid}/version")
def version(docid: int, file: UploadFile = File(...), uid: int = User):
    with store.database() as db:
        d = next(
            (
                d
                for d in materials.list_docs(db, uid)
                if int(d["id"]) == docid and not d["readonly"]
            ),
            None,
        )
    if not d:
        fail(404, "资料不存在或无权更新")
    return upload_file(uid, file, d["kind"], d["chapters"], docid)


@app.post("/api/docs/{docid}/retry")
def retry(docid: int, uid: int = User):
    with store.database() as db:
        return materials.retry(db, uid, docid)


@app.delete("/api/docs/{docid}")
def remove_doc(docid: int, uid: int = User):
    with store.database() as db:
        materials.delete(db, uid, docid)
    return {"ok": True}


@app.get("/api/docs/{docid}/file")
def download(docid: int, uid: int = User):
    with store.database() as db:
        path, name = materials.file(db, uid, docid)
    return FileResponse(path, filename=name, media_type="application/octet-stream")


def owned(db, table, id, uid):
    row = db.execute(
        f"SELECT * FROM {table} WHERE id=? AND uid=?", (id, uid)
    ).fetchone()
    if not row:
        fail(404, "记录不存在或无权访问")
    return row


def live_evidence(db, uid, evidence):
    for e in evidence:
        current = db.execute(
            """SELECT c.location,c.chapter,c.quality,c.text,d.kind,d.chapters
            FROM m_chunks c JOIN m_docs d ON d.id=c.doc_id AND d.version=c.version
            WHERE (d.owner=? OR d.owner IS NULL) AND d.status<>'deleted' AND c.doc_id=? AND c.version=?
              AND c.id=? AND c.sha256=?""",
            (uid, e["doc_id"], e["version"], e["chunk_id"], e["sha256"]),
        ).fetchone()
        e["available"] = bool(current and e["quote"] in current["text"])
        if e["available"]:
            assigned = (
                [current["chapter"]]
                if current["kind"] == "textbook"
                else json.loads(current["chapters"])
            )
            e["current_chapters"] = assigned
            if current["location"] != e["location"]:
                e["original_location"] = e["location"]
                e["location"] = current["location"]
                e["quality"] = "章节定位已重核。" + (current["quality"] or "")
            if assigned:
                e["chapter_id"] = assigned[0]
    return evidence


def history(db, uid, tid):
    t = owned(db, "threads", tid, uid)
    rows = db.execute(
        "SELECT id,role,text,evidence,status,examples FROM messages WHERE tid=? ORDER BY id",
        (tid,),
    )
    messages = [
        {
            **dict(m),
            "evidence": live_evidence(db, uid, json.loads(m["evidence"])),
            "examples": json.loads(m["examples"]),
            "attachments": question_files.history(db, uid, m["id"])
            if m["role"] == "user"
            else [],
        }
        for m in rows
    ]
    for previous, message in zip(messages, messages[1:]):
        if previous["role"] == "user" and message["role"] == "assistant":
            attachments = previous["attachments"]
            extracted = [file["preview"] for file in attachments]
            if any(file["preview_more"] for file in attachments):
                extracted = [
                    file["extracted"]
                    for file in question_files.get_all(
                        db, uid, [file["id"] for file in attachments]
                    )
                ]
            source = subquestions.prompt_text(previous["text"], extracted)
            message["text"] = subquestions.restore_supplemented_parts(
                source, message["text"]
            )
            message["text"], message["examples"] = tutor.restore_saved_diagrams(
                source, message["text"], message["examples"]
            )
            message["text"], message["examples"] = tutor.restore_flat_solution(
                source, message["text"], message["examples"]
            )
            if message is messages[-1]:
                message["missing_numbers"] = subquestions.omitted(
                    source, message["text"]
                )
    return {**dict(t), "messages": messages}


@app.get("/api/threads")
def threads(uid: int = User):
    with store.database() as db:
        return [
            dict(r)
            for r in db.execute(
                "SELECT id,title,updated_at FROM threads WHERE uid=? ORDER BY updated_at DESC,id DESC",
                (uid,),
            )
        ]


@app.get("/api/threads/{tid}")
def get_thread(tid: int, uid: int = User):
    with store.database() as db:
        return history(db, uid, tid)


@app.get("/api/structure.png")
def show_structure(
    smiles: str = Query(max_length=structures.MAX_SMILES), uid: int = User
):
    png = structures.diagram(smiles)
    if not png:
        fail(422, "无法将该结构绘制为键线图")
    return Response(png, media_type="image/png")


@app.post("/api/question-attachments")
def upload_question_attachment(file: UploadFile = File(...), uid: int = User):
    with store.database() as db:
        return question_files.save(db, uid, file, store.data_dir())


@app.get("/api/question-attachments/{fid}/file")
def download_question_attachment(fid: int, uid: int = User):
    with store.database() as db:
        name, content = question_files.original(db, uid, fid)
    return Response(
        content,
        media_type="application/octet-stream",
        headers={
            "Content-Disposition": "attachment; filename*=UTF-8''"
            + quote(name, safe="")
        },
    )


@app.delete("/api/question-attachments/{fid}")
def remove_question_attachment(fid: int, uid: int = User):
    with store.database() as db:
        db.execute("BEGIN IMMEDIATE")
        question_files.discard(db, uid, fid)
    return {"ok": True}


class Ask(Body):
    question: str = Field(default="", max_length=4000)
    attachment_ids: list[int] = Field(
        default_factory=list, max_length=question_files.MAX_FILES
    )
    thread_id: int | None = None
    mode: str = "ask"
    expand: bool = False


def confirm_evidence(db, uid, ev, expand):
    if not ev:
        return True
    tree = retrieval.chapters(db, uid)
    visible = {
        r["id"]: (r["sha256"], r["version"])
        for r in retrieval.safe_rows(db, uid, tree, expand)
    }
    return all(visible.get(e["chunk_id"]) == (e["sha256"], e["version"]) for e in ev)


@app.post("/api/ask")
def ask(body: Ask, uid: int = User):
    question = body.question.strip()
    if not question and not body.attachment_ids:
        fail(400, "请填写问题或添加题目附件")
    if body.mode not in ("ask", "solve"):
        fail(400, "无法识别请求格式")
    previous = ""
    attachment_ids = list(dict.fromkeys(body.attachment_ids))
    with store.database() as db:
        inputs = question_files.get_all(db, uid, attachment_ids)
        question = question or "请解答附件中的题目。"
        extracted = "\n".join(a["extracted"][:600] for a in inputs)[:1250]
        query = (question + "\n" + extracted).strip()
        tree = retrieval.chapters(db, uid)
        multi_part = bool(subquestions.split(question))
        scope_terms = () if body.expand else tuple(retrieval.excluded_terms(tree))
        if body.thread_id:
            thread = history(db, uid, body.thread_id)
            # Resolve a follow-up only from a previous turn whose evidence is still admissible.
            if thread["messages"] and re.search(
                "它|这个|这些|上述|前面|上面|刚才|进一步|再解释|为什么呢|举例|那",
                question,
            ):
                last = thread["messages"][-1]
                if (
                    len(thread["messages"]) >= 2
                    and last["status"] in ("answered", "partial")
                    and confirm_evidence(db, uid, last["evidence"], body.expand)
                    and (
                        body.expand
                        or not retrieval.excluded_topic(
                            thread["messages"][-2]["text"]
                            + " "
                            + tutor.plain_answer(last["text"]),
                            tree,
                        )
                    )
                ):
                    previous = (
                        thread["messages"][-2]["text"][:180]
                        + "；"
                        + tutor.plain_answer(last["text"])[:300]
                    )
        excluded = retrieval.excluded_topic(query, tree)
        allowed = retrieval.scope_set(tree, body.expand)
        if (excluded or (tree and not allowed)) and not body.expand:
            res = tutor.result(
                "scope",
                f"“{excluded or '全部章节'}”在当前范围中设为不涉及。可以仅为本次提问扩大范围。",
            )
            hits: list[dict] = []
        else:
            rows = retrieval.safe_rows(db, uid, tree, body.expand)
            res = tutor.figure_review(question, rows)
            if (
                res is None
                and not inputs
                and not multi_part
                and not tutor.source_specific(question)
            ):
                res = tutor.alkane_answer(question, rows)
            if (
                res is None
                and not inputs
                and not multi_part
                and not equations.requested(question)
            ):
                res = tutor.functional_group_answer(
                    question, rows, None if tutor.source_specific(question) else allowed
                )
            hits = (
                []
                if res
                else retrieval.rank(
                    db, (query + " " + previous[:150]).strip(), rows, tree
                )
            )
    if res is None:
        res = tutor.answer(
            question,
            hits,
            {c["id"]: c["level"] for c in tree},
            previous,
            inputs,
            scope_terms=scope_terms,
        )
    with store.database() as db:
        db.execute("BEGIN IMMEDIATE")
        latest_tree = [] if body.expand else retrieval.chapters(db, uid)
        scope_changed = scope_terms != tuple(retrieval.excluded_terms(latest_tree))
        lesson_text = (
            res["text"]
            + " "
            + " ".join(
                exercise_teaching.example_text(x["example"])
                for x in res.get("examples", [])
            )
        )
        if not confirm_evidence(db, uid, res["evidence"], body.expand) or (
            scope_changed
            and retrieval.excluded_topic(tutor.plain_answer(lesson_text), latest_tree)
        ):
            res = tutor.result(
                "review", "回答期间资料版本或课程范围发生了变化，请用最新资料重新提问。"
            )
        question_files.get_all(db, uid, attachment_ids)
        tid = (
            body.thread_id
            or db.execute(
                "INSERT INTO threads(uid,title) VALUES(?,?)",
                (
                    uid,
                    (
                        inputs[0]["name"]
                        if not body.question.strip() and inputs
                        else question
                    )[:42],
                ),
            ).lastrowid
        )
        user_message = db.execute(
            "INSERT INTO messages(tid,role,text,evidence,status) VALUES(?,?,?,?,?)",
            (tid, "user", question, "[]", "sent"),
        ).lastrowid
        db.executemany(
            "INSERT INTO question_message_files(message_id,file_id,position) VALUES(?,?,?)",
            [(user_message, fid, i) for i, fid in enumerate(attachment_ids)],
        )
        db.execute(
            "INSERT INTO messages(tid,role,text,evidence,status,examples) VALUES(?,?,?,?,?,?)",
            (
                tid,
                "assistant",
                res["text"],
                jsonstr(res["evidence"]),
                res["status"],
                jsonstr(res.get("examples", [])),
            ),
        )
        db.execute("UPDATE threads SET updated_at=CURRENT_TIMESTAMP WHERE id=?", (tid,))
    return {**res, "thread_id": tid}


def exercise_membership(db, uid, row, tree):
    allowed = retrieval.scope_set(tree)
    ev = live_evidence(db, uid, json.loads(row["payload"])["evidence"])
    ids = set()
    for e in ev:
        ids.update(e.get("current_chapters", [e["chapter_id"]]))
        if e["available"] and not e.get("current_chapters"):
            return None
    if not ids or not ids <= allowed:
        return None
    if any(not retrieval.descendants(tree, chapter) <= allowed for chapter in ids):
        return None
    return ev[0]["chapter_id"]


def repair_stored_judgements(db):
    # Retain the original prompt and any invalid attempt while replacing known, grounded cases.
    db.execute("BEGIN IMMEDIATE")
    rows = db.execute("""
      SELECT * FROM exercises WHERE json_extract(payload,'$.type')='判断题'
      AND instr(payload,'亚甲基卡宾')>0 AND id NOT IN (SELECT exercise_id FROM exercise_revisions)
    """).fetchall()
    for row in rows:
        p = json.loads(row["payload"])
        p["evidence"] = live_evidence(db, row["uid"], p["evidence"])
        repair = exercise_teaching.repair_judgement(p)
        if not repair:
            continue
        db.execute(
            "INSERT INTO exercise_revisions(exercise_id,previous_payload,previous_attempted,previous_response,previous_grade) VALUES(?,?,?,?,?)",
            (
                row["id"],
                row["payload"],
                row["attempted"],
                row["response"],
                row["grade"],
            ),
        )
        replacement = {
            **json.loads(row["payload"]),
            **repair,
            "generation_note": "题干已改为判断句，请重新作答。",
        }
        db.execute(
            "UPDATE exercises SET payload=?, attempted=0, response='', grade='' WHERE id=?",
            (jsonstr(replacement), row["id"]),
        )


def exercise_illustration(db, uid, item):
    stem = "\n".join([item["question"], *item["options"]])
    if exercise_figures.needs_figure(stem):
        for e in live_evidence(db, uid, item["evidence"]):
            if e["available"]:
                doc = materials.docrow(db, uid, e["doc_id"])
                figure = exercise_figures.lookup(
                    stem, doc["sha"], e["page"], e["quote"]
                )
                if figure and (materials.dbpath(db).parent / doc["blob"]).is_file():
                    return figure, e["doc_id"]
    return None


def exercise_view(db, uid, row, chapter=None):
    p = json.loads(row["payload"])
    illustration = exercise_illustration(db, uid, p)
    if illustration:
        figure, _ = illustration
        p["figure"] = {
            "label": f"图 {figure.number}",
            "page": figure.page,
            "url": f"/api/exercises/{row['id']}/figure.png",
        }
    usable = exercise_teaching.judgement_usable(p)
    uncertain = tutor.exercise_needs_review(p)
    if uncertain:
        p["generation_note"] = "原页化学式的字符未能核实，已暂停此题的自动判分。"
        p["answer"] = "请对照所列原页核实下标与化学式。"
        p["steps"] = "先核对原图，再决定选项。"
        p["pitfall"] = "扫描转写可能误读下标或字母。"
        for e in p["evidence"]:
            e["support"] = "定位待核实的原公式"
    if not row["attempted"] or not usable:
        for k in ("answer", "steps", "evidence", "pitfall", "example"):
            p.pop(k, None)
    else:
        p["evidence"] = live_evidence(db, uid, p["evidence"])
        if uncertain:
            p.pop("example", None)
        else:
            if p.get("example"):
                p["example"] = exercise_teaching.example_view(p["example"])
            p.update(exercise_teaching.curated(p))
            p.update(exercise_teaching.ring_expansion(p))
    grade = row["grade"]
    if grade == "需复习":
        grade = "错误"
    if uncertain and row["attempted"]:
        grade = "需核对原页"
    return {
        **p,
        "id": row["id"],
        "chapter_id": chapter
        or exercise_membership(db, uid, row, retrieval.chapters(db, uid))
        or row["chapter_id"],
        "attempted": usable and bool(row["attempted"]),
        "wrong": bool(row["wrong"]),
        "response": row["response"] if usable else "",
        "grade": grade if usable else "",
        "stem_issue": "" if usable else "这道旧题的题干和判断选项不匹配，请重出一题。",
    }


def allowed_exercise(db, uid, eid):
    row = owned(db, "exercises", eid, uid)
    if not exercise_membership(db, uid, row, retrieval.chapters(db, uid)):
        fail(409, "该题的资料归属不在当前范围，请先修改课程设置")
    return row


@app.get("/api/exercises/{eid}/figure.png")
def exercise_image(eid: int, uid: int = User):
    with store.database() as db:
        row = allowed_exercise(db, uid, eid)
        illustration = exercise_illustration(db, uid, json.loads(row["payload"]))
        if not illustration:
            fail(404, "未找到这道题对应的原图")
        figure, doc_id = illustration
        path, _ = materials.file(db, uid, doc_id)
        return Response(exercise_figures.render(path, figure), media_type="image/png")


@app.get("/api/exercises")
def exercises(uid: int = User):
    with store.database() as db:
        tree = retrieval.chapters(db, uid)
        result = []
        for row in db.execute(
            "SELECT * FROM exercises WHERE uid=? ORDER BY id DESC", (uid,)
        ):
            chapter = exercise_membership(db, uid, row, tree)
            if chapter:
                result.append(exercise_view(db, uid, row, chapter))
        return result


class NewExercise(Body):
    chapter_id: str | None = None
    type: str = "选择题"


@app.post("/api/exercises")
def make_exercise(body: NewExercise, uid: int = User):
    if body.type not in ("选择题", "判断题", "概念简答"):
        fail(400, "请选择有效题型")
    with store.database() as db:
        tree = retrieval.chapters(db, uid)
        allowed = retrieval.scope_set(tree)
        if body.chapter_id and body.chapter_id not in allowed:
            fail(400, "该章节不在当前课程范围")
        rows = retrieval.safe_rows(db, uid, tree, chapter=body.chapter_id)
        if not rows:
            fail(400, "当前范围没有可用于练习的材料")
        levels = {c["id"]: c["level"] for c in tree}
        groups: dict[str, list[dict]] = {}
        for r in rows:
            groups.setdefault(str(r["chapter_id"]), []).append(r)
        keys = list(groups)
        selected = random.SystemRandom().choices(
            keys,
            [
                {"重点": 4, "常规": 2, "带过": 0.5}.get(levels.get(k, "常规"), 1)
                for k in keys
            ],
        )[0]
        source = groups[selected]
    item = tutor.generate_exercise(source, selected, body.type, levels)
    with store.database() as db:
        db.execute("BEGIN IMMEDIATE")
        if not confirm_evidence(db, uid, item["evidence"], False):
            fail(409, "资料已更新，请重新出题")
        eid = db.execute(
            "INSERT INTO exercises(uid,payload,chapter_id) VALUES(?,?,?)",
            (uid, jsonstr(item), item["chapter_id"]),
        ).lastrowid
        return exercise_view(db, uid, owned(db, "exercises", eid, uid))


class Attempt(Body):
    response: str = Field(min_length=1, max_length=3000)


@app.post("/api/exercises/{eid}/attempt")
def attempt(eid: int, body: Attempt, uid: int = User):
    with store.database() as db:
        row = allowed_exercise(db, uid, eid)
        item = json.loads(row["payload"])
        if not exercise_teaching.judgement_usable(item):
            fail(409, "这道旧题的题干与判断选项不匹配，请重出一题。")
        if item["options"] and body.response not in item["options"]:
            fail(400, "请选择题目列出的选项")
        grade = (
            "自评"
            if not item["options"]
            else ("正确" if body.response == item["answer"] else "错误")
        )
        if tutor.exercise_needs_review(item):
            grade = "需核对原页"
        db.execute(
            "UPDATE exercises SET attempted=1,response=?,grade=?,wrong=? WHERE id=?",
            (body.response, grade, 1 if grade == "错误" else row["wrong"], eid),
        )
        return exercise_view(db, uid, owned(db, "exercises", eid, uid))


@app.post("/api/exercises/{eid}/explain")
def explain_exercise(eid: int, uid: int = User):
    with store.database() as db:
        row = allowed_exercise(db, uid, eid)
        if not row["attempted"]:
            fail(409, "先作答，再查看教学例子。")
        item = exercise_view(db, uid, row)
        if item["stem_issue"]:
            fail(409, item["stem_issue"])
        if item.get("example"):
            return item
        if item["grade"] == "需核对原页" or not all(
            e["available"] for e in item["evidence"]
        ):
            fail(409, "这道题的原文或答案还需要核对，暂无法生成可靠的教学例子。")
    lesson = tutor.explain_exercise(item)
    with store.database() as db:
        db.execute("BEGIN IMMEDIATE")
        current = allowed_exercise(db, uid, eid)
        if not confirm_evidence(db, uid, item["evidence"], False):
            fail(409, "资料或课程范围已更新，请重新打开练习。")
        existing = exercise_view(db, uid, current)
        if existing.get("example"):
            return existing
        db.execute(
            "UPDATE exercises SET payload=json_patch(payload,?) WHERE id=? AND uid=?",
            (jsonstr(lesson), eid, uid),
        )
        return exercise_view(db, uid, owned(db, "exercises", eid, uid))


class Wrong(Body):
    wrong: bool


@app.patch("/api/exercises/{eid}")
def star_exercise(eid: int, body: Wrong, uid: int = User):
    with store.database() as db:
        allowed_exercise(db, uid, eid)
        db.execute("UPDATE exercises SET wrong=? WHERE id=?", (body.wrong, eid))
        return exercise_view(db, uid, owned(db, "exercises", eid, uid))


def valid_chapter(db, chapter):
    if chapter and not any(
        str(c["id"]) == chapter for c in materials.list_chapters(db)
    ):
        fail(400, "章节不存在")


class Note(Body):
    title: str | None = Field(default=None, max_length=160)
    parent_id: int | None = None
    chapter_id: str | None = None
    tags: list[str] | None = None
    favorite: bool | None = None
    blocks: list[dict] | None = None
    source: dict | None = None
    revision: int | None = None


def exercise_review(item):
    return {
        key: item.get(key)
        for key in (
            "question",
            "type",
            "options",
            "answer",
            "response",
            "grade",
            "steps",
            "pitfall",
            "example",
        )
    }


def chat_note_title(source):
    question = source.get("question", "")
    if source.get("question_attachments") and question in (
        "请解答附件中的题目。",
        "请回答附件中的问题。",
    ):
        question = source["question_attachments"][0]["preview"]
    headings = re.findall(
        r"(?m)^\s*(?:题目\s*\d+|第\s*\d+\s*题)\s*[（(]([^\n()（）]{2,28})[）)]",
        question,
    )
    topics = list(dict.fromkeys(title.strip() for title in headings if title.strip()))
    if topics:
        headline = " · ".join(topics[:2])
        return headline if len(headline) <= 32 else topics[0]
    stem = re.split(r"(?mi)^\s*[A-HＡ-Ｈ][.．、:：)）]", question, maxsplit=1)[0]
    topic = re.search(
        r"(?:下列|以下)(?:关于|有关)(.{2,28}?)(?:的(?:说法|描述|叙述|判断|选项))",
        stem,
    )
    if topic and (label := topic[1].strip()):
        return label
    labels = list(
        dict.fromkeys(
            re.findall(
                r"官能团异构|同分异构体?|顺反异构|同系物|立体异构|亲核取代|自由基取代|"
                r"反应类型|官能团|系统命名|结构简式|皂化反应|酯化反应|加成反应|消去反应|"
                r"氧化反应|芳香性|共振|杂化|氢键|核磁共振|酸性|沸点",
                stem,
            )
        )
    )
    if labels:
        return "与".join(labels[:2])
    stem = " ".join(stem.split()).strip("。！？?：:")
    if 2 <= len(stem) <= 28 and not stem.startswith(
        ("题目", "请解答", "请回答", "下列", "以下")
    ):
        return stem
    return "有机化学问答"


def chat_note_question(db, uid, source):
    index = source.get("message_index")
    if type(index) is not int or index < 1:
        return
    turn = db.execute(
        """
        SELECT m.id,m.role,m.text FROM messages m
        JOIN threads t ON t.id=m.tid
        WHERE t.id=? AND t.uid=? ORDER BY m.id LIMIT 2 OFFSET ?
        """,
        (source["thread_id"], uid, index - 1),
    ).fetchall()
    if len(turn) == 2 and [m["role"] for m in turn] == ["user", "assistant"]:
        source["question"] = turn[0]["text"]
        source["question_attachments"] = question_files.history(db, uid, turn[0]["id"])


def default_chat_note_title(source, title):
    # Older clients used JS slice(0, 100) on the prompt to build a default title.
    question = source.get("question", "")
    old_title = (
        question.encode("utf-16-le")[:200].decode("utf-16-le", errors="ignore").strip()
    )
    return (
        chat_note_title(source)
        if not title or (old_title and title == old_title)
        else title
    )


def note_view(db, uid, row):
    n = dict(row)
    del n["uid"]
    for k in ("tags", "blocks", "source"):
        n[k] = json.loads(n[k]) if n[k] else ([] if k != "source" else None)
    n["favorite"] = bool(n["favorite"])
    src = n["source"]
    if src:
        live_evidence(db, uid, src.get("evidence", []))
        saved_text = src.get("text", "")
        if src.get("thread_id"):
            if "question" not in src:
                chat_note_question(db, uid, src)
                n["title"] = default_chat_note_title(src, n["title"])
        if src.get("exercise_id") and "review" not in src:
            original = db.execute(
                "SELECT * FROM exercises WHERE id=? AND uid=? AND attempted",
                (src["exercise_id"], uid),
            ).fetchone()
            if original:
                current = exercise_view(db, uid, original)
                if current["attempted"] and saved_text.startswith(
                    current["question"] + "\n" + current["answer"] + "\n"
                ):
                    src["review"] = {
                        **exercise_review(current),
                        "response": "",
                        "grade": "",
                    }
        old_copy = (
            tutor.plain_answer(saved_text) if src.get("thread_id") else saved_text
        )
        blocks = n["blocks"]
        if (
            len(blocks) == 1
            and blocks[0].get("type") == "paragraph"
            and blocks[0].get("text") == old_copy
            and set(blocks[0]) <= {"type", "text", "runs"}
            and blocks[0].get("runs", []) in ([], [{"text": old_copy}])
        ):
            n["blocks"] = []
    return n


def capture(db, uid, s):
    if type(s.get("note_id")) is int:
        snapshot = note_view(db, uid, owned(db, "notes", s["note_id"], uid))["source"]
        if snapshot:
            return snapshot
    if "exercise_id" in s:
        row = allowed_exercise(db, uid, int(s["exercise_id"]))
        if not row["attempted"]:
            fail(400, "请先作答再保存解析")
        p = exercise_view(db, uid, row)
        if p["stem_issue"]:
            fail(409, p["stem_issue"])
        return {
            "exercise_id": row["id"],
            "origin": p["origin"],
            "review": exercise_review(p),
            "text": "\n".join(
                x
                for x in [
                    p["question"],
                    p["answer"],
                    p["steps"],
                    exercise_teaching.example_text(p.get("example")),
                ]
                if x
            ),
            "evidence": p["evidence"],
        }
    if "thread_id" in s and type(s.get("message_index")) is int:
        t = history(db, uid, int(s["thread_id"]))
        idx = s["message_index"]
        if (
            not 0 <= idx < len(t["messages"])
            or t["messages"][idx]["role"] != "assistant"
        ):
            fail(400, "请选择同一对话中的回答")
        m = t["messages"][idx]
        source = {
            "thread_id": t["id"],
            "message_index": idx,
            "origin": "AI 学习回答",
            "text": m["text"],
            "evidence": m["evidence"],
            "examples": m["examples"],
        }
        if idx and t["messages"][idx - 1]["role"] == "user":
            previous = t["messages"][idx - 1]
            source["question"] = previous["text"]
            source["question_attachments"] = previous["attachments"]
        return source
    fail(400, "来源记录无效")


def save_note(db, uid, body, nid=None):
    vals = body.model_dump(exclude_unset=True)
    rev = vals.pop("revision", None)
    db.execute("BEGIN IMMEDIATE")
    if nid:
        old = owned(db, "notes", nid, uid)
        if rev != old["revision"]:
            fail(409, "此页已在另一处更新，请重新打开后再编辑。")
    if "title" in vals:
        vals["title"] = (vals["title"] or "").strip() or "无标题笔记"
    if vals.get("parent_id"):
        parent = vals["parent_id"]
        seen = set()
        while parent:
            if parent == nid or parent in seen:
                fail(400, "不能将页面移入自己的子页面")
            seen.add(parent)
            parent = owned(db, "notes", parent, uid)["parent_id"]
    if "chapter_id" in vals:
        valid_chapter(db, vals["chapter_id"])
    if "tags" in vals:
        if (
            vals["tags"] is None
            or any(len(t) > 50 for t in vals["tags"])
            or len(vals["tags"]) > 30
        ):
            fail(400, "标签过长或数量过多")
        vals["tags"] = jsonstr(vals["tags"])
    if "blocks" in vals:
        if (
            vals["blocks"] is None
            or len(vals["blocks"]) > 1500
            or len(jsonstr(vals["blocks"])) > 750000
        ):
            fail(400, "页面内容超过限制，请拆分为子页")
        vals["blocks"] = jsonstr(vals["blocks"])
    if "source" in vals:
        if nid:
            fail(400, "已保存的出处快照不可替换")
        if vals["source"]:
            snapshot = capture(db, uid, vals["source"])
            if snapshot.get("thread_id"):
                vals["title"] = default_chat_note_title(snapshot, vals.get("title"))
            vals["source"] = jsonstr(snapshot)
        else:
            vals["source"] = None
    if not nid:
        vals.setdefault("title", "无标题笔记")
        vals["uid"] = uid
        nid = db.execute(
            f"INSERT INTO notes({','.join(vals)}) VALUES({','.join('?' for _ in vals)})",
            list(vals.values()),
        ).lastrowid
    elif vals:
        fields = ",".join(f"{k}=?" for k in vals)
        db.execute(
            f"UPDATE notes SET {fields},revision=revision+1,updated_at=CURRENT_TIMESTAMP WHERE id=?",
            [*vals.values(), nid],
        )
    return note_view(db, uid, owned(db, "notes", nid, uid))


@app.get("/api/notes")
def notes(uid: int = User):
    with store.database() as db:
        return [
            note_view(db, uid, r)
            for r in db.execute(
                "SELECT * FROM notes WHERE uid=? ORDER BY updated_at DESC,id DESC",
                (uid,),
            )
        ]


@app.post("/api/notes")
def new_note(body: Note, uid: int = User):
    with store.database() as db:
        return save_note(db, uid, body)


@app.patch("/api/notes/{nid}")
def edit_note(nid: int, body: Note, uid: int = User):
    with store.database() as db:
        return save_note(db, uid, body, nid)


@app.delete("/api/notes/{nid}")
def delete_note(nid: int, uid: int = User):
    with store.database() as db:
        owned(db, "notes", nid, uid)
        db.execute("DELETE FROM notes WHERE id=?", (nid,))
    return {"ok": True}


class Task(Body):
    title: str | None = Field(default=None, min_length=1, max_length=300)
    chapter_id: str | None = None
    done: bool | None = None


def task_record(r):
    return {
        "id": r["id"],
        "title": r["title"],
        "chapter_id": r["chapter_id"],
        "done": bool(r["done"]),
    }


@app.get("/api/tasks")
def tasks(uid: int = User):
    with store.database() as db:
        allowed = retrieval.scope_set(retrieval.chapters(db, uid))
        return [
            task_record(r)
            for r in db.execute(
                "SELECT * FROM tasks WHERE uid=? ORDER BY id DESC", (uid,)
            )
            if not r["chapter_id"] or r["chapter_id"] in allowed
        ]


def write_task(db, uid, body, tid=None):
    vals = body.model_dump(exclude_unset=True)
    if (
        "chapter_id" in vals
        and vals["chapter_id"]
        and vals["chapter_id"] not in retrieval.scope_set(retrieval.chapters(db, uid))
    ):
        fail(400, "该章节不在当前课程范围")
    if "title" in vals:
        vals["title"] = (vals["title"] or "").strip()
        if not vals["title"]:
            fail(400, "请填写任务")
    if tid:
        owned(db, "tasks", tid, uid)
        if vals:
            db.execute(
                "UPDATE tasks SET " + ",".join(f"{k}=?" for k in vals) + " WHERE id=?",
                [*vals.values(), tid],
            )
    else:
        if not vals.get("title"):
            fail(400, "请填写任务")
        tid = db.execute(
            "INSERT INTO tasks(uid,title,chapter_id,done) VALUES(?,?,?,?)",
            (uid, vals["title"], vals.get("chapter_id"), bool(vals.get("done"))),
        ).lastrowid
    return task_record(owned(db, "tasks", tid, uid))


@app.post("/api/tasks")
def new_task(body: Task, uid: int = User):
    with store.database() as db:
        return write_task(db, uid, body)


@app.patch("/api/tasks/{tid}")
def edit_task(tid: int, body: Task, uid: int = User):
    with store.database() as db:
        return write_task(db, uid, body, tid)


@app.delete("/api/tasks/{tid}")
def delete_task(tid: int, uid: int = User):
    with store.database() as db:
        owned(db, "tasks", tid, uid)
        db.execute("DELETE FROM tasks WHERE id=?", (tid,))
    return {"ok": True}


@app.get("/api/settings")
def settings(uid: int = User):
    with store.database() as db:
        tree = retrieval.chapters(db, uid)
        return {
            "course": COURSE,
            "model": "DeepSeek Flash",
            "scope_count": len(retrieval.scope_set(tree)),
            "docs_count": len(materials.list_docs(db, uid)),
            "retrieval": "本地语义与关键词混合检索"
            if vectors.ready()
            else "仅关键词（本地语义模型未安装）",
            "billing_status": billing.display_status(),
        }


web_root = store.ROOT / (
    "dist/web" if os.getenv("APP_ENV") == "production" else "static"
)
asset_hash = hashlib.sha256()
for asset in sorted(web_root.rglob("*")):
    if asset.is_file():
        asset_hash.update(asset.relative_to(web_root).as_posix().encode())
        asset_hash.update(b"\x00")
        asset_hash.update(hashlib.sha256(asset.read_bytes()).digest())
asset_url = "/assets/" + asset_hash.hexdigest()[:16]


@app.api_route("/", methods=["GET", "HEAD"], include_in_schema=False)
@app.api_route("/index.html", methods=["GET", "HEAD"], include_in_schema=False)
def workspace():
    page = (web_root / "index.html").read_text(encoding="utf-8")
    return HTMLResponse(
        page.replace('href="/style.css"', f'href="{asset_url}/style.css"').replace(
            'src="/app.js"', f'src="{asset_url}/app.js"'
        )
    )


app.mount(asset_url, StaticFiles(directory=web_root), name="frontend-assets")
app.mount("/", StaticFiles(directory=web_root, html=True), name="workspace")
