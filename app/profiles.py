"""Bot Markdown is a managed projection of the same SQLite data used for inference."""
from contextlib import contextmanager, suppress
from hashlib import sha256
import json
from pathlib import Path
import re
from tempfile import NamedTemporaryFile
from uuid import uuid4

from fastapi import HTTPException
from pydantic import Field, ValidationError

from . import workspace as ws


class ProfileEdit(ws.Input):
    agent: str = Field(max_length=4000, pattern=r"^[^\x00]*$")
    memory: str = Field(max_length=100000, pattern=r"^[^\x00]*$")
    revision: str = Field(pattern=r"^[0-9a-f]{64}$")


def notes(db, bid):
    return db.execute("SELECT id,category,text FROM memories WHERE bot_id=? ORDER BY rowid", (bid,)).fetchall()


def markdown(rows):
    return "\n".join("- [" + r["category"] + "] " + r["text"].replace("\n", "\n  ") for r in rows)


def parse_notes(text):
    if not text:
        return []
    entries = []
    if not text.startswith("- ["):
        entries.append(["備註", text])
    else:
        for line in text.split("\n"):
            match = re.fullmatch(r"- \[(偏好|事實|規則|備註)\] (.*)", line)
            if match:
                entries.append(list(match.groups()))
            elif entries and (not line or line.startswith("  ")):
                entries[-1][1] += "\n" + line[2:]
            else:
                raise HTTPException(422, "每則請用「- [備註] 內容」格式，續行縮排兩格。")
    try:
        result = [ws.Memory(category=c, text=t) for c,t in entries]
    except ValidationError:
        raise HTTPException(422, "每則記憶需有 1 至 1,000 字。") from None
    if sum(len(m.text) for m in result) > 8000:
        raise HTTPException(422, "私人記憶合計最多 8,000 字。")
    return result


def profile(db, bid):
    bot = ws.find(db, bid)
    data = dict(agent=bot["instructions"], memory=markdown(notes(db,bid)))
    revision = sha256(json.dumps([bid, data]).encode()).hexdigest()
    return dict(data, revision=revision)


def save(db, bid, data):
    ws.editable(db, bid)
    current = profile(db, bid)
    if current["revision"] != data.revision:
        raise HTTPException(409, "Bot 指示或私人記憶已變更，請重新開啟檔案。")
    if current["agent"] != data.agent:
        db.execute("UPDATE bots SET instructions=? WHERE id=?", (data.agent, bid))
    if current["memory"] == data.memory:
        return
    existing = notes(db, bid)
    updated = parse_notes(data.memory)
    # Keep existing note identifiers, source and timestamps for unchanged rows.
    for index, item in enumerate(updated):
        if index >= len(existing):
            db.execute("INSERT INTO memories(id,bot_id,category,text) VALUES(?,?,?,?)",
                       (str(uuid4()),bid,item.category,item.text))
        else:
            row = existing[index]
            if (row["category"],row["text"]) != (item.category,item.text):
                db.execute("""UPDATE memories SET category=?,text=?,updated_at=CURRENT_TIMESTAMP
                           WHERE bot_id=? AND id=?""", (item.category,item.text,bid,row["id"]))
    db.executemany("DELETE FROM memories WHERE bot_id=? AND id=?",
                   [(bid,row["id"]) for row in existing[len(updated):]])


UUID_PATTERN = r"[a-f0-9]{8}-(?:[a-f0-9]{4}-){3}[a-f0-9]{12}"
IDENT = rf"(?:[a-f0-9]{{64}}|{UUID_PATTERN})"
MANAGED = re.compile(rf"{IDENT}/(?:AGENT|MEMORY)\.md|(?:global|projects/[a-f0-9]{{64}}|{IDENT})/skills/{IDENT}/SKILL\.md")


def component(value):
    # Current IDs are UUIDs. Legacy IDs, names and projects never become raw paths.
    if re.fullmatch(UUID_PATTERN, value):
        return value
    return sha256(value.encode()).hexdigest()


