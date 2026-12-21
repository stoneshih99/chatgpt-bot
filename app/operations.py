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

from . import control, library, tasks, workspace as ws

PERIOD = {"once": 0, "daily": 86400, "weekly": 604800}


class Room(ws.Input):
    name: str = Field(min_length=1, max_length=80)
    project: str = Field(max_length=60)
    primary: str
    members: list[str] = Field(min_length=1, max_length=3)


class Message(tasks.ModelSelection):
    id: UUID
    text: str = Field(min_length=1, max_length=4000)
    members: list[str] = Field(min_length=1, max_length=3)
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


def room_info(row):
    if row is None:
        raise HTTPException(404, "找不到群組。")
    return dict(row, team=json.loads(row["team"]))


def history(db, rid):
    # Freeze a bounded history on send. Resuming later cannot see future rounds.
    previous = []
    remaining = 12000
    for row in db.execute("""SELECT id,goal FROM tasks WHERE room_id=? AND status='completed'
                             ORDER BY rowid DESC LIMIT 6""", (rid,)):
        turn = [{"name": "使用者", "text": row["goal"]}]
        turn.extend({"name": s["name"], "text": s["result"]} for s in tasks.steps(db, row["id"]))
        for item in reversed(turn):
            item["text"] = item["text"][:remaining]
            previous.append(item)
            remaining -= len(item["text"])
            if not remaining:
                return previous[::-1]
    return previous[::-1]


def verify_team(db, team, project):
    if tasks.team_for(db, [b["id"] for b in team], project) != team:
        raise HTTPException(409, "成員資料已變更，請重新建立。")


def routes(router, path, check, authorized, lock, running):
    initialize(path)
    runner = (check, authorized, lock, running)

    @router.post("/rooms")
    async def create_room(data: Room):
        with ws.connect(path) as db:
            team = tasks.team_for(db, [data.primary, *data.members], data.project)
            rid = str(uuid4())
            db.execute("INSERT INTO rooms VALUES(?,?,?,?)", (rid, data.name, data.project, json.dumps(team)))
            return {"id": rid}

    @router.get("/rooms")
    async def rooms():
        with ws.connect(path) as db:
            return {"rooms": [room_info(r) for r in db.execute("SELECT * FROM rooms ORDER BY rowid DESC")]}

    @router.get("/rooms/{rid}")
    async def transcript(rid: str):
        with ws.connect(path) as db:
            room = room_info(db.execute("SELECT * FROM rooms WHERE id=?", (rid,)).fetchone())
            room["rounds"] = [dict(row, replies=[dict(s) for s in db.execute(
                """SELECT name,kind,result,status,model FROM task_steps WHERE task_id=? ORDER BY position""", (row["id"],))])
                for row in db.execute("""SELECT id,goal,status,error,created_at FROM tasks
                                         WHERE room_id=? ORDER BY rowid""", (rid,))]
            return room

    @router.post("/rooms/{rid}/messages")
    async def send(rid: str, data: Message):
        tasks.ensure_available(*runner, data.model)
        with ws.connect(path) as db:
            room = room_info(db.execute("SELECT * FROM rooms WHERE id=?", (rid,)).fetchone())
            verify_team(db, room["team"], room["project"])
            if not set(data.members) <= {b["id"] for b in room["team"][1:]}:
                raise HTTPException(422, "請選擇群組內的成員。")
            draft = tasks.Draft(id=data.id, primary=room["team"][0]["id"], project=room["project"],
                                members=data.members, goal=data.text)
            tid = tasks.create(db, draft, room_id=rid, resources={"history": history(db, rid)})["id"]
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
