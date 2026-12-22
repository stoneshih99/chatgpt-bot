"""Portable, allowlisted Bot data. No database files, conversations, grants or jobs."""

import re
from typing import Literal
from uuid import uuid4

from fastapi import HTTPException
from pydantic import Field, StrictBool

from . import library, profiles
from . import workspace as ws


class Scope(ws.Input):
    # None includes future Bots. An explicit set is fixed for the life of this repository.
    bots: list[str] | None
    shared: StrictBool


class Settings(ws.Bot):
    pinned: StrictBool
    status: Literal["active", "paused", "archived"]
    preferred_model: str = Field(max_length=160, pattern=r"^[^\x00-\x1f]*$")


class Skill(library.Skill):
    enabled: StrictBool


def require(condition):
    if not condition:
        raise HTTPException(409, "同步資料格式、名稱、範圍或主助理狀態不符，已停止套用。")


def validate(doc, scope):
    require(set(doc) == {"bots", "shared", "primary", "model"})
    bots = doc["bots"]
    if scope.bots is not None:
        require(set(bots) <= set(scope.bots) and doc["primary"] == doc["model"] == "")
    else:
        require(bots[doc["primary"]]["settings"]["status"] == "active")
        require(isinstance(doc["model"], str) and len(doc["model"]) <= 160 and "\0" not in doc["model"])
    require(scope.shared or not doc["shared"])
    ids = set()

    def check_id(key):
        require(re.fullmatch(profiles.IDENT, key) and key not in ids)
        ids.add(key)

    def layer(data):
        require(isinstance(data["memory"], str) and "\0" not in data["memory"])
        require(
            profiles.markdown([m.model_dump() for m in profiles.parse_notes(data["memory"])])
            == data["memory"]
        )
        names = set()
        for sid, item in data["skills"].items():
            check_id(sid)
            skill = Skill.model_validate(item)
            require(skill.model_dump(include={"name", "description", "instructions", "enabled"}) == item)
            require(skill.name.lower() not in names)
            names.add(skill.name.lower())

    names = set()
    for bid, data in bots.items():
        check_id(bid)
        require(set(data) == {"settings", "agent", "memory", "skills"})
        cfg = Settings.model_validate(data["settings"])
        require(cfg.model_dump(exclude={"instructions"}) == data["settings"])
        require(cfg.name.lower() not in names and "\0" not in cfg.name + cfg.role + cfg.group_name)
        names.add(cfg.name.lower())
        require(isinstance(data["agent"], str) and len(data["agent"]) <= 4000 and "\0" not in data["agent"])
        layer(data)
    for project, data in doc["shared"].items():
        require(set(data) == {"memory", "skills"} and (data["memory"] or data["skills"]))
        require(project == project.strip() and re.fullmatch(r"[^\x00-\x1f]{0,60}", project))
        layer(data)


def empty():
    return {"bots": {}, "shared": {}, "primary": "", "model": ""}


def layer():
    return {"memory": "", "skills": {}}


def bindings(db, remote, base=None, previous=None):
    # UUIDs differ across installations. Match by name only for new entities
    # on both sides. A remote rename must never acquire another Bot's chats.
    base = base or empty()
    links = (
        {k: v.copy() for k, v in previous.items()} if previous else {"bots": {}, "skills": {}, "retired": []}
    )
    for key, data in remote["bots"].items():
        if key in links["bots"] or key in base["bots"] or key in links["retired"]:
            continue
        row = db.execute(
            "SELECT id FROM bots WHERE id=? OR name=? ORDER BY id=? DESC LIMIT 1",
            (key, data["settings"]["name"], key),
        ).fetchone()
        if row and row[0] not in base["bots"] and row[0] not in links["bots"].values():
            links["bots"][key] = row[0]
    for group in ("bots", "shared"):
        for owner, data in remote[group].items():
            bid, project = (links["bots"].get(owner, owner), "") if group == "bots" else (None, owner)
            known = base[group].get(owner, layer())["skills"]
            for sid, skill in data["skills"].items():
                if sid in known or sid in links["skills"]:
                    continue
                row = db.execute(
                    "SELECT id FROM skills WHERE bot_id IS ? AND project=? AND name=?",
                    (bid, project, skill["name"]),
                ).fetchone()
                if row and row[0] not in known and row[0] not in links["skills"].values():
                    links["skills"][sid] = row[0]
    return links


