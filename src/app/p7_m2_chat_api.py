"""Loopback customer and staff transport for the M2 sandbox."""
import asyncio
from contextlib import asynccontextmanager
from hashlib import sha256
import hmac
from io import BytesIO
import json
from pathlib import Path
import re
import secrets
from typing import Literal

from fastapi import FastAPI, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from PIL import Image
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from src.application.p7_m2_chat import Chat
from src.application.p7_m2_chat_insights import overview, project
from src.application.product_workflow import Conflict

CUSTOMER = "p7_chat_customer"
STAFF = "p7_chat_staff"
MANAGER = "p7_chat_management"
MAX_FILE = 5_000_000
API = "/api/customer"
OPERATION = r"^[a-zA-Z0-9_-]{1,72}$"
CASE_URL = re.compile(r"/cases/([a-zA-Z0-9-]+)(?:/|$)")


class Command(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    operation: str = Field(pattern=OPERATION)
    revision: int = Field(ge=0)
    action: Literal["message", "bind", "edit", "unavailable", "confirm", "human", "withdraw"]
    text: str | None = Field(default=None, min_length=1, max_length=2000)
    object: str | None = Field(default=None, min_length=1, max_length=50)
    goal: Literal["核对换货资格", "核对售后资格", "仅核对库存", "核对退货资格",
                  "核对物流异常", "核查缺件", "核查退款进度", "核查投诉"] | None = None
    size: str = Field(default="", max_length=24)
    condition: str = Field(default="", max_length=480)
    exchange_hold: bool = False

    def payload(self):
        if self.exchange_hold:
            if self.action != "confirm":
                raise ValueError("预留授权只接受当前换货确认。")
            return dict(exchange_hold=True)
        if self.action == "message" and self.text:
            return dict(text=self.text)
        if self.action == "bind" and self.object:
            return dict(object=self.object)
        if self.action == "edit" and self.goal:
            if self.size and not re.fullmatch(r"[A-Za-z0-9 -]{1,24}|[\u3400-\u9fff]{1,12}", self.size):
                raise ValueError("请填写有效的尺码或「同款」。")
            return dict(goal=self.goal, size=self.size, condition=self.condition)
        if self.action in ("unavailable", "confirm", "human", "withdraw"):
            return {}
        raise ValueError("请填写此操作需要的信息。")


class StaffCommand(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    operation: str = Field(pattern=OPERATION)
    revision: int = Field(ge=0)
    action: Literal["take_over", "verify", "save_edit", "approve", "simulate_send", "reserve_exchange"]
    body: str | None = Field(default=None, min_length=1, max_length=4000)
    actor: str = Field(default="本地客服", min_length=1, max_length=60)
    checks: dict[Literal["facts_evidence", "authority_privacy", "all_issues", "safety", "exchange_condition_verified"], bool] | None = None


class Unlock(BaseModel):
    role: Literal["staff", "management"]
    code: str = Field(min_length=8, max_length=120)


def credentials(path):
    try:
        with path.open("x", encoding="utf-8") as file:
            json.dump({role: secrets.token_urlsafe(16) for role in ("staff", "management")}, file, indent=2)
    except FileExistsError:
        pass
    return json.loads(path.read_text(encoding="utf-8"))


def create(legacy, folder, web, orders, *, provider=None, allowed=(), phase="chat_browser", port=8935, chat_cls=Chat):
    folder, web = Path(folder), Path(web)
    folder.mkdir(parents=True, exist_ok=True)
    keys = credentials(folder / "staff-access.json")
    signed = {role: hmac.digest(code.encode(), ("m2-chat:" + role).encode(), "sha256").hex()
              for role, code in keys.items()}
    chat = chat_cls(folder / "chat.sqlite3", legacy.state.store, orders, provider, allowed, phase)
    # Capture the existing callable before adding the chat-only receipt projection.
    original = legacy.state.store.quality_inspector
    if original is not None:
        legacy.state.store.quality_inspector = lambda run, data, reply, accepted: chat.receipt_quality(
            original, run, data, reply, accepted)

    @asynccontextmanager
    async def lifespan(_app):
        await run_in_threadpool(chat.restore)
        yield
        chat.worker.shutdown(wait=True)

    app = FastAPI(title="Relay • Local Customer Service", docs_url=None, redoc_url=None,
                  openapi_url=None, lifespan=lifespan)
    app.state.chat = chat

    def has(request, role):
        name = STAFF if role == "staff" else MANAGER
        return hmac.compare_digest(request.cookies.get(name, ""), signed[role])

    @app.middleware("http")
    async def boundary(request, next_call):
        if request.url.hostname not in ("127.0.0.1", "localhost", "testserver"):
            return JSONResponse(dict(message="本工作台仅限本机。"), status_code=403)
        expected = f"http://{request.url.netloc}"
        origin = request.headers.get("origin")
        fetch_site = request.headers.get("sec-fetch-site")
        if ((origin is not None and origin != expected) or fetch_site == "cross-site" or
                (request.method not in ("GET", "HEAD", "OPTIONS") and not origin)):
            return JSONResponse(dict(message="请求来源无效。"), status_code=403)
        path = request.url.path
        if path.startswith("/api/") and not (path.startswith(API + "/") or path == "/api/chat-access"):
            staff = has(request, "staff")
            manager_read = (request.method in ("GET", "HEAD") and path.startswith("/api/research/")
                            and has(request, "management"))
            if not (staff or manager_read):
                return JSONResponse(dict(message="请进入对应工作台并验证工作台访问码。"), status_code=403)
            case = CASE_URL.search(path)
            if (case and request.method not in ("GET", "HEAD") and not path.startswith("/api/chat-staff/")
                    and await run_in_threadpool(chat.lock_for_case, case.group(1))):
                return JSONResponse(dict(message="请从客服工作台的客户会话入口处理此案件。"), status_code=409)
        response = await next_call(request)
        response.headers["Referrer-Policy"] = "same-origin"
        response.headers["X-Content-Type-Options"] = "nosniff"
        if request.url.path.startswith("/api/"):
            response.headers["Cache-Control"] = "no-store"
        return response

    @app.exception_handler(RequestValidationError)
    async def invalid(_request, _exc):
        return JSONResponse(dict(message="请核对这次提交的信息。"), status_code=422)

    @app.exception_handler(ValueError)
    async def value(_request, exc):
        return JSONResponse(dict(message=str(exc) if len(str(exc)) <= 90 else "请核对输入。"), status_code=422)

    @app.exception_handler(Conflict)
    async def conflict(_request, _exc):
        return JSONResponse(dict(message="当前办理状态已变化，或缺少当前版本的核查和审核。请刷新后核对。"),
                            status_code=409)

    @app.exception_handler(KeyError)
    async def missing(_request, _exc):
        return JSONResponse(dict(message="找不到当前会话或订单。"), status_code=404)

    def owned(request):
        try:
            return chat.session(request.cookies.get(CUSTOMER))
        except KeyError:
            raise HTTPException(status_code=401, detail="会话已结束，请打开新的会话。") from None

    @app.get("/api/chat-access")
    def access(request: Request):
        return {role: has(request, role) for role in keys}

    @app.post("/api/chat-access")
    def unlock(body: Unlock, response: Response):
        if not hmac.compare_digest(body.code.encode(), keys[body.role].encode()):
            raise HTTPException(status_code=403, detail="工作台访问码无效。")
        name = STAFF if body.role == "staff" else MANAGER
        response.set_cookie(name, signed[body.role], httponly=True, samesite="strict")
        return {body.role: True}

    @app.post(API + "/session")
    def start(request: Request, response: Response, new: bool = False):
        if not new and request.cookies.get(CUSTOMER):
            try:
                return chat.snapshot(owned(request))
            except HTTPException:
                pass
        token = chat.new()
        response.set_cookie(CUSTOMER, token, httponly=True, samesite="strict")
        return chat.snapshot(chat.session(token))

    @app.get(API + "/session")
    def snapshot(request: Request):
        return chat.snapshot(owned(request))

    @app.get(API + "/requests/{request_id}")
    def request_progress(request: Request, request_id: str):
        return chat.request_progress(owned(request), request_id)

    @app.post(API + "/operations", status_code=202)
    def customer_command(request: Request, body: Command):
        return chat.command(owned(request), body.operation, body.revision, body.action, body.payload())

    @app.post(API + "/material", status_code=202)
    async def upload(request: Request, operation: str, revision: int):
        if not re.fullmatch(OPERATION, operation) or revision < 0:
            raise ValueError("照片需要绑定当前会话。")
        session = await run_in_threadpool(owned, request)
        media = request.headers.get("content-type")
        data = bytearray()
        async for chunk in request.stream():
            data.extend(chunk)
            if len(data) > MAX_FILE:
                raise ValueError("请选择 5 MB 以内的照片。")
        raw = bytes(data)
        await run_in_threadpool(check_photo, raw, media)
        return await run_in_threadpool(chat.command, session, operation, revision, "upload",
                                      dict(media_type=media, hash=sha256(raw).hexdigest()), raw)

    @app.get(API + "/events")
    async def timeline(request: Request, after: int = 0):
        session = await run_in_threadpool(owned, request)
        try:
            cursor = max(0, int(request.headers.get("last-event-id", str(after))))
        except ValueError:
            cursor = max(0, after)

        async def stream():
            nonlocal cursor
            yield ": connected\n\n"
            idle = 0
            while not await request.is_disconnected():
                rows = await run_in_threadpool(chat.events, session, cursor)
                for row in rows:
                    cursor = row["seq"]
                    yield f"id: {cursor}\ndata: {json.dumps(row, ensure_ascii=False)}\n\n"
                if rows:
                    idle = 0
                else:
                    idle += 1
                    if idle == 40:
                        yield ": keep-alive\n\n"
                        idle = 0
                    await asyncio.sleep(0.15)

        return StreamingResponse(stream(), media_type="text/event-stream",
                                 headers={"X-Accel-Buffering": "no"})

    @app.get("/api/chat-staff/tickets")
    def tickets():
        return dict(tickets=chat.list_tickets())

    @app.get("/api/research/chat-insights")
    def chat_insights():
        result = overview(project(chat), grounded=getattr(chat, "grounded", False))
        if getattr(chat, "complaint_management", False):
            result["complaint_management"] = True
        return result

    @app.get("/api/research/chat-insights/{id}")
    def chat_insight(id: str):
        row = next((row for row in project(chat) if row["id"] == id), None)
        if row is None:
            raise HTTPException(status_code=404, detail="会话记录不存在。")
        return row

    if getattr(chat, "complaint_management", False):
        from src.application.relay_complaint_management import dashboard, project_complaints

        @app.get("/api/research/complaint-intelligence")
        def complaint_intelligence():
            return dashboard(project_complaints(chat), show_coverage=getattr(chat, "build", None) == "relay-stage07a")

        @app.get("/api/research/complaint-intelligence/{id}")
        def complaint_evidence(id: str):
            row = next((item for item in project_complaints(chat) if item["id"] == id), None)
            if row is None:
                raise HTTPException(status_code=404, detail="投诉证据不存在。")
            return row

    @app.get("/api/chat-staff/tickets/{id}")
    def ticket(id: str):
        return chat.staff_detail(id)

    @app.get("/api/chat-staff/tickets/{id}/material")
    def staff_material(id: str):
        raw, media = chat.staff_material(id)
        return Response(content=raw, media_type=media)

    @app.post("/api/chat-staff/tickets/{id}")
    def staff_command(id: str, body: StaffCommand):
        return chat.staff_action(id, body.action, body.revision, body.operation, body.body, body.actor, body.checks)

    def html():
        return FileResponse(web / "relay" / "index.html", headers={"Cache-Control": "no-store"})

    app.add_api_route("/", html, methods=["GET"], include_in_schema=False)
    for page in ("/customer", "/staff", "/management"):
        app.add_api_route(page, html, methods=["GET"], include_in_schema=False)
        app.add_api_route(page + "/", html, methods=["GET"], include_in_schema=False)

    app.mount("/", legacy)
    return app


def check_photo(raw, media):
    expected = {"image/jpeg": "JPEG", "image/png": "PNG"}.get(media)
    if expected is None:
        raise ValueError("仅接收 PNG 或 JPEG 照片。")
    try:
        with Image.open(BytesIO(raw), formats=[expected]) as image:
            if image.width * image.height > 18_000_000:
                raise ValueError("照片尺寸过大。")
            image.verify()
    except (SyntaxError, OSError, Image.DecompressionBombError) as exc:
        raise ValueError("照片文件无法读取。请重新选择。") from exc
