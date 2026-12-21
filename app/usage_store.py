"""SQLite usage records shared with the installer, which has no web dependencies."""

# Old snapshots share row IDs with their source. Use the same key when either
# side predates request_uid, even if the rows are subsequently renumbered.
LEGACY_UID = "printf('legacy:%s:%d:%s:%s',day,id,bot_id,task_id)"


def initialize(db):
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
            bot_id TEXT REFERENCES bots ON DELETE SET NULL, task_id TEXT, tokens INTEGER, request_uid TEXT
        );
        CREATE INDEX IF NOT EXISTS requests_day ON model_requests(day,bot_id);
        CREATE INDEX IF NOT EXISTS requests_task ON model_requests(task_id);
    """)
    if "request_uid" not in {r[1] for r in db.execute("PRAGMA table_info(model_requests)")}:
        db.execute("ALTER TABLE model_requests ADD COLUMN request_uid TEXT")
    db.execute(f"UPDATE model_requests SET request_uid={LEGACY_UID} WHERE request_uid IS NULL")
    db.execute("CREATE UNIQUE INDEX IF NOT EXISTS requests_uid ON model_requests(request_uid)")


def merge_previous(db, previous):
    """Only the staged restore is writable. Never roll back a local reservation."""
    db.execute("ATTACH DATABASE ? AS prior", (previous.as_uri() + "?mode=ro",))
    columns = {r[1] for r in db.execute("PRAGMA prior.table_info(model_requests)")}
    if not columns:
        return
    initialize(db)
    uid = f"coalesce(request_uid,{LEGACY_UID})" if "request_uid" in columns else LEGACY_UID
    # Keep the global count even if the restored snapshot lacks a newer Bot.
    db.execute(f"""INSERT INTO main.model_requests(request_uid,day,bot_id,task_id,tokens)
        SELECT {uid},day,(SELECT id FROM main.bots WHERE id=r.bot_id),task_id,tokens
        FROM prior.model_requests AS r WHERE true
        ON CONFLICT(request_uid) DO UPDATE SET
            tokens=coalesce(model_requests.tokens,excluded.tokens),
            bot_id=coalesce(model_requests.bot_id,excluded.bot_id)""")

    # Zero means unlimited. Neither side may silently relax a configured cap.
    def stricter(a, b):
        return min(a, b) if a and b else max(a, b)

    db.create_function("stricter", 2, stricter)
    db.execute("""UPDATE main.request_limits SET
        daily=stricter(daily,(SELECT daily FROM prior.request_limits WHERE id=1)),
        per_task=stricter(per_task,(SELECT per_task FROM prior.request_limits WHERE id=1))""")
    db.execute("""INSERT INTO main.bot_limits(bot_id,daily)
        SELECT bot_id,daily FROM prior.bot_limits WHERE bot_id IN (SELECT id FROM main.bots)
        ON CONFLICT(bot_id) DO UPDATE SET daily=stricter(bot_limits.daily,excluded.daily)""")