def directory(root, *parts):
    for name in ("agents", *parts):
        root = root / name
        if root.is_symlink() or root.is_junction():
            raise OSError("Unsafe Agent directory")
        root.mkdir(mode=0o700, exist_ok=True)
    return root


def skill_markdown(s):
    description = "> " + s["description"] + "\n" if s["description"] else ""
    return f'# {s["name"]} · v{s["version"]}\n{description}\n{s["instructions"]}\n'


def documents(db):
    for bot in db.execute("SELECT id,instructions FROM bots"):
        bid = component(bot["id"])
        yield bid+"/AGENT.md", bot["instructions"]
        yield bid+"/MEMORY.md", markdown(notes(db,bot["id"]))
    for s in db.execute("""SELECT s.*,v.description,v.instructions FROM skills s JOIN skill_versions v
                         ON s.id=v.skill_id AND s.version=v.version"""):
        if s["scope"] == "private":
            owner = component(s["bot_id"])
        elif s["scope"] == "project":
            owner = "projects/" + sha256(s["project"].encode()).hexdigest()
        else:
            owner = "global"
        yield owner+"/skills/"+component(s["id"])+"/SKILL.md", skill_markdown(s)


def replace(file, content):
    if file.is_symlink() or (file.exists() and not file.is_file()):
        raise OSError("Unsafe Agent file")
    if file.exists() and file.stat().st_size == len(content) and file.read_bytes() == content:
        return
    with NamedTemporaryFile(dir=file.parent, delete_on_close=False) as temp:
        temp.write(content)
        temp.close()
        Path(temp.name).replace(file)


def sync(db, root, refresh):
    # Keep only relative names and digests. On startup (including restore), rebuild
    # every missing file. Normal edits only write the documents that changed.
    index = directory(root) / ".managed"
    if index.is_symlink() or (index.exists() and not index.is_file()):
        raise OSError("Unsafe Agent index")
    previous = json.loads(index.read_text(encoding="utf-8")) if index.exists() else {}
    if not isinstance(previous,dict) or any(not MANAGED.fullmatch(key) for key in previous):
        raise OSError("Invalid Agent index")
    current = {}
    updates = {}
    for key, text in documents(db):
        content = text.encode()
        current[key] = sha256(content).hexdigest()
        if refresh or previous.get(key) != current[key]:
            updates[key] = content
    if not updates and previous == current:
        return
    # Track new paths first so a rollback or interrupted import can clean them.
    if current.keys() - previous.keys():
        replace(index, json.dumps(previous | current, sort_keys=True).encode())
    for key, content in updates.items():
        *parents, name = key.split("/")
        folder = directory(root, *parents)
        if name == "AGENT.md":
            directory(root, *parents, "workspace")
            directory(root, *parents, "skills")
        replace(folder / name, content)
    for key in previous.keys() - current.keys():
        *parents, name = key.split("/")
        folder = directory(root, *parents)
        (folder / name).unlink(missing_ok=True)
        if name == "SKILL.md":
            with suppress(OSError):
                folder.rmdir()
    replace(index, json.dumps(current, sort_keys=True).encode())


@contextmanager
def edit(path, *, initialize=False):
    with ws.connect(path) as db:
        db.execute("BEGIN IMMEDIATE")
        yield db
        try:
            sync(db, path.parent, initialize)
        except (OSError, ValueError):
            db.rollback()
            if not initialize:
                with suppress(OSError, ValueError):
                    sync(db, path.parent, True)
            raise HTTPException(409, "Agent 檔案同步失敗，請檢查 runtime/agents 的權限、磁碟及連結。") from None


def routes(router, path):
    @router.get("/bots/{bot_id}/profile")
    async def read(bot_id: str):
        with ws.connect(path) as db:
            return profile(db,bot_id)

    @router.post("/bots/{bot_id}/profile")
    async def update(bot_id: str, data: ProfileEdit):
        with edit(path) as db:
            save(db,bot_id,data)
            return profile(db,bot_id)