def read(db, scope, links):
    result = empty()
    bots = result["bots"]
    bot_ids = {v: k for k, v in links["bots"].items()}
    skill_ids = {v: k for k, v in links["skills"].items()}
    for row in db.execute("SELECT * FROM bots"):
        bid = row["id"]
        key = bot_ids.get(bid, profiles.component(bid))
        if (key in links["retired"] and row["status"] == "archived") or (
            scope.bots is not None and key not in scope.bots
        ):
            continue
        cfg = {k: row[k] for k in ("name", "project", "role", "group_name", "status", "preferred_model")}
        cfg["pinned"] = bool(row["pinned"])
        bots[key] = {
            "settings": cfg,
            "agent": row["instructions"],
            "memory": profiles.markdown(profiles.notes(db, bid)),
            "skills": {},
        }
        if scope.bots is None and row["is_primary"]:
            result["primary"] = key
    if scope.bots is None:
        row = db.execute("SELECT model FROM model_preference WHERE id=1").fetchone()
        result["model"] = row[0] if row else ""
    if scope.shared:
        for (project,) in db.execute("SELECT DISTINCT project FROM shared_memories"):
            notes = db.execute(
                "SELECT category,text FROM shared_memories WHERE project=? ORDER BY rowid", (project,)
            )
            result["shared"][project] = {"memory": profiles.markdown(notes), "skills": {}}
    for row in db.execute("""SELECT s.*,v.instructions,v.description FROM skills s
                         JOIN skill_versions v ON s.id=v.skill_id AND s.version=v.version"""):
        if row["scope"] == "private":
            owner = bot_ids.get(row["bot_id"], profiles.component(row["bot_id"]))
            if owner not in bots:
                continue
            group = bots[owner]
        elif scope.shared:
            group = result["shared"].setdefault(row["project"], layer())
        else:
            continue
        sid = skill_ids.get(row["id"], profiles.component(row["id"]))
        group["skills"][sid] = {
            "name": row["name"],
            "description": row["description"],
            "instructions": row["instructions"],
            "enabled": bool(row["enabled"]),
        }
    return result


def merge(base, local, remote, choices):
    """Three-way merge. Deletion vs modification must be decided as one whole unit."""
    conflicts = []

    def choose(label, old, here, there):
        if here == there or there == old:
            return here
        if here == old:
            return there
        index = len(conflicts)
        conflicts.append({"label": label, "local": here, "remote": there, "base": old})
        return there if choices.get(str(index)) == "remote" else here

    result = empty()
    for key, label in (("primary", "主助理"), ("model", "預設模型")):
        result[key] = choose(label, base[key], local[key], remote[key])
        if key == "primary" and conflicts:
            # Keep identities for the merge, but display the names on each host.
            for side, doc in (("base", base), ("local", local), ("remote", remote)):
                conflicts[-1][side] = doc["bots"][doc[key]]["settings"]["name"] if doc[key] else None
    for group in ("bots", "shared"):
        before, left, right = (d[group] for d in (base, local, remote))
        for owner in sorted(before.keys() | left.keys() | right.keys()):
            old, here, there = (d.get(owner) for d in (before, left, right))
            bot = group == "bots"
            label = (
                (here or there or old)["settings"]["name"] if bot else ("專案 " + owner if owner else "全域")
            )
            if bot and (here is None or there is None):
                data = choose(label, old, here, there)
            else:
                old, here, there = (d or layer() for d in (old, here, there))
                data = layer()
                fields = [("memory", "MEMORY.md")]
                if bot:
                    fields.extend([("settings", "設定"), ("agent", "AGENT.md")])
                for key, name in fields:
                    data[key] = choose(f"{label} · {name}", old.get(key), here[key], there[key])
                a, b, c = (d["skills"] for d in (old, here, there))
                for sid in sorted(a.keys() | b.keys() | c.keys()):
                    name = (b.get(sid) or c.get(sid) or a[sid])["name"]
                    skill = choose(f"{label} · Skill · {name}", a.get(sid), b.get(sid), c.get(sid))
                    if skill:
                        data["skills"][sid] = skill
            if data and (bot or data != layer()):
                result[group][owner] = data
    return result, conflicts


