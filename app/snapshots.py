"""Consistent SQLite snapshots, host exports and recoverable local replacement."""

import json
import os
import re
import shutil
import sqlite3
import stat
import tempfile
from contextlib import closing
from hashlib import sha256
from pathlib import Path
from uuid import uuid4

from . import usage_store


def snapshot(source, output, *, previous=None):
    def progress(status, remaining, total):
        if status in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
            raise RuntimeError("資料庫忙碌中，請先停止工作台再重試。")

    try:
        with (
            closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as src,
            closing(sqlite3.connect(output.absolute().as_uri(), uri=True)) as dest,
        ):
            src.execute("PRAGMA trusted_schema=OFF")
            src.backup(dest, progress=progress)
            dest.execute("PRAGMA trusted_schema=OFF")
            dest.execute("PRAGMA journal_mode=DELETE")
            if (
                dest.execute("PRAGMA integrity_check").fetchone() != ("ok",)
                or dest.execute("PRAGMA foreign_key_check").fetchone()
                or dest.execute("SELECT 1 FROM sqlite_schema WHERE type='view'").fetchone()
            ):
                raise ValueError("資料庫驗證失敗，未還原。")
            for table, columns in {
                "bots": {
                    "id",
                    "name",
                    "role",
                    "instructions",
                    "group_name",
                    "status",
                    "is_primary",
                    "pinned",
                    "created_at",
                },
                "memories": {"id", "bot_id", "category", "text", "source", "created_at", "updated_at"},
                "turns": {
                    "id",
                    "bot_id",
                    "prompt",
                    "reply",
                    "status",
                    "model",
                    "tokens",
                    "trace",
                    "error",
                    "created_at",
                    "finished_at",
                },
            }.items():
                if not columns <= {row[1] for row in dest.execute(f"PRAGMA table_info({table})")}:
                    raise ValueError("請選擇完整的 Doremi 工作台備份。")
            if previous is not None:
                tables = {row[0] for row in dest.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
                dest.setconfig(sqlite3.SQLITE_DBCONFIG_ENABLE_TRIGGER, False)
                with dest:
                    if previous.exists():
                        usage_store.merge_previous(dest, previous)
                    if "routines" in tables:
                        dest.execute("UPDATE routines SET enabled=0")
                    if "tool_requests" in tables:
                        dest.execute("""UPDATE tool_requests SET status='revoked', finished_at=unixepoch(),
                                     error='還原備份後須重新送審。' WHERE status IN ('pending','running')""")
                    if "tool_grants" in tables:
                        dest.execute("DELETE FROM tool_grants")
                    if dest.execute("PRAGMA main.foreign_key_check").fetchone():
                        raise ValueError("還原後的資料關聯驗證失敗，未取代原始資料庫。")
    except sqlite3.Error as exc:
        raise ValueError("無法讀取或驗證 Doremi 資料庫，請檢查備份檔案與磁碟空間。") from exc


DB = "state.sqlite3"
PARTS = (DB, "workspaces", "agents")
JOURNAL = ".restore-pending"


def safe(path, *, folder=False):
    info = path.lstat()
    if (
        path.is_junction()
        or path.is_symlink()
        or not (stat.S_ISDIR(info.st_mode) if folder else stat.S_ISREG(info.st_mode) and info.st_nlink == 1)
    ):
        raise ValueError("備份範圍內有連結或特殊檔案，請先檢查工作區。")


def copy_exports(source, target):
    target.mkdir(mode=0o700)
    if not source.exists() and not source.is_symlink():
        return
    safe(source, folder=True)
    for entry in source.iterdir():
        if entry.is_dir():
            copy_exports(entry, target / entry.name)
        else:
            safe(entry)
            with (
                os.fdopen(
                    os.open(entry, os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0)),
                    "rb",
                ) as src,
                (target / entry.name).open("xb") as dst,
            ):
                if not os.path.samestat(entry.lstat(), os.fstat(src.fileno())):
                    raise ValueError("工作檔正在變更，請稍後再備份。")
                before = os.fstat(src.fileno())
                shutil.copyfileobj(src, dst)
                after = entry.lstat()
                if (
                    not os.path.samestat(before, after)
                    or before.st_size != after.st_size
                    or before.st_mtime_ns != after.st_mtime_ns
                ):
                    raise ValueError("工作檔正在變更，請稍後再備份。")
            (target / entry.name).chmod(0o600)


