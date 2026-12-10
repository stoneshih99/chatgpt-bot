"""Human-approved local tools. Running this file directly serves the bundled stdio MCP tool."""
import asyncio
import hashlib
import json
import os
import sys
import tempfile
import time
from pathlib import Path
from typing import Literal
from uuid import UUID

PROTOCOL = "2025-11-25"
LIMIT = 12000
SERVER = {"name": "doremi-text", "version": "1.0"}
STATS = {"name": "text_stats", "description": "計算文字長度及行數。",
         "inputSchema": {"type": "object", "properties": {"text": {"type": "string", "maxLength": LIMIT}},
                         "required": ["text"], "additionalProperties": False}}


def serve_mcp():
    initialized = ready = False
    for line in sys.stdin.buffer:
        try:
            request = json.loads(line)
        except (ValueError, RecursionError):
            print(json.dumps({"jsonrpc": "2.0", "id": None,
                              "error": {"code": -32700, "message": "Parse error"}}), flush=True)
            continue
        if (not isinstance(request, dict) or request.get("jsonrpc") != "2.0"
                or not isinstance(request.get("params", {}), dict)):
            print(json.dumps({"jsonrpc": "2.0", "id": None,
                              "error": {"code": -32600, "message": "Invalid request"}}), flush=True)
            continue
        method, params = request.get("method"), request.get("params", {})
        if "id" not in request:
            if initialized and method == "notifications/initialized":
                ready = True
            continue
        response = {"jsonrpc": "2.0", "id": request["id"]}
        if method == "initialize" and not initialized:
            initialized = True
            version = "2025-06-18" if params.get("protocolVersion") == "2025-06-18" else PROTOCOL
            response["result"] = {"protocolVersion": version, "capabilities": {"tools": {}}, "serverInfo": SERVER}
        elif method == "ping":
            response["result"] = {}
        elif ready and method == "tools/list":
            response["result"] = {"tools": [STATS]}
        elif ready and method == "tools/call":
            args = params.get("arguments", {})
            value = args.get("text") if isinstance(args, dict) else None
            if (params.get("name") != STATS["name"] or not isinstance(value, str)
                    or set(args) != {"text"} or len(value) > LIMIT):
                response["error"] = {"code": -32602, "message": "Invalid tool or arguments"}
            else:
                stats = f"{len(value)} 字元 · {len(value.splitlines())} 行 · {len(value.encode())} UTF-8 位元組"
                response["result"] = {"content": [{"type": "text", "text": stats}], "isError": False}
        else:
            response["error"] = {"code": -32601, "message": "Method unavailable"}
        print(json.dumps(response), flush=True)


# The isolated child uses only the standard library, without application state or packages.
if __name__ == "__main__":
    serve_mcp()
    sys.exit(0)

from fastapi import HTTPException
from pydantic import ConfigDict, Field, StrictBool

from . import codex_review, control, limits, tasks, workspace as ws
from .subscription import Blocked, step_trace


class Tool(ws.Input):
    bot_id: str = Field(min_length=1, max_length=80)
    tool: Literal["mcp_stats", "json_format", "codex_handoff", "codex_review"]


class Grant(Tool):
    enabled: StrictBool
    project: str = Field(max_length=60)


class Proposal(Tool):
    model_config = ConfigDict(str_strip_whitespace=False)
    id: UUID
    task_id: UUID | None = None
    model: str = Field(default="", max_length=160)
    project: str = Field(max_length=60)
    text: str = Field(min_length=1, max_length=LIMIT, pattern=r"\S")


class Decision(ws.Input):
    digest: str = Field(pattern="^[0-9a-f]{64}$")
    approve: StrictBool
    plan_confirmed: StrictBool = False


class Report(ws.Input):
    text: str = Field(min_length=1, max_length=LIMIT)


def now():
    return int(time.time())