def update_layer(db, bid, project, before, after, links):
    if before["memory"] != after["memory"]:
        table, col, value = ("memories", "bot_id", bid) if bid else ("shared_memories", "project", project)
        rows = db.execute(
            f"SELECT id,category,text FROM {table} WHERE {col}=? ORDER BY rowid", (value,)
        ).fetchall()
        notes = profiles.parse_notes(after["memory"])
        for i, note in enumerate(notes):
            if i >= len(rows):
                db.execute(
                    f"INSERT INTO {table}(id,{col},category,text) VALUES(?,?,?,?)",
                    (str(uuid4()), value, note.category, note.text),
                )
            elif (rows[i]["category"], rows[i]["text"]) != (note.category, note.text):
                db.execute(
                    f"UPDATE {table} SET category=?,text=?,updated_at=CURRENT_TIMESTAMP WHERE id=?",
                    (note.category, note.text, rows[i]["id"]),
                )
        db.executemany(f"DELETE FROM {table} WHERE id=?", [(r["id"],) for r in rows[len(notes) :]])
    previous = before["skills"]
    for key in previous.keys() - after["skills"].keys():
        db.execute(
            "DELETE FROM skills WHERE id=? AND bot_id IS ? AND project=?",
            (links["skills"].get(key, key), bid, project),
        )
    for key, skill in after["skills"].items():
        old = previous.get(key)
        if old == skill:
            continue
        sid = links["skills"].get(key, key)
        content = ("name", "instructions", "description")
        revise = not old or any(old[k] != skill[k] for k in content)
        if old:
            db.execute(
                "UPDATE skills SET name=?, enabled=?,version=version+? WHERE id=?",
                (skill["name"], skill["enabled"], int(revise), sid),
            )
        else:
            scope = "private" if bid else "project" if project else "global"
            db.execute(
                "INSERT INTO skills(id,name,enabled,scope,bot_id,project) VALUES(?,?,?,?,?,?)",
                (sid, skill["name"], skill["enabled"], scope, bid, project),
            )
        if revise:
            db.execute(
                """INSERT INTO skill_versions(skill_id,version,name,instructions,description)
                       SELECT id,version,name,?,? FROM skills WHERE id=?""",
                (skill["instructions"], skill["description"], sid),
            )


def apply(db, scope, links, local, target):
    if local == target:
        return links
    bots = target["bots"]
    ids = links["bots"].copy()
    retired = set(links["retired"]) - local["bots"].keys()
    if scope.bots is None:
        db.execute("UPDATE bots SET is_primary=0 WHERE is_primary=1")
    for key in local["bots"].keys() - bots.keys():
        # Never remove a local Bot's chats, task references or private workspace.
        bid = ids.get(key, key)
        require(not ws.editable(db, bid)["is_primary"])
        db.execute("UPDATE bots SET status='archived' WHERE id=?", (bid,))
        retired.add(key)
    for key, item in bots.items():
        bid = ids.setdefault(key, key)
        old = local["bots"].get(key)
        if old == item:
            continue
        if key in retired:
            retired.remove(key)
            if db.execute("SELECT 1 FROM bots WHERE id=?", (bid,)).fetchone():
                old = read(db, Scope(bots=[key], shared=False), dict(links, retired=[]))["bots"][key]
        if old:
            ws.editable(db, bid)
        else:
            db.execute(
                "INSERT INTO bots(id,name,role,instructions) VALUES(?,?,?,?)",
                (bid, item["settings"]["name"], item["settings"]["role"], item["agent"]),
            )
        db.execute(
            """UPDATE bots SET name=:name,role=:role,preferred_model=:preferred_model,
                   group_name=:group_name,project=:project,pinned=:pinned,status=:status,
                   instructions=:agent WHERE id=:id""",
            dict(item["settings"], id=bid, agent=item["agent"]),
        )
        update_layer(db, bid, "", old or layer(), item, links)
    if scope.bots is None:
        db.execute("UPDATE bots SET is_primary=1 WHERE id=?", (ids[target["primary"]],))
        if local["model"] != target["model"]:
            db.execute("DELETE FROM model_preference")
            if target["model"]:
                db.execute("INSERT INTO model_preference VALUES(1,?)", (target["model"],))
    for project in local["shared"].keys() | target["shared"].keys():
        update_layer(
            db,
            None,
            project,
            local["shared"].get(project, layer()),
            target["shared"].get(project, layer()),
            links,
        )
    result = dict(links, bots=ids, retired=sorted(retired))
    require(read(db, scope, result) == target)
    return result