def inventory(stage):
    files = {}
    safe(stage, folder=True)
    for item in stage.rglob("*"):
        if item.is_dir():
            safe(item, folder=True)
            continue
        safe(item)
        key = item.relative_to(stage).as_posix()
        if key == "manifest.json":
            continue
        if key != DB and not key.startswith("workspaces/"):
            raise ValueError("備份包含非工作台檔案。")
        with item.open("rb") as stream:
            digest = sha256()
            for chunk in iter(lambda: stream.read(1024 * 1024), b""):
                digest.update(chunk)
        files[key] = digest.hexdigest()
    return {"format": "doremi.workspace.v1", "files": files}


def capture(root, stage):
    safe(root / DB)
    stage.mkdir(mode=0o700)
    snapshot(root / DB, stage / DB)
    copy_exports(root / "workspaces", stage / "workspaces")
    (stage / "manifest.json").write_text(json.dumps(inventory(stage)), encoding="utf-8")


def validate(stage, current):
    safe(stage / "manifest.json")
    safe(stage / DB)
    safe(stage / "workspaces", folder=True)
    if {p.name for p in stage.iterdir()} != {DB, "workspaces", "manifest.json"} or (
        inventory(stage) != json.loads((stage / "manifest.json").read_text(encoding="utf-8"))
    ):
        raise ValueError("檔案清單或內容驗證失敗。")

    def schema(path):
        with closing(sqlite3.connect(path.as_uri() + "?mode=ro", uri=True)) as db:
            db.execute("PRAGMA trusted_schema=OFF")
            tables = {
                name: sorted(r[1] for r in db.execute("SELECT * FROM pragma_table_info(?)", (name,)))
                for (name,) in db.execute(
                    "SELECT name FROM sqlite_schema WHERE type='table' AND name NOT LIKE 'sqlite_%'"
                )
            }
            triggers = set(db.execute("SELECT name,sql FROM sqlite_schema WHERE type='trigger'"))
            return tables, triggers

    if schema(stage / DB) != schema(current):
        raise ValueError("此備份的資料庫結構不同，請先使用相容的工作台版本。")


def recover(root):
    """Roll back an interrupted multi-directory swap before opening SQLite."""
    journal = root / JOURNAL
    if not journal.exists():
        return
    safe(journal)
    name = journal.read_text(encoding="ascii")
    if not re.fullmatch(r"restore-[a-f0-9]{32}", name):
        raise ValueError("還原記錄損毀，請先保留原檔。")
    old = root / "backups" / name
    safe(old.parent, folder=True)
    safe(old, folder=True)
    for part in reversed(PARTS):
        if (old / part).exists():
            if (root / part).exists():
                os.replace(root / part, old / ("unused-" + part))
            os.replace(old / part, root / part)
    journal.unlink()


def restore(root, stage):
    """Caller must exclude concurrent work and pause scheduling during this operation."""
    from . import profiles, tasks
    from . import workspace as ws

    safe(root / DB)
    if any((root / (DB + suffix)).exists() for suffix in ("-journal", "-wal", "-shm")):
        raise ValueError("仍有資料庫日誌，已取消還原。")
    validate(stage, root / DB)
    with tempfile.TemporaryDirectory(dir=root) as tmp:
        incoming = Path(tmp)
        snapshot(stage / DB, incoming / DB, previous=root / DB)
        (incoming / DB).chmod(0o600)
        copy_exports(stage / "workspaces", incoming / "workspaces")
        with ws.connect(incoming / DB) as db:
            if (
                db.execute("SELECT count(*) FROM bots WHERE is_primary=1 AND status='active'").fetchone()[0]
                != 1
            ):
                raise ValueError("備份缺少可用的主助理。")
        ws.initialize(incoming / DB)
        tasks.initialize(incoming / DB)
        with ws.connect(incoming / DB) as db:
            db.execute("UPDATE execution_control SET stopped=1")
            profiles.sync(db, incoming, True)
        for part in PARTS[1:]:
            (root / part).mkdir(mode=0o700, exist_ok=True)
            safe(root / part, folder=True)
        old = root / "backups" / ("restore-" + uuid4().hex)
        old.parent.mkdir(mode=0o700, exist_ok=True)
        safe(old.parent, folder=True)
        old.mkdir(mode=0o700)
        journal = root / JOURNAL
        with journal.open("x", encoding="ascii") as file:
            file.write(old.name)
            file.flush()
            os.fsync(file.fileno())
        try:
            for part in PARTS:
                os.replace(root / part, old / part)
                os.replace(incoming / part, root / part)
            # A restored DB must re-confirm its GitHub pairing before the next push.
            (root / "github-sync.json").unlink(missing_ok=True)
            journal.unlink()
        except Exception:
            recover(root)
            raise
    return old
