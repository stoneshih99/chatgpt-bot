"""Private, project-scoped Bot documents. Host copies are explicit one-way exports."""
from contextlib import ExitStack
import hashlib
import os
from pathlib import Path
from uuid import UUID, uuid4

from fastapi import HTTPException
from pydantic import Field, ValidationError

from . import library, workspace as ws


class Document(library.Document):
    project: str = Field(max_length=60, pattern=r"^[^\x00-\x1f]*$")


class Edit(Document, library.Revision):
    pass


class Selection(library.Revision):
    project: str = Field(max_length=60, pattern=r"^[^\x00-\x1f]*$")


def initialize(path):
    with ws.connect(path) as db:
        db.execute("""CREATE TABLE IF NOT EXISTS desk_files (
            id TEXT PRIMARY KEY, bot_id TEXT NOT NULL REFERENCES bots ON DELETE CASCADE,
            project TEXT NOT NULL, name TEXT NOT NULL, text TEXT NOT NULL,
            version INTEGER NOT NULL DEFAULT 1, updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
            UNIQUE(bot_id,project,name)
        )""")


def check_owner(db, bid, project):
    bot = ws.find(db, bid)
    if bot["status"] != "active" or bot["project"] != project:
        raise HTTPException(409, "請重新確認 Bot 的啟用狀態與所屬專案。")


def read(db, bid, project, fid):
    check_owner(db, bid, project)
    row = db.execute("""SELECT name,text,version FROM desk_files
                        WHERE bot_id=? AND project=? AND id=?""", (bid, project, fid)).fetchone()
    if not row:
        raise HTTPException(404, "這個 Bot 的目前工作區找不到檔案。")
    return dict(row)


def export_copy(root, bid, item, version, *, task_id=None):
    # Never use a Bot or project label as a directory name, even after a restore.
    parts = ("workspaces", hashlib.sha256(bid.encode()).hexdigest()[:24],
             hashlib.sha256(item.project.encode()).hexdigest()[:24])
    if task_id is not None:
        parts += ("task-"+UUID(task_id).hex,)
    source = Path(item.name)
    name = f"{uuid4().hex[:12]}-v{version}-{source.stem[:48]}{source.suffix}"
    flags = os.O_CREAT | os.O_EXCL | os.O_WRONLY
    with ExitStack() as stack:
        if os.name == "nt":
            # Windows does not support dir_fd. Reject reparse points for each level.
            if root.is_symlink() or root.is_junction():
                raise OSError
            folder = root.resolve(strict=True)
            for part in parts:
                folder /= part
                folder.mkdir(mode=0o700, exist_ok=True)
                if folder.is_symlink() or folder.is_junction() or folder.resolve(strict=True) != folder:
                    raise OSError
            fd = os.open(folder / name, flags | os.O_BINARY, 0o600)
        else:
            # Anchor every component to the opened parent, never follow a link.
            dflags = os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
            parent = os.open(root, dflags)
            stack.callback(os.close, parent)
            for part in parts:
                try:
                    os.mkdir(part, mode=0o700, dir_fd=parent)
                except FileExistsError:
                    pass
                parent = os.open(part, dflags, dir_fd=parent)
                stack.callback(os.close, parent)
            fd = os.open(name, flags | os.O_NOFOLLOW, 0o600, dir_fd=parent)
        with os.fdopen(fd, "wb") as output:
            output.write(item.text.encode("utf-8"))
    return Path(*parts, name).as_posix()


def selected(db, bid, fid, data):
    row = read(db, bid, data.project, fid)
    if row["version"] != data.version:
        raise HTTPException(409, "檔案已變更，請重新確認內容。")
    # Revalidate data read from the database before writing to a host or sharing.
    try:
        return Document(project=data.project, name=row["name"], text=row["text"])
    except ValidationError as exc:
        raise HTTPException(422, "請先修正檔案名稱或內容。") from exc


def routes(router, path):
    initialize(path)

    @router.get("/desks/{bid}")
    async def catalog(bid: str, project: str):
        with ws.connect(path) as db:
            check_owner(db, bid, project)
            return {"files": [dict(r) for r in db.execute("""SELECT id,name,version,length(text) AS size,
                updated_at FROM desk_files WHERE bot_id=? AND project=? ORDER BY name""", (bid, project))]}

    @router.get("/desks/{bid}/{fid}")
    async def detail(bid: str, fid: str, project: str):
        with ws.connect(path) as db:
            return read(db, bid, project, fid)

    @router.post("/desks/{bid}")
    async def create(bid: str, data: Document):
        fid = str(uuid4())
        with ws.connect(path) as db:
            check_owner(db, bid, data.project)
            db.execute("INSERT INTO desk_files(id,bot_id,project,name,text) VALUES(?,?,?,?,?)",
                       (fid, bid, data.project, data.name, data.text))
            return {"id": fid, "version": 1}

    @router.post("/desks/{bid}/{fid}")
    async def edit(bid: str, fid: str, data: Edit):
        with ws.connect(path) as db:
            check_owner(db, bid, data.project)
            library.changed(db.execute("""UPDATE desk_files SET name=?,text=?,updated_at=CURRENT_TIMESTAMP,
                version=version+1 WHERE bot_id=? AND project=? AND id=? AND version=?""",
                (data.name, data.text, bid, data.project, fid, data.version)))
            return {"id": fid, "version": data.version + 1}

    @router.post("/desks/{bid}/{fid}/delete")
    async def delete(bid: str, fid: str, data: Selection):
        with ws.connect(path) as db:
            check_owner(db, bid, data.project)
            library.changed(db.execute("""DELETE FROM desk_files
                WHERE bot_id=? AND project=? AND id=? AND version=?""", (bid, data.project, fid, data.version)))
            return {"deleted": fid}

    @router.post("/desks/{bid}/{fid}/share")
    async def share(bid: str, fid: str, data: Selection):
        with ws.connect(path) as db:
            doc = selected(db, bid, fid, data)
            library.check_project(db, doc.project)
            shared_id = str(uuid4())
            db.execute("INSERT INTO project_files(id,project,name,text) VALUES(?,?,?,?)",
                       (shared_id, doc.project, doc.name, doc.text))
            return {"id": shared_id, "version": 1}

    @router.post("/desks/{bid}/{fid}/export")
    async def export(bid: str, fid: str, data: Selection):
        with ws.connect(path) as db:
            doc = selected(db, bid, fid, data)
            try:
                return {"path": export_copy(path.parent, bid, doc, data.version)}
            except OSError as exc:
                raise HTTPException(409, "無法匯出，請檢查主機的工作目錄、連結與寫入權限。") from exc
