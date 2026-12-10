import time
from uuid import uuid4

from app import workspace as ws
from app.main import ORIGIN
from test_tasks import draft, enable, get, post, start, wait


def feed(c):
    return get(c, "notifications")


def test_task_result_single_and_bulk_read(web, tmp_path):
    c = web[0]
    assert feed(c)["unread"] == 0
    first = draft(c).json()["id"]
    second = draft(c).json()["id"]
    with ws.connect(tmp_path / "state.sqlite3") as db:
        db.execute("UPDATE tasks SET status='completed' WHERE id=?", (first,))
        db.execute("UPDATE tasks SET status='completed' WHERE id=?", (first,))
    snapshot = feed(c)
    assert snapshot["unread"] == get(c, "bots")["unread"] == 1
    item, = snapshot["notifications"]
    assert item["task_id"] == first and item["kind"] == "completed"
    with ws.connect(tmp_path / "state.sqlite3") as db:
        db.execute("UPDATE tasks SET status='failed',error='格式不符' WHERE id=?", (second,))
    assert post(c, "notifications/read", through=snapshot["through"]).is_success
    assert feed(c)["unread"] == 1
    new, old = feed(c)["notifications"]
    assert not new["read_at"] and old["read_at"] and new["kind"] == "failed"
    path = "notifications/" + str(new["id"]) + "/read"
    assert c.post("/api/" + path, headers={"Origin": ORIGIN}, json={}).status_code == 403
    assert post(c, path).is_success and post(c, path).is_success
    assert feed(c)["unread"] == 0
    assert post(c, "notifications/9999/read").status_code == 404
    assert post(c, "notifications/read", through=-1).status_code == 422


def test_actual_quota_and_blocked_task_without_chat_contents(web):
    c, provider, *_ = web
    enable(web)
    bot = get(c, "bots")["bots"][0]["id"]
    provider.replies = [429]
    assert post(c, "bots/" + bot + "/chat", text="private-message", turn_id=str(uuid4()), model="example").is_success
    result = feed(c)
    assert result["unread"] == 1 and "private-message" not in str(result)
    assert result["notifications"][0]["kind"] == "BLOCKED_QUOTA"
    assert result["notifications"][0]["bot_id"] == bot
    web[2]("/logout")
    enable(web)
    provider.replies = [401]
    path = "tasks/" + draft(c).json()["id"]
    assert start(c, path).is_success
    assert wait(c, path)["status"] == "blocked"
    assert feed(c)["unread"] == 2
    assert feed(c)["notifications"][0]["kind"] == "blocked"


def test_pending_clear_expiry_and_tool_failure(web, tmp_path):
    from app import notifications
    c = web[0]
    bot = get(c, "bots")["bots"][0]["id"]
    fields = dict(bot_id=bot, project="", tool="json_format")
    assert post(c, "actions/grant", **fields, enabled=True).is_success
    row = post(c, "actions", id=str(uuid4()), text="private-data", **fields).json()
    path = tmp_path / "state.sqlite3"
    notifications.initialize(path)
    notifications.initialize(path)
    data = feed(c)
    assert data["unread"] == 1 and "private-data" not in str(data)
    assert data["notifications"][0]["kind"] == "approval"
    assert post(c, "actions/" + row["id"] + "/decision", approve=True, digest=row["digest"]).is_success
    item, = feed(c)["notifications"]
    assert item["kind"] == "tool_failed" and item["request_id"] == row["id"]
    other = post(c, "actions", id=str(uuid4()), text="{}", **fields).json()
    assert feed(c)["unread"] == 2
    with ws.connect(path) as db:
        db.execute("UPDATE tool_requests SET expires_at=unixepoch()-1 WHERE id=?", (other["id"],))
    assert feed(c)["unread"] == 1 == get(c, "bots")["unread"]


def test_routine_exceptions_only(web):
    from test_operations import schedule, tick
    c = web[0]
    due = int(time.time()) + 120
    assert schedule(c, due).is_success
    tick(c, due)
    assert feed(c)["unread"] == 0
    sid = schedule(c, due+120).json()["id"]
    member = get(c, "bots")["bots"][1]["id"]
    assert post(c, "bots/" + member, status="paused").is_success
    tick(c, due+120)
    tick(c, due+120)
    item, = feed(c)["notifications"]
    assert item["kind"] == "routine" and item["routine_id"] == sid


def test_automatic_routine_fallback_and_read_state_survive_restart(web, tmp_path):
    from app import notifications
    from test_operations import schedule, tick
    c, provider, *_ = web
    enable(web)
    due = int(time.time()) + 120
    scheduled = schedule(c, due, automatic=True, model="example")
    assert scheduled.is_success
    web[2]("/logout")
    tick(c, due)
    item, = feed(c)["notifications"]
    assert item["kind"] == "routine" and "手動執行" in item["message"]
    assert post(c, "notifications/" + str(item["id"]) + "/read").is_success
    notifications.initialize(tmp_path / "state.sqlite3")
    assert feed(c)["unread"] == 0 and len(feed(c)["notifications"]) == 1
    assert not provider.calls


def test_tool_rejection_removes_notice_and_no_new_task_on_read(web):
    c, provider, *_ = web
    bot = get(c, "bots")["bots"][1]["id"]
    fields = dict(bot_id=bot, project="", tool="mcp_stats")
    assert post(c, "actions/grant", **fields, enabled=True).is_success
    row = post(c, "actions", id=str(uuid4()), text="文字統計", **fields).json()
    item, = feed(c)["notifications"]
    assert post(c, "notifications/" + str(item["id"]) + "/read").is_success
    assert get(c, "actions")["requests"][0]["status"] == "pending"
    assert post(c, "actions/" + row["id"] + "/decision", approve=False, digest=row["digest"]).is_success
    assert not feed(c)["notifications"] and not provider.requests