def initialize(path):
    with ws.connect(path) as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS tool_grants (
                bot_id TEXT REFERENCES bots ON DELETE CASCADE, tool TEXT NOT NULL,
                PRIMARY KEY(bot_id,tool)
            );
            CREATE TABLE IF NOT EXISTS tool_requests (
                id TEXT PRIMARY KEY, bot_id TEXT NOT NULL REFERENCES bots ON DELETE CASCADE,
                name TEXT NOT NULL, project TEXT NOT NULL, tool TEXT NOT NULL, text TEXT NOT NULL,
                task_id TEXT, created_at INTEGER NOT NULL, expires_at INTEGER NOT NULL,
                digest TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
                result TEXT NOT NULL DEFAULT '', error TEXT NOT NULL DEFAULT '', finished_at INTEGER
            );
            CREATE INDEX IF NOT EXISTS tool_queue ON tool_requests(status,expires_at);
            CREATE TABLE IF NOT EXISTS tool_reports (
                request_id TEXT PRIMARY KEY REFERENCES tool_requests ON DELETE CASCADE,
                report TEXT NOT NULL, reported_at INTEGER NOT NULL
            );
            CREATE TRIGGER IF NOT EXISTS tool_grant_removed AFTER DELETE ON tool_grants
            BEGIN
                UPDATE tool_requests SET status='revoked',finished_at=unixepoch()
                WHERE bot_id=OLD.bot_id AND tool=OLD.tool AND status='pending';
            END;
            CREATE TRIGGER IF NOT EXISTS tool_bot_changed AFTER UPDATE OF status,project ON bots
            WHEN NEW.status!='active' OR NEW.project!=OLD.project
            BEGIN
                DELETE FROM tool_grants WHERE bot_id=OLD.id;
            END;
        """)
        if "model" not in {r["name"] for r in db.execute("PRAGMA table_info(tool_requests)")}:
            db.execute("ALTER TABLE tool_requests ADD COLUMN model TEXT NOT NULL DEFAULT ''")
        db.execute("""UPDATE tool_requests SET status='interrupted',error='服務中斷，未自動重送。',
                      finished_at=? WHERE status='running'""", (now(),))


def fingerprint(row):
    fields = ("id", "bot_id", "name", "project", "tool", "text", "task_id", "created_at", "expires_at")
    if row["tool"] == "codex_review":
        fields += ("model",)
    return hashlib.sha256(json.dumps([row[k] for k in fields]).encode()).hexdigest()


def allowed(db, bot_id, tool):
    return db.execute("SELECT 1 FROM tool_grants WHERE bot_id=? AND tool=?", (bot_id, tool)).fetchone()


def actor(db, data):
    bot = ws.find(db, data.bot_id)
    if bot["project"] != data.project or bot["status"] != "active":
        raise HTTPException(409, "Bot 已停用或專案已變更，請重新整理。")
    return bot


def read(db, rid):
    row = db.execute("SELECT * FROM tool_requests WHERE id=?", (rid,)).fetchone()
    if not row:
        raise HTTPException(404, "找不到這筆工具申請。")
    return dict(row)


def expire(db):
    timestamp = now()
    db.execute("UPDATE tool_requests SET status='expired',finished_at=? WHERE status='pending' AND expires_at<=?",
               (timestamp, timestamp))


async def mcp_call(process, text):
    async def rpc(method, params, number=None):
        request = {"jsonrpc": "2.0", "method": method, "params": params}
        if number is not None:
            request["id"] = number
        process.stdin.write(json.dumps(request).encode() + b"\n")
        await process.stdin.drain()
        if number is None:
            return
        response = json.loads(await process.stdout.readline())
        if response.get("jsonrpc") != "2.0" or response.get("id") != number or "error" in response:
            raise ValueError
        return response["result"]

    hello = await rpc("initialize", {"protocolVersion": PROTOCOL, "capabilities": {},
                                     "clientInfo": {"name": "doremi", "version": "1.0"}}, 1)
    if hello["protocolVersion"] != PROTOCOL or hello["serverInfo"] != SERVER or "tools" not in hello["capabilities"]:
        raise ValueError
    await rpc("notifications/initialized", {})
    if (await rpc("tools/list", {}, 2))["tools"] != [STATS]:
        raise ValueError
    result = await rpc("tools/call", {"name": STATS["name"], "arguments": {"text": text}}, 3)
    item, = result["content"]
    if result.get("isError") or item["type"] != "text" or not isinstance(item["text"], str):
        raise ValueError
    process.stdin.close()
    await process.wait()
    return item["text"]


async def execute(row):
    text, tool = row["text"], row["tool"]
    if tool == "codex_handoff":
        return (f"# Codex 交接單\n\n來源 Bot：{row['name']}\n\n專案：{row['project'] or '未加入專案'}\n\n"
                f"申請編號：{row['id']}\n\nDoremi 僅產生交接單，未執行 Codex。請人工檢查以下內容、工作目錄及費用設定。"
                "\n\n## 待確認內容\n\n" + "\n".join("> " + line for line in text.splitlines()))
    commands = {"mcp_stats": [str(Path(__file__).resolve())],
                "json_format": ["-m", "json.tool", "--no-ensure-ascii", "--compact"]}
    env = {name: os.environ[name] for name in ("SYSTEMROOT", "WINDIR") if name in os.environ}
    with tempfile.TemporaryDirectory() as directory:
        proc = await asyncio.create_subprocess_exec(
            sys.executable, "-I", "-S", "-B", "-X", "utf8", *commands[tool], cwd=directory, env=env,
            stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.DEVNULL)
        try:
            async with asyncio.timeout(5):
                if tool == "mcp_stats":
                    output = await mcp_call(proc, text)
                else:
                    stdout, _ = await proc.communicate(text.encode())
                    output = stdout.decode().strip()
                if proc.returncode or not output or len(output) > 64000:
                    raise ValueError
                return output
        finally:
            if proc.returncode is None:
                proc.kill()
                await proc.wait()


def routes(router, path, check, authorized, lock, running):
    initialize(path)

    @router.get("/actions")
    async def dashboard():
        with ws.connect(path) as db:
            expire(db)
            grants = [dict(r) for r in db.execute("SELECT * FROM tool_grants")]
            requests = [dict(r) for r in db.execute("""SELECT q.*,r.report,r.reported_at FROM tool_requests q
                LEFT JOIN tool_reports r ON r.request_id=q.id
                WHERE status IN ('pending','running') OR q.rowid IN (
                    SELECT rowid FROM tool_requests WHERE status NOT IN ('pending','running')
                    ORDER BY rowid DESC LIMIT 100)
                ORDER BY q.rowid DESC""")]
        return {"grants": grants, "requests": requests, "codex_available": codex_review.available()}

    @router.post("/actions/grant")
    async def grant(data: Grant):
        with ws.connect(path) as db:
            db.execute("BEGIN IMMEDIATE")
            actor(db, data)
            if data.enabled:
                db.execute("INSERT OR IGNORE INTO tool_grants VALUES(?,?)", (data.bot_id, data.tool))
            else:
                db.execute("DELETE FROM tool_grants WHERE bot_id=? AND tool=?", (data.bot_id, data.tool))
        return {"enabled": data.enabled}

    @router.post("/actions")
    async def propose(data: Proposal):
        control.ensure_open(check)
        if data.tool == "codex_review":
            if not codex_review.available():
                raise HTTPException(409, "主機缺少可用的 Codex，請改用手動交接。")
            if not authorized() or not check.enabled or data.model not in check.models:
                raise HTTPException(403, "請先確認 ChatGPT 登入、費用保護及模型。")
        elif data.model:
            raise HTTPException(422, "此工具不使用模型。")
        with ws.connect(path) as db:
            db.execute("BEGIN IMMEDIATE")
            bot = actor(db, data)
            if not allowed(db, data.bot_id, data.tool):
                raise HTTPException(403, "請先為這個 Bot 開啟此工具權限。")
            if data.task_id:
                task = tasks.find(db, str(data.task_id))
                if task["project"] != data.project or not any(b["id"] == data.bot_id for b in task["team"]):
                    raise HTTPException(409, "只可使用原任務中同專案的 Bot。")
            timestamp = now()
            row = dict(data.model_dump(mode="json"), name=bot["name"], created_at=timestamp, expires_at=timestamp+600)
            db.execute("""INSERT INTO tool_requests(id,bot_id,project,name,tool,text,task_id,created_at,expires_at,digest,model)
                          VALUES(:id,:bot_id,:project,:name,:tool,:text,:task_id,:created_at,:expires_at,:digest,:model)""",
                       dict(row, digest=fingerprint(row)))
            return read(db, row["id"])

    @router.post("/actions/{rid}/decision")
    async def decide(rid: str, data: Decision):
        if data.approve:
            control.ensure_open(check)
        # Commit the claim before launching the child. A crash can never replay the request.
        with ws.connect(path) as db:
            db.execute("BEGIN IMMEDIATE")
            expire(db)
            row = read(db, rid)
            bot = ws.find(db, row["bot_id"])
            if row["status"] != "pending" or row["digest"] != data.digest:
                status = "stale"
            elif (fingerprint(row) != row["digest"] or not allowed(db, row["bot_id"], row["tool"])
                  or bot["status"] != "active" or bot["project"] != row["project"] or bot["name"] != row["name"]):
                status = "blocked"
            else:
                if data.approve:
                    if running or lock.locked():
                        raise HTTPException(409, "工作台忙碌，請等目前工作結束再核准。")
                    if row["tool"] == "codex_review":
                        if not data.plan_confirmed:
                            raise HTTPException(403, "請核對送審內容並確認使用 ChatGPT 方案額度。")
                        tasks.ensure_available(check, authorized, lock, running, row["model"])
                status = "running" if data.approve else "rejected"
            if status != "stale":
                db.execute("UPDATE tool_requests SET status=?,finished_at=? WHERE id=?",
                           (status, None if status == "running" else now(), rid))
            if status == "rejected":
                return read(db, rid)
        if status != "running":
            raise HTTPException(409, "申請已處理、過期或內容與授權不符，請重新整理。")
        key = "tool:"+rid
        job = running[key] = asyncio.create_task(run_tool(row, key))
        if row["tool"] == "codex_review":
            # Let the user close the approval dialog and stop a long review.
            await asyncio.sleep(0)
            with ws.connect(path) as db:
                return read(db, rid)
        return await job

    async def run_tool(row, key):
        rid = row["id"]
        review = row["tool"] == "codex_review"
        status, output, error = "failed", "", "工具執行失敗，未自動重試。"
        try:
            async with lock:
                if check.stopped:
                    raise asyncio.CancelledError
                if review:
                    if not authorized() or not check.enabled or row["model"] not in check.models:
                        raise Blocked("BLOCKED_AUTH", "授權已失效，請重新確認用量。")
                    rid_usage, = limits.reserve(path, [row["bot_id"]], row["task_id"])
                    trace = {}
                    step_trace.set(trace)
                    try:
                        async with asyncio.timeout(180):
                            output = await codex_review.review(check, row["model"], row["text"])
                    finally:
                        limits.report(path, rid_usage, trace.get("tokens"))
                else:
                    output = await execute(row)
                status, error = "completed", ""
        except asyncio.CancelledError:
            status, error = "interrupted", "執行中斷，未自動重送。"
        except Blocked as exc:
            status, error = "blocked", exc.reason
            if exc.status in ("BLOCKED_AUTH", "BLOCKED_QUOTA"):
                check.status, check.detail, check.enabled = exc.status, exc.reason, False
        except (OSError, ValueError, TypeError, KeyError, AttributeError, TimeoutError, NotImplementedError):
            error = {"json_format":"無法整理 JSON，請檢查格式。",
                     "codex_review":"Codex 審查無法完成，請確認 CLI、授權和模型，未重試。"}.get(
                         row["tool"], "工具無法使用或回應異常，未重試。")
        finally:
            try:
                with ws.connect(path) as db:
                    db.execute("UPDATE tool_requests SET status=?,result=?,error=?,finished_at=? WHERE id=?",
                               (status, output, error, now(), rid))
                    if review and row["task_id"]:
                        db.execute("""INSERT INTO task_events(task_id,kind,name,status,message,model,attempt)
                            SELECT id,'task',?,?,?,?,attempt FROM tasks WHERE id=?""",
                            (row["name"],status,"Codex 程式審查 · "+(error or "結果已保存於審批中心。"),
                             row["model"],row["task_id"]))
                    result = read(db, rid)
            finally:
                running.pop(key, None)
        return result

    @router.post("/actions/{rid}/report")
    async def report(rid: str, data: Report):
        with ws.connect(path) as db:
            db.execute("BEGIN IMMEDIATE")
            row = read(db, rid)
            bot = ws.find(db, row["bot_id"])
            if (row["tool"] != "codex_handoff" or row["status"] != "completed"
                    or bot["status"] != "active" or bot["project"] != row["project"]
                    or not allowed(db, row["bot_id"], row["tool"])):
                raise HTTPException(409, "請確認交接單已核准，原 Bot、專案及工具權限仍有效。")
            db.execute("INSERT INTO tool_reports VALUES(?,?,?)", (rid, data.text, now()))
            if row["task_id"]:
                db.execute("""INSERT INTO task_events(task_id,kind,name,status,message,attempt)
                              SELECT id,'task',?,'completed',?,attempt FROM tasks WHERE id=?""",
                           (row["name"], "Codex 手動回報（未經工作台驗證）\n" + data.text, row["task_id"]))
        return {"id": rid}
