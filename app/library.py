"""Local versioned instructions, project text files and portable Bot profiles."""
import re
from typing import Annotated, Literal
from uuid import uuid4

from fastapi import HTTPException
from pydantic import Field, StrictBool, StrictInt, StringConstraints, field_validator

from . import workspace as ws


class Skill(ws.Input):
    name: str = Field(min_length=1, max_length=80, pattern=r"^[^\x00-\x1f]+$")
    instructions: str = Field(min_length=1, max_length=4000, pattern=r"^[^\x00]+$")


class Revision(ws.Input):
    version: StrictInt = Field(ge=1)


class EditSkill(Skill, Revision):
    pass


class Switch(Revision):
    enabled: StrictBool


class FileKey(ws.Input):
    project: str = Field(min_length=1, max_length=60, pattern=r"^[^\x00-\x1f]+$")


class Document(FileKey):
    name: str = Field(min_length=1, max_length=120, pattern=r'^[^.<>:"/\\|?*\x00-\x1f][^<>:"/\\|?*\x00-\x1f]*\.(txt|md|csv|json)$')
    text: Annotated[str, StringConstraints(strip_whitespace=False)] = Field(
        min_length=1, max_length=8000, pattern=r"^[^\x00-\x08\x0b\x0c\x0e-\x1f]+$")

    @field_validator("text")
    @classmethod
    def nonempty(cls, value):
        if not value.strip():
            raise ValueError("檔案不可空白。")
        return value


class EditDocument(Document, Revision):
    pass


class RemoveDocument(FileKey, Revision):
    pass


class Profile(ws.Input):
    name: str = Field(min_length=1, max_length=80, pattern=r"^[^\x00-\x1f]+$")
    role: str = Field(min_length=1, max_length=120, pattern=r"^[^\x00-\x1f]+$")
    instructions: str = Field(default="", max_length=4000, pattern=r"^[^\x00]*$")

    @field_validator("name", "role", "instructions")
    @classmethod
    def public_text(cls, value):
        if re.search(r"(?i)\b(?:bearer\s+\S+|sk-[\w-]{8,}|gh[pousr]_\w+|"
                     r"(?:password|secret|(?:api[ _-]?key|(?:access|refresh)[ _-]?token))\s*[:=])"
                     r"|-----BEGIN [^-]*PRIVATE KEY|(?:密碼|金鑰)\s*[:：=]", value):
            raise HTTPException(422, "內容疑似含有憑證，請移除後再試。")
        return value


class Template(Profile):
    format: Literal["doremi.bot.v1"]


def initialize(path):
    with ws.connect(path) as db:
        db.executescript("""
            CREATE TABLE IF NOT EXISTS skills (
                id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE,
                version INTEGER NOT NULL DEFAULT 1, enabled INTEGER NOT NULL DEFAULT 1
            );
            CREATE TABLE IF NOT EXISTS skill_versions (
                skill_id TEXT NOT NULL REFERENCES skills ON DELETE CASCADE,
                version INTEGER NOT NULL, name TEXT NOT NULL, instructions TEXT NOT NULL,
                created_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, PRIMARY KEY(skill_id,version)
            );
            CREATE TABLE IF NOT EXISTS project_files (
                id TEXT PRIMARY KEY, project TEXT NOT NULL CHECK(project<>''),
                name TEXT NOT NULL, text TEXT NOT NULL, version INTEGER NOT NULL DEFAULT 1,
                updated_at TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, UNIQUE(project,name)
            );
        """)


def check_project(db, project):
    if not project or not db.execute("SELECT 1 FROM bots WHERE project=? AND status='active'",
                                     (project,)).fetchone():
        raise HTTPException(409, "請先為啟用中的 Bot 設定這個專案。")


def file_row(db, project, fid):
    row = db.execute("SELECT name,version,text FROM project_files WHERE project=? AND id=?",
                     (project, fid)).fetchone()
    if not row:
        raise HTTPException(404, "這個專案找不到指定的檔案。")
    return dict(row)


