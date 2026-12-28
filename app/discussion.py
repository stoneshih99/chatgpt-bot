"""Room membership, opt-in context snapshots and bounded discussion plans."""
import json
import re

from fastapi import HTTPException

MAX_HISTORY = 12000


def info(row):
    if row is None:
        raise HTTPException(404, "找不到群組。")
    # Existing installations store just the roster in this JSON column.
    data = json.loads(row["team"])
    if isinstance(data, list):
        data = {"team": data, "revision": 0, "shared": [], "source_bot_id": ""}
    return dict(id=row["id"], name=row["name"], project=row["project"], **data)


def find(db, rid, revision=None):
    room = info(db.execute("SELECT * FROM rooms WHERE id=?", (rid,)).fetchone())
    if revision is not None and revision != room["revision"]:
        raise HTTPException(409, "群組成員或分享範圍已變更，請重新整理並發起新討論。")
    return room


def bounded(turns):
    """Newest six exchanges, keeping the most recent messages within the budget."""
    remaining, result = MAX_HISTORY, []
    for turn in reversed(turns[-6:]):
        messages = []
        for message in reversed(turn["messages"]):
            text = message["text"][:remaining]
            messages.append(dict(message, text=text))
            remaining -= len(text)
            if not remaining:
                break
        result.append(dict(id=turn["id"], messages=messages[::-1]))
        if not remaining:
            break
    return result[::-1]


def consent(turns, ids):
    if not ids:
        return []
    chosen = turns[-len(ids):]
    if [item["id"] for item in chosen] != ids:
        raise HTTPException(409, "可分享的紀錄已變更，請重新核對內容。")
    return bounded(chosen)


def private_history(db, bot, project, ids):
    if not ids:
        return []
    rows = db.execute("""SELECT id,prompt,reply FROM turns
        WHERE bot_id=? AND project=? AND status='completed' ORDER BY rowid DESC LIMIT ?""",
        (bot["id"], project, len(ids))).fetchall()
    return consent([dict(id=r["id"], messages=[
        dict(name="使用者", text=r["prompt"]), dict(name=bot["name"], text=r["reply"])
    ]) for r in reversed(rows)], ids)


def history(db, room):
    # Changing the roster creates a boundary for everyone. An old speaker cannot
    # forward an earlier version's private context to a newly invited member.
    rows = db.execute("""SELECT id,goal FROM tasks WHERE room_id=? AND status='completed'
        AND coalesce(json_extract(resources,'$.revision'),0)=? ORDER BY rowid DESC LIMIT 6""",
        (room["id"], room["revision"])).fetchall()
    turns = list(room["shared"])
    for row in reversed(rows):
        messages = [dict(name="使用者", text=row["goal"])]
        messages.extend(dict(r) for r in db.execute("""SELECT name,result AS text FROM task_steps
            WHERE task_id=? ORDER BY position""", (row["id"],)))
        turns.append(dict(id=row["id"], messages=messages))
    return bounded(turns)


def mentions(text, team):
    """Match whole names, including spaces, in order. Skip e-mail addresses."""
    names = sorted(team, key=lambda b: len(b["name"]), reverse=True)
    ids, offset = [], 0
    for match in re.finditer(r"(?<![a-zA-Z0-9._%+-])@", text):
        if match.start() < offset:
            continue
        for bot in names:
            end = match.end() + len(bot["name"])
            if text.startswith(bot["name"], match.end()) and (
                    end == len(text) or not (text[end].isalnum() or text[end] == "_")):
                if bot["id"] not in ids:
                    ids.append(bot["id"])
                offset = end
                break
        else:
            raise HTTPException(422, "找不到點名的成員，請使用完整 @名稱，後面接空格或標點。")
    return ids


def plan(db, room, data):
    host, *others = room["team"]
    if len(set(data.members)) != len(data.members) or not set(data.members) <= {b["id"] for b in others}:
        raise HTTPException(422, "請選擇群組內的成員。")
    addressed = mentions(data.text, room["team"])
    if not addressed and not data.members:
        raise HTTPException(422, "請選擇或點名發言成員。")
    members = [bid for bid in addressed if bid != host["id"]] if addressed else data.members
    cap = data.request_limit or len(members) * data.rounds + 1
    rounds = min(data.rounds, (cap - 1) // len(members)) if members else 1
    if not rounds:
        raise HTTPException(422, "請求上限不足以完成一輪發言與主持人彙整。")
    turns = history(db, room)
    if data.history_ids is not None and data.history_ids != [turn["id"] for turn in turns]:
        raise HTTPException(409, "討論紀錄已有更新，請重新整理並核對要帶入的紀錄。")
    resources = dict(revision=room["revision"], rounds=rounds, request_limit=cap,
                     history=[m for t in turns for m in t["messages"]])
    return members, resources


def handoff(db, source, data):
    if not source["room_id"] or source["status"] != "completed" or source["project"] != data.project:
        raise HTTPException(409, "只能轉交同專案已完成的討論。")
    room = find(db, source["room_id"], source["resources"].get("revision", 0))
    if data.bot_id not in {b["id"] for b in source["team"]}:
        raise HTTPException(409, "請指定本次討論的參與者。")
    summary = db.execute("""SELECT result FROM task_steps
        WHERE task_id=? AND kind='summary' AND status='completed'""", (source["id"],)).fetchone()
    if not summary or not summary["result"]:
        raise HTTPException(409, "討論尚未彙整完成。")
    return dict(room_id=room["id"], task_id=source["id"], summary=summary["result"][:MAX_HISTORY])
