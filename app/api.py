import asyncio
import json
import secrets
import time
from uuid import UUID

import httpx
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import StreamingResponse
from pydantic import Field, StrictBool

from . import workspace as ws
from .subscription import Blocked


class Controls(ws.Input):
    credits: StrictBool
    purchase: StrictBool


class Delete(ws.Input):
    confirm: str


class Turn(ws.Input):
    turn_id: UUID
    text: str = Field(min_length=1, max_length=12000)
    model: str = Field(min_length=1, max_length=160)


def workspace_routes(path, check, lock, running):
    ws.initialize(path)

    async def csrf(request: Request):
        if request.method == "POST" and not secrets.compare_digest(
                request.headers.get("x-csrf", "").encode(), check.csrf.encode()):
            raise HTTPException(403, "工作階段已更新，請重新整理。")

    router = APIRouter(prefix="/api", dependencies=[Depends(csrf)])

    def authorized():
        return bool(check.access and time.monotonic() < check.expires
                    and check.status in ("READY", "CHECKED") and check.models)

    @router.get("/bots")
    async def roster():
        with ws.connect(path) as db:
            bots = [dict(b) for b in db.execute("""SELECT id,name,role,group_name,pinned,is_primary,status
                       FROM bots ORDER BY is_primary DESC,pinned DESC,rowid""")]
        return {"bots": bots, "signed_in": authorized(), "enabled": authorized() and check.enabled,
                "models": check.models if authorized() else {}, "status": check.status,
                "account": check.email, "session": bool(check.refresh or check.access),
                "reason": check.detail if check.status.startswith("BLOCKED") else "",
                "running": next(iter(running), None)}

    @router.post("/enable")
    async def enable(data: Controls):
        if not authorized() or not (data.credits and data.purchase):
            raise HTTPException(403, "尚未確認有效授權及費用設定。")
        check.enabled = True
        return {"enabled": True}

    @router.post("/bots")
    async def create(data: ws.Bot):
        with ws.connect(path) as db:
            return ws.insert(db, data.model_dump())

    @router.get("/bots/{bot_id}")
    async def detail(bot_id: str):
        with ws.connect(path) as db:
            bot = ws.find(db, bot_id)
            memories = [dict(m) for m in db.execute(
                "SELECT * FROM memories WHERE bot_id=? ORDER BY rowid DESC", (bot_id,))]
            turns = [dict(t) for t in db.execute(
                "SELECT * FROM turns WHERE bot_id=? ORDER BY rowid", (bot_id,))]
        return {"bot": bot, "memories": memories, "turns": turns}

    @router.post("/bots/{bot_id}")
    async def edit(bot_id: str, patch: ws.Update):
        with ws.connect(path) as db:
            return ws.update(db, bot_id, patch)

    @router.post("/bots/{bot_id}/copy")
    async def copy(bot_id: str):
        with ws.connect(path) as db:
            bot = ws.find(db, bot_id)
            base = bot["name"][:68] + " 副本"
            name, number = base, 2
            while db.execute("SELECT 1 FROM bots WHERE name=?", (name,)).fetchone():
                name, number = f"{base} {number}", number + 1
            return ws.insert(db, dict(bot, name=name))

    @router.post("/bots/{bot_id}/delete")
    async def delete(bot_id: str, data: Delete):
        with ws.connect(path) as db:
            bot = ws.editable(db, bot_id)
            if bot["status"] != "archived" or bot["name"] != data.confirm or bot["is_primary"]:
                raise HTTPException(409, "只可刪除已封存且名稱核對相符的 Bot。")
            db.execute("DELETE FROM bots WHERE id=?", (bot_id,))
            return {"deleted": bot_id}

    @router.post("/bots/{bot_id}/memories")
    async def add_memory(bot_id: str, data: ws.Memory):
        with ws.connect(path) as db:
            return ws.save_memory(db, bot_id, data)

    @router.post("/bots/{bot_id}/memories/{mid}")
    async def edit_memory(bot_id: str, mid: str, data: ws.Memory):
        with ws.connect(path) as db:
            return ws.save_memory(db, bot_id, data, mid)

    @router.post("/bots/{bot_id}/memories/{mid}/delete")
    async def remove_memory(bot_id: str, mid: str):
        with ws.connect(path) as db:
            ws.editable(db, bot_id)
            if not db.execute("DELETE FROM memories WHERE bot_id=? AND id=?", (bot_id, mid)).rowcount:
                raise HTTPException(404, "找不到這則記憶。")
            return {"deleted": mid}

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
        if not authorized() or not check.enabled or turn.model not in check.models:
            raise HTTPException(403, "請先確認登入、可用模型與費用保護。")
        if lock.locked() or running:
            raise HTTPException(409, "已有一項工作執行中，請等候或先停止。")
        with ws.connect(path) as db:
            body = ws.prepare_turn(db, bot_id, turn)

        tid = str(turn.turn_id)
        queue = asyncio.Queue()

        async def run():
            pieces, usage, error = [], None, None
            status = "interrupted"
            try:
                async with lock, asyncio.timeout(180):
                    async for event in check.stream(body):
                        if "delta" in event:
                            pieces.append(event["delta"])
                            queue.put_nowait(event)
                        else:
                            usage = event["tokens"]
                    if not "".join(pieces).strip():
                        raise Blocked("BLOCKED_ENVIRONMENT", "未收到文字回覆。")
                    status = "completed"
            except asyncio.CancelledError:
                status, error = "cancelled", "已停止接收回覆，未自動重送。"
            except Blocked as exc:
                status, error = exc.status, exc.reason
                if status in ("BLOCKED_AUTH", "BLOCKED_QUOTA"):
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

    return router