def snapshot(db, project: str, skill_id: str, file_ids: list[str]) -> dict:
    """Freeze exactly what the user attached to a new task."""
    selected = {}
    if skill_id:
        row = db.execute("""SELECT s.name,s.version,v.instructions FROM skills s JOIN skill_versions v
                            ON v.skill_id=s.id AND s.version=v.version WHERE s.id=? AND s.enabled=1""",
                         (skill_id,)).fetchone()
        if not row:
            raise HTTPException(409, "Skill 已停用或不存在，請重新選擇。")
        selected["skill"] = dict(row)
    if file_ids:
        if len(file_ids) > 3 or len(set(file_ids)) != len(file_ids):
            raise HTTPException(422, "最多選擇三份不同的專案檔案。")
        check_project(db, project)
        files = [file_row(db, project, fid) for fid in file_ids]
        if sum(len(f["text"]) for f in files) > 12000:
            raise HTTPException(422, "專案檔案合計不可超過 12,000 字。")
        selected["files"] = files
    return selected


def changed(cursor):
    if not cursor.rowcount:
        raise HTTPException(409, "資料已更新或不存在，請重新整理。")


def routes(router, path):
    initialize(path)

    @router.get("/library")
    async def catalog(project: str = ""):
        with ws.connect(path) as db:
            skills = [dict(s) for s in db.execute("SELECT * FROM skills ORDER BY name COLLATE NOCASE")]
            files = []
            if project:
                check_project(db, project)
                files = [dict(f) for f in db.execute("""SELECT id,name,version,length(text) AS size,updated_at
                         FROM project_files WHERE project=? ORDER BY name""", (project,))]
            return {"skills": skills, "files": files}

    @router.get("/library/skills/{sid}")
    async def history(sid: str):
        with ws.connect(path) as db:
            items = [dict(r) for r in db.execute("""SELECT name,version,instructions,created_at
                     FROM skill_versions WHERE skill_id=? ORDER BY version DESC""", (sid,))]
            if not items:
                raise HTTPException(404, "找不到這個 Skill。")
            return items

    def save_skill(data, sid=None):
        with ws.connect(path) as db:
            if sid:
                changed(db.execute("UPDATE skills SET name=?,version=version+1 WHERE id=? AND version=?",
                                   (data.name, sid, data.version)))
                version = data.version + 1
            else:
                sid, version = str(uuid4()), 1
                db.execute("INSERT INTO skills(id,name) VALUES(?,?)", (sid, data.name))
            db.execute("INSERT INTO skill_versions(skill_id,version,name,instructions) VALUES(?,?,?,?)",
                       (sid, version, data.name, data.instructions))
            return {"id": sid, "version": version}

    @router.post("/library/skills")
    async def create_skill(data: Skill):
        return save_skill(data)

    @router.post("/library/skills/{sid}")
    async def revise_skill(sid: str, data: EditSkill):
        return save_skill(data, sid)

    @router.post("/library/skills/{sid}/status")
    async def toggle(sid: str, data: Switch):
        with ws.connect(path) as db:
            changed(db.execute("UPDATE skills SET enabled=? WHERE id=? AND version=?",
                               (data.enabled, sid, data.version)))
            return {"enabled": data.enabled}

    @router.post("/library/files")
    async def create_file(data: Document):
        fid = str(uuid4())
        with ws.connect(path) as db:
            check_project(db, data.project)
            db.execute("INSERT INTO project_files(id,project,name,text) VALUES(?,?,?,?)",
                       (fid, data.project, data.name, data.text))
            return {"id": fid, "version": 1}

    @router.get("/library/files/{fid}")
    async def read_file(fid: str, project: str):
        with ws.connect(path) as db:
            check_project(db, project)
            return file_row(db, project, fid)

    @router.post("/library/files/{fid}")
    async def revise_file(fid: str, data: EditDocument):
        with ws.connect(path) as db:
            check_project(db, data.project)
            changed(db.execute("""UPDATE project_files SET name=?,text=?,updated_at=CURRENT_TIMESTAMP,
                               version=version+1 WHERE id=? AND project=? AND version=?""",
                               (data.name, data.text, fid, data.project, data.version)))
            return {"id": fid, "version": data.version + 1}

    @router.post("/library/files/{fid}/delete")
    async def delete_file(fid: str, data: RemoveDocument):
        with ws.connect(path) as db:
            check_project(db, data.project)
            changed(db.execute("DELETE FROM project_files WHERE id=? AND project=? AND version=?",
                               (fid, data.project, data.version)))
            return {"deleted": fid}

    @router.post("/library/templates/validate")
    async def validate(data: Template):
        return data

    @router.post("/library/templates/import")
    async def import_bot(data: Template):
        bot = ws.Bot(name=data.name, role=data.role, instructions=data.instructions)
        with ws.connect(path) as db:
            return ws.insert(db, bot.model_dump())
