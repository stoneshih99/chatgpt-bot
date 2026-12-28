"""One bounded group discussion or scheduled task uses the normal task runner."""
import asyncio
import json
import logging
import sqlite3
import time
from typing import Literal
from uuid import UUID, uuid4

from fastapi import HTTPException
from pydantic import Field, StrictBool, StrictInt

from . import control, discussion, library, limits, tasks, workspace as ws

PERIOD = {"once": 0, "daily": 86400, "weekly": 604800}


class Membership(ws.Input):
    members: list[str] = Field(min_length=1, max_length=3)
    share_ids: list[str] = Field(default_factory=list, max_length=6)


class ChangeMembers(Membership):
    revision: StrictInt = Field(ge=0)


class Room(Membership):
    name: str = Field(min_length=1, max_length=80)
    project: str = Field(max_length=60)
    primary: str
    source_bot_id: str = Field(default="", max_length=80)


class RoomDraft(tasks.Draft):
    # Addressing only the host makes the summary the sole step.
    members: list[str] = Field(max_length=3)


class Message(tasks.ModelSelection):
    id: UUID
    text: str = Field(min_length=1, max_length=4000)
    members: list[str] = Field(default_factory=list, max_length=3)
    revision: StrictInt = Field(default=0, ge=0)
    history_ids: list[str] | None = Field(default=None, max_length=6)
    rounds: StrictInt = Field(default=1, ge=1, le=5)
    request_limit: StrictInt | None = Field(default=None, ge=1, le=16)
    model: str = Field(min_length=1, max_length=160)


class Schedule(tasks.ModelSelection):
    draft: tasks.Draft
    due: StrictInt = Field(gt=0, le=253402300799)
    repeat: Literal["once", "daily", "weekly"] = "once"
    automatic: StrictBool = False
    model: str = Field(default="", max_length=160)


class Toggle(ws.Input):
    enabled: StrictBool
    automatic: StrictBool = False


