"""Preview and import user-provided Grok summaries. No provider or account access."""
import hashlib
import json
import re
from typing import Literal

from fastapi import HTTPException
from pydantic import Field, StrictBool, StrictInt, ValidationError

from . import library, workspace as ws


class Note(ws.Input):
    text: str = Field(min_length=1, max_length=1000, pattern=r"^[^\x00]+$")
    category: Literal["偏好", "事實", "規則", "備註"] = "備註"


class Agent(library.Profile):
    # null means inaccessible, [] means the source reported no memories.
    memories: list[Note] | None


class Transfer(ws.Input):
    format: Literal["doremi.grok.v1"]
    coverage: Literal["complete", "partial", "single"]
    agent_count: StrictInt = Field(ge=0, le=100)
    agents: list[Agent] = Field(max_length=100)


class Preview(ws.Input):
    text: str


class Import(Preview):
    digest: str = Field(pattern=r"^[0-9a-f]{64}$")
    confirmed: StrictBool


def unique_fields(pairs):
    parsed = dict(pairs)
    if len(parsed) != len(pairs):
        raise HTTPException(422, "JSON 欄位重複，請重新匯出。")
    return parsed


def parse(text):
    if len(text.encode("utf-8")) > 1024*1024:
        raise HTTPException(422, "每份上限 1 MiB，請分批匯出。")
    data = text.removeprefix("\ufeff").strip()
    if data.startswith("```") and data.endswith("```"):
        data = re.sub(r"^json", "", data[3:-3], flags=re.I).strip()
    try:
        raw = json.loads(data, object_pairs_hook=unique_fields)
        transfer = Transfer.model_validate(raw)
    except ValidationError as exc:
        loc = exc.errors(include_input=False)[0]["loc"]
        position = f"第 {loc[1]+1} 位 Agent 的" if len(loc)>1 and type(loc[1]) is int else ""
        raise HTTPException(422, position+"欄位或長度不符，請依提示詞格式匯出，每則記憶最多 1,000 字。") from None
    except (ValueError, RecursionError):
        raise HTTPException(422, "請貼上一份完整 JSON，去除前後說明文字。") from None
    if (transfer.agent_count != len(transfer.agents)
            or transfer.coverage == "single" and transfer.agent_count != 1):
        raise HTTPException(422, "agent_count 必須符合名單筆數，單一 Bot 補匯只能含一位。")
    if len({a.name.casefold() for a in transfer.agents}) != transfer.agent_count:
        raise HTTPException(422, "名單有重複的名稱，請先以不同名稱區分各 Bot。")
    return transfer


def initialize(path):
    with ws.connect(path) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS grok_sources (
            source_name TEXT PRIMARY KEY, bot_id TEXT UNIQUE NOT NULL REFERENCES bots ON DELETE CASCADE
        )""")


def plan(db, transfer):
    taken = {r[0].casefold() for r in db.execute("SELECT name FROM bots")}
    rows = []
    for agent in transfer.agents:
        existing = db.execute("""SELECT b.id,b.name,b.role,b.status FROM grok_sources s
            JOIN bots b ON b.id=s.bot_id WHERE s.source_name=?""", (agent.name,)).fetchone()
        target = existing["name"] if existing else agent.name
        if not existing:
            n = 1
            while target.casefold() in taken:
                suffix = " (Grok)" if n == 1 else f" (Grok {n})"
                target = agent.name[:80-len(suffix)]+suffix
                n += 1
            taken.add(target.casefold())
        bid = existing["id"] if existing else None
        prior = [r[0] for r in db.execute("SELECT text FROM memories WHERE bot_id=?", (bid,))]
        seen = set(prior)
        notes = []
        for note in agent.memories or []:
            library.Profile.public_text(note.text)
            if note.text not in seen:
                notes.append(note.model_dump())
                seen.add(note.text)
        if sum(map(len,prior))+sum(len(note["text"]) for note in notes) > 8000:
            raise HTTPException(422, f"第 {len(rows)+1} 位 Bot 的私人記憶將超過 8,000 字，請先整理。")
        rows.append(dict(source=agent.name, target=target, id=bid, notes=notes,
                         role=existing["role"] if existing else agent.role,
                         status=existing["status"] if existing else "active",
                         instructions=None if existing else agent.instructions,
                         missing=agent.memories is None, skipped=len(agent.memories or [])-len(notes)))
    # Bind confirmation to both the supplied document and the resolved recipients.
    payload = json.dumps([transfer.model_dump(),rows],sort_keys=True)
    return dict(coverage=transfer.coverage, agent_count=len(rows), agents=rows,
                created=sum(r["id"] is None for r in rows), added=sum(len(r["notes"]) for r in rows),
                missing=sum(r["missing"] for r in rows), digest=hashlib.sha256(payload.encode()).hexdigest())


def routes(router, path):
    initialize(path)

    @router.get("/library/grok")
    async def inventory():
        with ws.connect(path) as db:
            return [dict(row) for row in db.execute("""
                SELECT b.id,s.source_name AS source,b.name AS target,count(m.id) AS count
                FROM grok_sources s JOIN bots b ON b.id=s.bot_id
                LEFT JOIN memories m ON m.bot_id=b.id GROUP BY b.id ORDER BY s.rowid""")]

    @router.post("/library/grok/preview")
    async def preview(data: Preview):
        transfer = parse(data.text)
        with ws.connect(path) as db:
            db.execute("BEGIN")
            return plan(db,transfer)

    @router.post("/library/grok/import")
    async def apply(data: Import):
        if not data.confirmed:
            raise HTTPException(403, "請先核對預覽與每位 Bot 的記憶。")
        transfer = parse(data.text)
        with ws.connect(path) as db:
            db.execute("BEGIN IMMEDIATE")
            batch = plan(db,transfer)
            if batch["digest"] != data.digest:
                raise HTTPException(409, "內容或目標 Bot 已變更，請重新預覽。")
            ids = []
            for row in batch["agents"]:
                bid = row["id"]
                if not bid:
                    bot = ws.Bot(name=row["target"],role=row["role"],instructions=row["instructions"],
                                 group_name="Grok Bot")
                    bid = ws.insert(db,bot.model_dump())["id"]
                    db.execute("INSERT INTO grok_sources VALUES(?,?)", (row["source"],bid))
                for note in row["notes"]:
                    ws.save_memory(db,bid,ws.Memory(**note))
                ids.append(bid)
            return {"ids":ids, "created":batch["created"], "added":batch["added"]}
