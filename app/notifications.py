"""Local notices, recorded in the same transaction as the originating change."""
from fastapi import HTTPException
from pydantic import Field, StrictInt

from . import workspace as ws


class ReadThrough(ws.Input):
    through: StrictInt = Field(ge=0, le=2**63-1)


def initialize(path):
    with ws.connect(path) as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS notices (
                id INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT NOT NULL,
                task_id TEXT REFERENCES tasks ON DELETE CASCADE, attempt INTEGER,
                turn_id TEXT UNIQUE REFERENCES turns ON DELETE CASCADE,
                request_id TEXT REFERENCES tool_requests ON DELETE CASCADE,
                routine_id TEXT REFERENCES routines ON DELETE CASCADE, due INTEGER,
                message TEXT NOT NULL DEFAULT '', created_at TEXT DEFAULT CURRENT_TIMESTAMP, read_at TEXT,
                UNIQUE(task_id,attempt), UNIQUE(request_id,kind), UNIQUE(routine_id,due)
            );
            CREATE INDEX IF NOT EXISTS unread_notices ON notices(id) WHERE read_at IS NULL;
            CREATE TRIGGER IF NOT EXISTS notify_task AFTER UPDATE OF status ON tasks
            WHEN OLD.status!=NEW.status AND NEW.status IN ('completed','blocked','failed','interrupted')
            BEGIN
                INSERT OR IGNORE INTO notices(kind,task_id,attempt,message)
                VALUES(NEW.status,NEW.id,NEW.attempt,substr(coalesce(NEW.error,''),1,180));
            END;
            CREATE TRIGGER IF NOT EXISTS notify_turn AFTER UPDATE OF status ON turns
            WHEN OLD.status!=NEW.status AND NEW.status IN ('BLOCKED_QUOTA','BLOCKED_AUTH','BLOCKED_ENVIRONMENT')
            BEGIN
                INSERT OR IGNORE INTO notices(kind,turn_id) VALUES(NEW.status,NEW.id);
            END;
            CREATE TRIGGER IF NOT EXISTS notify_local_limit AFTER UPDATE OF status ON turns
            WHEN OLD.status!=NEW.status AND NEW.status='BLOCKED_LOCAL_LIMIT'
            BEGIN
                INSERT OR IGNORE INTO notices(kind,turn_id,message) VALUES(NEW.status,NEW.id,NEW.error);
            END;
            CREATE TRIGGER IF NOT EXISTS notify_approval AFTER INSERT ON tool_requests
            WHEN NEW.status='pending'
            BEGIN
                INSERT OR IGNORE INTO notices(kind,request_id) VALUES('approval',NEW.id);
            END;
            CREATE TRIGGER IF NOT EXISTS notify_tool_result AFTER UPDATE OF status ON tool_requests
            WHEN OLD.status!=NEW.status AND NEW.status!='pending'
            BEGIN
                DELETE FROM notices WHERE kind='approval' AND request_id=NEW.id;
                INSERT OR IGNORE INTO notices(kind,request_id,message)
                SELECT 'tool_failed',NEW.id,substr(coalesce(NEW.error,''),1,180)
                WHERE NEW.status IN ('failed','blocked','interrupted');
            END;
            CREATE TRIGGER IF NOT EXISTS notify_routine AFTER INSERT ON routine_runs
            WHEN NEW.task_id IS NULL OR EXISTS (
                SELECT 1 FROM routines r JOIN tasks t ON t.id=NEW.task_id
                WHERE r.id=NEW.routine_id AND r.model<>'' AND t.status='queued')
            BEGIN
                INSERT OR IGNORE INTO notices(kind,routine_id,due,message)
                VALUES('routine',NEW.routine_id,NEW.due,substr(NEW.note,1,180));
            END;
            INSERT OR IGNORE INTO notices(kind,request_id)
            SELECT 'approval',id FROM tool_requests WHERE status='pending' AND expires_at>unixepoch();
        """)


# Requests can expire even when the approval page is never opened.
VISIBLE = """(n.kind!='approval' OR EXISTS (
    SELECT 1 FROM tool_requests a WHERE a.id=n.request_id AND a.status='pending' AND a.expires_at>unixepoch()))"""


def unread(db):
    return db.execute(f"SELECT count(*) FROM notices n WHERE n.read_at IS NULL AND {VISIBLE}").fetchone()[0]


def routes(router, path):
    initialize(path)

    @router.get("/notifications")
    async def feed():
        with ws.connect(path) as db:
            db.execute("BEGIN")
            rows = db.execute(f"""SELECT n.id,n.kind,n.task_id,n.request_id,n.routine_id,n.message,
                    n.created_at,n.read_at,t.bot_id,substr(k.goal,1,100) AS goal,
                    coalesce(b.name,a.name) AS name,a.tool,a.expires_at
                FROM notices n LEFT JOIN turns t ON n.turn_id=t.id LEFT JOIN bots b ON b.id=t.bot_id
                LEFT JOIN tasks k ON n.task_id=k.id LEFT JOIN tool_requests a ON n.request_id=a.id
                WHERE {VISIBLE} ORDER BY n.read_at IS NULL DESC,n.id DESC LIMIT 100""")
            items = [dict(row) for row in rows]
            return {"notifications": items, "unread": unread(db),
                    "through": max((r["id"] for r in items), default=0)}

    @router.post("/notifications/read")
    async def read_all(data: ReadThrough):
        with ws.connect(path) as db:
            db.execute("UPDATE notices SET read_at=CURRENT_TIMESTAMP WHERE read_at IS NULL AND id<=?",
                       (data.through,))
            return {"unread": unread(db)}

    @router.post("/notifications/{nid}/read")
    async def mark(nid: int):
        with ws.connect(path) as db:
            if not 0 < nid <= 2**63-1 or not db.execute(
                    "UPDATE notices SET read_at=coalesce(read_at,CURRENT_TIMESTAMP) WHERE id=?", (nid,)).rowcount:
                raise HTTPException(404, "這則通知已失效或不存在。")
            return {"unread": unread(db)}
