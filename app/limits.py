"""Local request ceilings. A committed reservation survives cancellation and restart."""
from datetime import datetime, timedelta, timezone
from typing import Annotated

from pydantic import Field, StrictInt

from . import workspace as ws
from .subscription import Blocked

Count = Annotated[StrictInt, Field(ge=0, le=999999)]


class Settings(ws.Input):
    daily: Count
    per_task: Count
    bots: dict[str, Count]


def today():
    return datetime.now(timezone(timedelta(hours=8))).date().isoformat()


def initialize(path):
    with ws.connect(path) as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS request_limits (
                id INTEGER PRIMARY KEY CHECK(id=1), daily INTEGER NOT NULL, per_task INTEGER NOT NULL
            );
            INSERT OR IGNORE INTO request_limits VALUES(1,0,0);
            CREATE TABLE IF NOT EXISTS bot_limits (
                bot_id TEXT PRIMARY KEY REFERENCES bots ON DELETE CASCADE, daily INTEGER NOT NULL
            );
            CREATE TABLE IF NOT EXISTS model_requests (
                id INTEGER PRIMARY KEY, day TEXT NOT NULL,
                bot_id TEXT REFERENCES bots ON DELETE SET NULL, task_id TEXT, tokens INTEGER
            );
            CREATE INDEX IF NOT EXISTS requests_day ON model_requests(day,bot_id);
            CREATE INDEX IF NOT EXISTS requests_task ON model_requests(task_id);
        """)


def task_count(db, tid):
    return db.execute("SELECT count(*) FROM model_requests WHERE task_id=?", (tid,)).fetchone()[0]


def reserve(path, bots, tid=None):
    # Check the entire parallel group while holding the writer lock. A rejected
    # group spends nothing and leaves all previous step output intact.
    with ws.connect(path) as db:
        db.execute("BEGIN IMMEDIATE")
        day = today()
        daily, per_task = db.execute("SELECT daily,per_task FROM request_limits").fetchone()
        used = db.execute("SELECT count(*) FROM model_requests WHERE day=?", (day,)).fetchone()[0]

        def check(label, cap, count, needed):
            if cap and count+needed > cap:
                raise Blocked("BLOCKED_LOCAL_LIMIT",
                    f"本機{label}上限為 {cap} 次，已用 {count} 次，本批需要 {needed} 次。"
                    "本批未送出，請查看「用量管理」。")

        check("工作台每日", daily, used, len(bots))
        if tid:
            check("單一任務累計", per_task, task_count(db,tid), len(bots))
        ids = []
        for bid in bots:
            row = db.execute("""SELECT b.name,l.daily FROM bot_limits l JOIN bots b ON b.id=l.bot_id
                                WHERE l.bot_id=?""", (bid,)).fetchone()
            if row:
                count = db.execute("SELECT count(*) FROM model_requests WHERE day=? AND bot_id=?",
                                   (day,bid)).fetchone()[0]
                check(f"「{row['name']}」每日", row["daily"], count, 1)
            ids.append(db.execute("INSERT INTO model_requests(day,bot_id,task_id) VALUES(?,?,?)",
                                  (day,bid,tid)).lastrowid)
        return ids


def report(path, rid, tokens):
    if type(tokens) is int and 0 <= tokens < 2**63:
        with ws.connect(path) as db:
            db.execute("UPDATE model_requests SET tokens=? WHERE id=?", (tokens,rid))


def routes(router, path):
    initialize(path)

    @router.get("/usage")
    async def usage():
        with ws.connect(path) as db:
            db.execute("BEGIN")
            day = today()
            view = dict(db.execute("SELECT daily,per_task FROM request_limits").fetchone())
            view.update(db.execute("""SELECT count(*) AS used,coalesce(sum(tokens),0) AS tokens,
                count(*)-count(tokens) AS unknown FROM model_requests WHERE day=?""", (day,)).fetchone())
            bots = {row["id"]:dict(row) for row in db.execute("""
                SELECT b.id,b.name,coalesce(l.daily,0) AS daily,count(r.id) AS used
                FROM bots b LEFT JOIN bot_limits l ON b.id=l.bot_id
                LEFT JOIN model_requests r ON r.bot_id=b.id AND r.day=?
                GROUP BY b.id ORDER BY b.is_primary DESC,b.rowid""", (day,))}
            return dict(view, day=day, bots=bots)

    @router.post("/usage")
    async def configure(data: Settings):
        with ws.connect(path) as db:
            db.execute("BEGIN IMMEDIATE")
            db.execute("UPDATE request_limits SET daily=?,per_task=?", (data.daily,data.per_task))
            for bid, cap in data.bots.items():
                ws.find(db, bid)
                db.execute("INSERT OR REPLACE INTO bot_limits VALUES(?,?)", (bid,cap))
        return {"saved": True}