def initialize(path):
    with ws.connect(path) as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS rooms (
                id TEXT PRIMARY KEY, name TEXT NOT NULL, project TEXT NOT NULL, team TEXT NOT NULL
            );
            CREATE TABLE IF NOT EXISTS routines (
                id TEXT PRIMARY KEY, draft TEXT NOT NULL, team TEXT NOT NULL, resources TEXT NOT NULL,
                due INTEGER, repeat TEXT NOT NULL, model TEXT NOT NULL, enabled INTEGER NOT NULL DEFAULT 1
            );
            CREATE TABLE IF NOT EXISTS routine_runs (
                routine_id TEXT NOT NULL REFERENCES routines, due INTEGER NOT NULL,
                task_id TEXT REFERENCES tasks, note TEXT NOT NULL, PRIMARY KEY(routine_id,due)
            );
        """)
        if "bot_models" not in {r["name"] for r in db.execute("PRAGMA table_info(routines)")}:
            db.execute("ALTER TABLE routines ADD COLUMN bot_models TEXT NOT NULL DEFAULT '{}'")


def verify_team(db, team, project):
    if tasks.team_for(db, [b["id"] for b in team], project) != team:
        raise HTTPException(409, "成員資料已變更，請重新建立。")


def routes(router, path, check, authorized, lock, running):
    initialize(path)
    runner = (check, authorized, lock, running)

    @router.post("/rooms")
    async def create_room(data: Room):
        if ((data.source_bot_id and data.source_bot_id != data.primary)
                or (data.share_ids and not data.source_bot_id)):
            raise HTTPException(422, "只能由原對話的 Bot 主持並分享該對話。")
        with ws.connect(path) as db:
            db.execute("BEGIN IMMEDIATE")
            team = tasks.team_for(db, [data.primary, *data.members], data.project, host=data.source_bot_id)
            shared = discussion.private_history(db, team[0], data.project, data.share_ids)
            meta = dict(team=team, revision=1 if data.source_bot_id else 0,
                        source_bot_id=data.source_bot_id, shared=shared)
            rid = str(uuid4())
            db.execute("INSERT INTO rooms VALUES(?,?,?,?)", (rid, data.name, data.project, json.dumps(meta)))
            return {"id": rid}

    @router.post("/rooms/{rid}/members")
    async def change_members(rid: str, data: ChangeMembers):
        with ws.connect(path) as db:
            db.execute("BEGIN IMMEDIATE")
            room = discussion.find(db, rid, data.revision)
            if db.execute("SELECT 1 FROM tasks WHERE room_id=? AND status='running'", (rid,)).fetchone():
                raise HTTPException(409, "請先暫停或結束進行中的討論。")
            host = room["source_bot_id"]
            lead = room["team"][0]["id"]
            team = tasks.team_for(db, [lead, *data.members], room["project"], host=host)
            shared = discussion.consent(discussion.history(db, room), data.share_ids)
            meta = dict(team=team, revision=data.revision+1, source_bot_id=host, shared=shared)
            db.execute("UPDATE rooms SET team=? WHERE id=?", (json.dumps(meta), rid))
            return {"revision": meta["revision"]}

    @router.get("/rooms")
    async def rooms():
        with ws.connect(path) as db:
            items = [discussion.info(r) for r in db.execute("SELECT * FROM rooms ORDER BY rowid DESC")]
            for room in items:
                del room["shared"]
            return {"rooms": items}

    @router.get("/rooms/{rid}")
    async def transcript(rid: str):
        with ws.connect(path) as db:
            db.execute("BEGIN")
            room = discussion.find(db, rid)
            room["history"] = discussion.history(db, room)
            room["rounds"] = []
            executions = {}
            for job in db.execute("""SELECT id,status,json_extract(resources,'$.discussion.task_id') AS source
                    FROM tasks WHERE room_id IS NULL AND json_extract(resources,'$.discussion.room_id')=?
                    ORDER BY rowid""", (rid,)):
                executions.setdefault(job["source"], []).append(dict(id=job["id"], status=job["status"]))
            for row in db.execute("""SELECT id,goal,status,error,created_at,team,
                    coalesce(json_extract(resources,'$.revision'),0) AS revision,
                    json_extract(resources,'$.request_limit') AS request_limit
                    FROM tasks WHERE room_id=? ORDER BY rowid""", (rid,)):
                team = json.loads(row["team"])
                replies = [dict(s) for s in db.execute("""SELECT name,kind,result,status,model
                    FROM task_steps WHERE task_id=? ORDER BY position""", (row["id"],))]
                room["rounds"].append(dict(row, team=team, requests=limits.task_count(db, row["id"]),
                                           replies=replies, executions=executions.get(row["id"], [])))
            return room

    @router.post("/rooms/{rid}/messages")
    async def send(rid: str, data: Message):
        tasks.ensure_available(*runner, data.model)
        with ws.connect(path) as db:
            db.execute("BEGIN IMMEDIATE")
            room = discussion.find(db, rid, data.revision)
            roster = tasks.team_for(db, [b["id"] for b in room["team"]], room["project"],
                                    host=room["source_bot_id"])
            if roster != room["team"]:
                raise HTTPException(409, "成員資料已變更，請重新核對成員。")
            members, resources = discussion.plan(db, room, data)
            draft = RoomDraft(id=data.id, primary=roster[0]["id"], project=room["project"],
                              members=members, goal=data.text)
            tid = tasks.create(db, draft, room_id=rid, resources=resources)["id"]
            tasks.verify_models(db,tasks.find(db,tid)["team"],data,check)
            tasks.begin(db, tid, tasks.Start(model=data.model, attempt=0))
        tasks.launch(path, tid, *runner, bot_models=data.bot_models)
        await asyncio.sleep(0)
        return {"id": tid}

    def available(model, bot_models):
        models = check.catalog(ready=True)
        return model in models and all(m in models for m in bot_models.values())

    def allow(model, bot_models):
        if not available(model, bot_models):
            raise HTTPException(403, "請先確認登入、可用模型與費用保護。")

    @router.post("/routines")
    async def create_schedule(data: Schedule):
        control.ensure_open(check)
        if data.due <= time.time():
            raise HTTPException(422, "請選擇未來的時間。")
        if data.automatic:
            allow(data.model, data.bot_models)
        draft = data.draft
        sid = str(draft.id)
        with ws.connect(path) as db:
            team = tasks.team_for(db, [draft.primary, *draft.members], draft.project)
            if data.automatic:
                tasks.verify_models(db,team,data,check)
            resources = library.snapshot(db, draft.project, draft.skill_id, draft.file_ids)
            db.execute("""INSERT INTO routines(id,draft,team,resources,due,repeat,model,bot_models) VALUES(?,?,?,?,?,?,?,?)""",
                       (sid, draft.model_dump_json(), json.dumps(team), json.dumps(resources), data.due,
                        data.repeat, data.model if data.automatic else "", json.dumps(data.bot_models if data.automatic else {})))
        if data.automatic:
            check.grant_schedule(sid, data.model, data.bot_models)
        return {"id": sid}

    @router.post("/routines/{sid}")
    async def toggle(sid: str, data: Toggle):
        if data.enabled:
            control.ensure_open(check)
        with ws.connect(path) as db:
            row = db.execute("SELECT * FROM routines WHERE id=?", (sid,)).fetchone()
            if not row or row["due"] is None:
                raise HTTPException(409, "排程不存在或已結束。")
            if data.enabled and data.automatic:
                allow(row["model"], json.loads(row["bot_models"]))
                verify_team(db, json.loads(row["team"]), json.loads(row["draft"])["project"])
                if row["due"] <= time.time():
                    raise HTTPException(409, "已錯過執行時間，請改為建立待辦。")
            db.execute("UPDATE routines SET enabled=? WHERE id=?", (data.enabled, sid))
        check.scheduled_grants.pop(sid, None)
        if data.enabled and data.automatic:
            check.grant_schedule(sid, row["model"], json.loads(row["bot_models"]))
        return {"id": sid}

    @router.get("/routines")
    async def schedules():
        results = []
        with ws.connect(path) as db:
            for r in db.execute("SELECT * FROM routines ORDER BY enabled DESC,due IS NULL,due"):
                runs = [dict(x) for x in db.execute("""SELECT rr.*, t.status FROM routine_runs rr
                        LEFT JOIN tasks t ON rr.task_id=t.id WHERE routine_id=? ORDER BY due DESC LIMIT 10""",
                        (r["id"],))]
                bot_models = json.loads(r["bot_models"])
                results.append(dict(bot_models=bot_models, id=r["id"], due=r["due"], enabled=bool(r["enabled"]), repeat=r["repeat"],
                                    model=r["model"], draft=json.loads(r["draft"]), team=json.loads(r["team"]),
                                    automatic=bool(r["id"] in check.scheduled_grants and available(r["model"],bot_models)), runs=runs))
        return {"routines": results}

    def tick(now):
        if check.stopped:
            return
        with ws.connect(path) as db:
            due = db.execute("""SELECT id FROM routines WHERE enabled=1 AND due<=?
                                ORDER BY due LIMIT 20""", (now,)).fetchall()
        for item in due:
            sid = item["id"]
            auto, tid = False, None
            with ws.connect(path) as db:
                # Claim the occurrence, advance the clock and queue the task in one commit.
                db.execute("BEGIN IMMEDIATE")
                r = db.execute("SELECT * FROM routines WHERE id=? AND enabled=1 AND due<=?", (sid,now)).fetchone()
                if not r:
                    continue
                period = PERIOD[r["repeat"]]
                late = now - r["due"]
                next_due = r["due"] + (late // period + 1) * period if period else None
                db.execute("UPDATE routines SET due=?,enabled=? WHERE id=?", (next_due, bool(period), sid))
                draft = tasks.Draft.model_validate_json(r["draft"]).model_copy(update={"id": uuid4()})
                try:
                    verify_team(db, json.loads(r["team"]), draft.project)
                except HTTPException:
                    note = "成員異動，已停用排程。"
                    db.execute("UPDATE routines SET enabled=0 WHERE id=?", (sid,))
                    check.scheduled_grants.pop(sid, None)
                else:
                    tid = tasks.create(db, draft, resources=json.loads(r["resources"]))["id"]
                    note = "排程已建立待辦。"
                    if r["model"]:
                        note = "未授權、逾時或工作台忙碌，請手動執行。"
                        if sid in check.scheduled_grants and late < 60:
                            try:
                                bot_models = json.loads(r["bot_models"])
                                allow(r["model"],bot_models)
                                tasks.ensure_available(*runner, r["model"])
                            except HTTPException:
                                pass
                            else:
                                auto, note = True, "已依本次登入授權啟動排程。"
                    tasks.event(db, tid, "queued", note)
                    if auto:
                        tasks.begin(db, tid, tasks.Start(model=r["model"], attempt=0))
                db.execute("INSERT INTO routine_runs VALUES(?,?,?,?)", (sid, r["due"], tid, note))
            if not period:
                check.scheduled_grants.pop(sid, None)
            if auto:
                tasks.launch(path, tid, *runner, bot_models=bot_models)

    return tick


async def monitor(tick):
    while True:
        try:
            tick(int(time.time()))
        except sqlite3.Error:
            logging.getLogger(__name__).exception("排程資料庫暫時無法使用")
        await asyncio.sleep(2)
