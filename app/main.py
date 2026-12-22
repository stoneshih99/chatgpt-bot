import asyncio
import secrets
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import uvicorn
from fastapi import FastAPI, HTTPException, Request
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from jinja2 import Environment, FileSystemLoader

from . import limits, snapshots, sync
from .api import workspace_routes
from .control import ensure_open
from .operations import monitor
from .subscription import Blocked, SubscriptionCheck, save_json

PORT = 8751
ORIGIN = f"http://127.0.0.1:{PORT}"
HERE = Path(__file__).resolve().parent


def create_app(root, transport=None):
    snapshots.recover(root)
    http = httpx.AsyncClient(transport=transport, trust_env=False, follow_redirects=False, timeout=30)
    check = SubscriptionCheck(root, http, ORIGIN + "/auth/callback")
    lock = asyncio.Lock()
    running = {}
    center = sync.Center(root,check,running,lock)
    templates = Environment(loader=FileSystemLoader(HERE), autoescape=True)
    template = templates.get_template("index.html")

    @asynccontextmanager
    async def lifespan(app):
        scheduler = asyncio.create_task(monitor(app.state.tick))
        backups = asyncio.create_task(center.monitor())
        try:
            yield
        finally:
            scheduler.cancel()
            backups.cancel()
            await asyncio.gather(scheduler, backups, return_exceptions=True)
            center.github.disconnect()
            center.disconnect()
            jobs = list(running.values())
            for job in jobs:
                job.cancel('shutdown')
            await asyncio.gather(*jobs, return_exceptions=True)
            check.disconnect_gemini()
            await check.sign_out()
            await http.aclose()

    app = FastAPI(lifespan=lifespan, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.check = check
    router, tick = workspace_routes(root / "state.sqlite3", check, lock, running)
    app.state.center = center
    app.state.tick = lambda now: None if center.restoring or center.capturing else tick(now)
    center.routes(router)
    app.include_router(router)
    app.mount("/static", StaticFiles(directory=HERE / "static"), name="static")

    @app.exception_handler(RequestValidationError)
    async def invalid(request, error):
        # Never echo a malformed OAuth credential or backup password.
        if request.url.path.startswith("/api/sync/"):
            return JSONResponse({"detail":"請確認同步設定與必填欄位。"},status_code=422)
        return await request_validation_exception_handler(request,error)

    @app.middleware("http")
    async def local(request: Request, call_next):
        if request.headers.get("host") != ORIGIN.removeprefix("http://"):
            return Response(status_code=403)
        if request.method == "POST" and request.headers.get("origin") != ORIGIN:
            return Response(status_code=403)
        if center.restoring and request.url.path!="/api/sync" and not request.url.path.startswith("/static/"):
            return JSONResponse({"detail":"工作台正在還原，請稍後重新整理。"},status_code=409)
        if (center.capturing and request.method=="POST" and
                request.url.path not in ("/api/sync/pulse","/api/control/stop")):
            return JSONResponse({"detail":"正在建立本機快照，請稍後再試。"},status_code=409)
        track = request.url.path not in ("/api/sync","/api/sync/pulse") and not request.url.path.startswith("/static/")
        center.active += int(track)
        try:
            response = await call_next(request)
        finally:
            center.active -= int(track)
        response.headers.update({
            "Referrer-Policy": "same-origin" if request.url.path in ("/", "/subscription") else "no-referrer", "Cache-Control": "no-store",
            "Content-Security-Policy": "default-src 'none'; style-src 'self' 'unsafe-inline'; script-src 'self'; connect-src 'self'; img-src 'self' data:; frame-ancestors 'none'; base-uri 'none'",
            "X-Content-Type-Options": "nosniff",
        })
        return response

    @app.get("/")
    async def workspace(request: Request):
        if any(k in request.query_params for k in ("code","state","error")):
            return await center.callback(request)
        return HTMLResponse(templates.get_template("workspace.html").render(s=check))

    @app.get("/subscription")
    async def index():
        return HTMLResponse(template.render(s=check))

    async def perform(action):
        try:
            async with asyncio.timeout(75):
                return await action
        except Blocked as exc:
            check.status, check.detail = exc.status, exc.reason
        except (httpx.HTTPError, TimeoutError, KeyError, ValueError, TypeError, AttributeError):
            check.status = "BLOCKED_ENVIRONMENT"
            check.detail = "連線中斷或回應格式不符。沒有自動重試。"
        check.record(event="blocked", **check.trace)
        return True

    @app.get("/auth/callback")
    async def callback(request: Request):
        async with lock:
            query = request.query_params
            if len(query) != len(query.multi_items()) or not await perform(check.authorize(query)):
                raise HTTPException(400, "授權連結無效或已使用，請回到首頁重新開始。")
            return RedirectResponse(check.return_to, 303)

    @app.post("/{action}")
    async def submit(action: str, request: Request):
        form = await request.form()
        if running:
            raise HTTPException(409, "請先停止工作再調整授權。")
        async with lock:
            if not secrets.compare_digest(str(form.get("csrf", "")).encode(), check.csrf.encode()):
                raise HTTPException(403, "請重新整理頁面。")
            if action == "login" and not (check.access or check.refresh):
                check.return_to = "/" if form.get("workspace") else "/subscription"
                return RedirectResponse(check.begin(), 303)
            if action == "logout":
                await check.sign_out()
            elif action == "welcome" and check.welcome:
                check.welcome = False
                check.profile["welcomed"] = True
                save_json(check.registration, check.profile)
            elif action == "probe":
                ensure_open(check)
                model = form.get("model")
                if (check.status != "READY" or model not in check.models
                        or form.get("credits") != "off" or form.get("purchase") != "off"
                        or form.get("step", "1") != str(1 + len(check.results))):
                    raise HTTPException(403, "尚未滿足測試條件，或此步驟已送出。請回到首頁確認。")
                async def probe():
                    if not check.stopped:
                        path = root / "state.sqlite3"
                        try:
                            rid, = limits.reserve(path, [None])
                        except Blocked as exc:
                            raise HTTPException(409, exc.reason) from exc
                        usage = await perform(check.probe(model))
                        limits.report(path, rid, usage)

                job = running["probe"] = asyncio.create_task(probe())
                try:
                    await job
                except asyncio.CancelledError:
                    raise HTTPException(409, "訂閱測試已停止，先前使用量請至官方頁面確認。")
                finally:
                    running.pop("probe", None)
            else:
                raise HTTPException(403, "請回到首頁確認狀態。")
            return RedirectResponse("/" if form.get("workspace") else "/subscription", 303)

    return app


if __name__ == "__main__":
    uvicorn.run(create_app(HERE.parent / "runtime"), host="127.0.0.1", port=PORT,
                access_log=False, proxy_headers=False, log_level="warning")
