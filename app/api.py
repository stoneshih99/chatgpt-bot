import asyncio
import json
import secrets
import time
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import Field, StrictBool

from . import actions, control, desks, gemini, grok, library, limits, notifications, operations, profiles, tasks, workspace as ws
from .subscription import Blocked, is_gemini


class Controls(ws.Input):
    credits: StrictBool
    purchase: StrictBool


class GeminiControls(ws.Input):
    personal: StrictBool
    credits_off: StrictBool


class Delete(ws.Input):
    confirm: str


class ModelChoice(ws.Input):
    model: str = Field(min_length=1, max_length=160)


class BotModel(ws.Input):
    model: str = Field(max_length=160)


class Turn(ModelChoice):
    turn_id: UUID
    text: str = Field(min_length=1, max_length=12000)
    project: str | None = Field(default=None, max_length=60)


def workspace_routes(path, check, lock, running):
    ws.initialize(path)

    async def csrf(request: Request):
        if request.method == "POST" and not secrets.compare_digest(
                request.headers.get("x-csrf", "").encode(), check.csrf.encode()):
            raise HTTPException(403, "工作階段已更新，請重新整理。")

    router = APIRouter(prefix="/api", dependencies=[Depends(csrf)])

    authorized = check.chatgpt_authorized

    @router.post("/gemini/connect")
    async def connect_gemini(data: GeminiControls):
        control.ensure_open(check)
        if not (data.personal and data.credits_off):
            raise HTTPException(403, "請先確認 Google 個人方案、AI Credits 及自動購買設定。")
        if lock.locked() or running or check.gemini:
            raise HTTPException(409, "請先等候工作結束並中斷既有 Gemini 連接。")
        async with lock:
            try:
                session = await gemini.connect()
            except Blocked as exc:
                raise HTTPException(403, exc.reason) from None
            control.ensure_open(check)
            # Pin the existing default before adding a provider. Never silently
            # move conversations across providers when either session ends.
            with ws.connect(path) as db:
                default = ws.current_model(db, check.catalog() or session.models)
                if default:
                    db.execute("INSERT OR IGNORE INTO model_preference(id,model) VALUES(1,?)", (default,))
            check.gemini = session
            check.gemini_error = ""
        return {"gemini_enabled": True}

    @router.post("/gemini/disconnect")
    async def disconnect_gemini():
        if lock.locked() or running:
            raise HTTPException(409, "請先停止執行中的工作。")
        check.disconnect_gemini()
        return {"gemini_enabled": False}

    @router.get("/bots")
    async def roster():
        with ws.connect(path) as db:
            bots = [dict(b) for b in db.execute("""SELECT id,name,role,group_name,project,pinned,is_primary,status,preferred_model
                       FROM bots ORDER BY is_primary DESC,pinned DESC,rowid""")]
            projects = [r[0] for r in db.execute("""SELECT project FROM bots WHERE project<>''
                        UNION SELECT project FROM shared_memories WHERE project<>'' ORDER BY project""")]
            pending = db.execute("SELECT count(*) FROM tasks WHERE status NOT IN ('completed','cancelled')").fetchone()[0]
            unread = notifications.unread(db)
            scheduled = db.execute("SELECT min(due) FROM routines WHERE enabled=1").fetchone()[0]
            models = check.catalog()
            selected = ws.current_model(db,models)
        return {"stopped": check.stopped, "unread": unread, "next_due": scheduled, "pending_tasks": pending, "bots": bots, "projects": projects, "signed_in": bool(models),
                "enabled": bool(check.catalog(ready=True)), "chatgpt_signed_in": authorized(),
                "chatgpt_enabled": authorized() and check.enabled, "gemini_enabled": bool(check.gemini),
                "gemini_error": check.gemini_error,
                "models": models, "current_model": selected, "status": check.status,
                "account": check.email, "session": bool(check.refresh or check.access),
                "reason": check.detail if check.status.startswith("BLOCKED") else "",
                "running": next(iter(running), None)}

    @router.post("/model")
    async def choose_model(data: ModelChoice):
        models = check.catalog()
        if not models:
            raise HTTPException(403, "請先連接 ChatGPT 或 Gemini，再選擇模型。")
        if data.model not in models:
            raise HTTPException(422, "此模型目前無法使用，請重新選擇。")
        with ws.connect(path) as db:
            db.execute("INSERT OR REPLACE INTO model_preference(id,model) VALUES(1,?)", (data.model,))
        return {"current_model": data.model}

    @router.post("/bots/{bot_id}/model")
    async def choose_bot_model(bot_id: str, data: BotModel):
        models = check.catalog()
        if not models:
            raise HTTPException(403, "請先連接 ChatGPT 或 Gemini，再選擇模型。")
        if data.model and data.model not in models:
            raise HTTPException(422, "此模型目前無法使用，請重新選擇。")
        with ws.connect(path) as db:
            ws.editable(db, bot_id)
            db.execute("UPDATE bots SET preferred_model=? WHERE id=?", (data.model,bot_id))
        return {"preferred_model": data.model}

    @router.post("/enable")
    async def enable(data: Controls):
        control.ensure_open(check)
        if not authorized() or not (data.credits and data.purchase):
            raise HTTPException(403, "尚未確認有效授權及費用設定。")
        check.enabled = True
        return {"enabled": True}

    @router.post("/bots")
    async def create(data: ws.Bot):
        with profiles.edit(path) as db:
            return ws.insert(db, data.model_dump())

    @router.get("/bots/{bot_id}")
    async def detail(bot_id: str):
        with ws.connect(path) as db:
            bot = ws.find(db, bot_id)
            layers = ws.memory_layers(db, bot)
            turns = [dict(t) for t in db.execute(
                "SELECT * FROM turns WHERE bot_id=? ORDER BY rowid", (bot_id,))]
            discussions = [dict(r) for r in db.execute("""SELECT id,name FROM rooms
                WHERE project=? AND json_extract(team,'$.source_bot_id')=? ORDER BY rowid DESC""",
                (bot["project"], bot_id))]
        return {"bot": bot, **layers, "turns": turns, "discussions": discussions}

    @router.post("/bots/{bot_id}")
    async def edit(bot_id: str, patch: ws.Update):
        with profiles.edit(path) as db:
            return ws.update(db, bot_id, patch)

    @router.post("/bots/{bot_id}/copy")
    async def copy(bot_id: str):
        with profiles.edit(path) as db:
            bot = ws.find(db, bot_id)
            base = bot["name"][:68] + " 副本"
            name, number = base, 2
            while db.execute("SELECT 1 FROM bots WHERE name=?", (name,)).fetchone():
                name, number = f"{base} {number}", number + 1
            return ws.insert(db, dict(bot, name=name, project=""))

    @router.post("/bots/{bot_id}/delete")
    async def delete(bot_id: str, data: Delete):
        with profiles.edit(path) as db:
            bot = ws.editable(db, bot_id)
            if bot["status"] != "archived" or bot["name"] != data.confirm or bot["is_primary"]:
                raise HTTPException(409, "只可刪除已封存且名稱核對相符的 Bot。")
            db.execute("DELETE FROM bots WHERE id=?", (bot_id,))
            return {"deleted": bot_id}

    @router.post("/bots/{bot_id}/memories")
    async def add_memory(bot_id: str, data: ws.Memory):
        with profiles.edit(path) as db:
            return ws.save_memory(db, bot_id, data)

    @router.post("/bots/{bot_id}/memories/{mid}")
    async def edit_memory(bot_id: str, mid: str, data: ws.Memory):
        with profiles.edit(path) as db:
            return ws.save_memory(db, bot_id, data, mid)

    @router.post("/bots/{bot_id}/memories/{mid}/delete")
    async def remove_memory(bot_id: str, mid: str, data: ws.MemoryTarget = ws.MemoryTarget()):
        with profiles.edit(path) as db:
            return ws.remove_memory(db, bot_id, data, mid)

    @router.post("/turns/{turn_id}/stop")
    async def stop(turn_id: str):
        if turn_id in running:
            # Let a newly scheduled worker enter its cleanup block before cancellation.
            await asyncio.sleep(0)
            if turn_id in running:
                running[turn_id].cancel()
        return {"stopping": turn_id in running}

    @router.post("/bots/{bot_id}/chat")
    async def chat(bot_id: str, turn: Turn):
        tasks.ensure_available(check, authorized, lock, running, turn.model)
        with ws.connect(path) as db:
            body = ws.prepare_turn(db, bot_id, turn, check.catalog())

        tid = str(turn.turn_id)
        queue = asyncio.Queue()

        async def run():
            pieces, usage, error = [], None, None
            status = "interrupted"
            try:
                async with lock, asyncio.timeout(180):
                    if check.stopped:
                        raise asyncio.CancelledError
                    check.trace = {}
                    rid, = limits.reserve(path, [bot_id])
                    checkpoint = 0
                    async for event in check.stream(body):
                        if "delta" in event:
                            pieces.append(event["delta"])
                            if time.monotonic() >= checkpoint:
                                with ws.connect(path) as db:
                                    db.execute("UPDATE turns SET reply=? WHERE id=? AND status='running'",
                                               ("".join(pieces), tid))
                                checkpoint = time.monotonic()+1
                            queue.put_nowait(event)
                        else:
                            usage = event["tokens"]
                            limits.report(path, rid, usage)
                    if not "".join(pieces).strip():
                        raise Blocked("BLOCKED_ENVIRONMENT", "未收到文字回覆。")
                    status = "completed"
            except asyncio.CancelledError as exc:
                if exc.args == ("shutdown",):
                    status, error = "interrupted", "服務已停止，未自動重送。"
                else:
                    status, error = "cancelled", "已停止接收回覆，未自動重送。"
            except Blocked as exc:
                status, error = exc.status, exc.reason
                if not is_gemini(turn.model) and status in ("BLOCKED_AUTH", "BLOCKED_QUOTA"):
                    check.status, check.detail, check.enabled = status, error, False
            except (httpx.HTTPError, TimeoutError, ValueError, KeyError, AttributeError, TypeError):
                status, error = "BLOCKED_ENVIRONMENT", "回應中斷或格式異常，未自動重送。"
            finally:
                try:
                    ws.finish_turn(path, tid, status, "".join(pieces), usage, check.trace, error)
                finally:
                    running.pop(tid, None)
                    queue.put_nowait({"status": status, "error": error, "tokens": usage})

        async def stream():
            while True:
                item = await queue.get()
                yield json.dumps(item, ensure_ascii=False) + "\n"
                if "status" in item:
                    break

        running[tid] = asyncio.create_task(run())
        return StreamingResponse(stream(), media_type="application/x-ndjson")

    limits.routes(router, path)
    library.routes(router, path)
    profiles.routes(router, path)
    grok.routes(router, path)
    tasks.routes(router, path, check, authorized, lock, running)
    actions.routes(router, path, check, authorized, lock, running)
    tick = operations.routes(router, path, check, authorized, lock, running)
    desks.routes(router, path)
    notifications.routes(router, path)
    control.routes(router, path, check, running, lock)
    return router, tick
