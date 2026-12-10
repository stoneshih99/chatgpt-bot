from uuid import uuid4

import pytest

from app import workspace as ws
from app.main import ORIGIN


def post(c, path, **body):
    return c.post("/api/" + path, json=body, headers={"Origin": ORIGIN, "X-CSRF": c.app.state.check.csrf})


def bots(c):
    return [b["id"] for b in c.get("/api/bots").json()["bots"]]


def grant(c, bot, tool="mcp_stats", enabled=True):
    response = post(c, "actions/grant", bot_id=bot, tool=tool, enabled=enabled, project="")
    assert response.is_success, response.text


def request(c, bot, text="台北\n工作", tool="mcp_stats", **kwargs):
    return post(c, "actions", id=str(uuid4()), bot_id=bot, project="", tool=tool, text=text, **kwargs)


def decide(c, row, approve=True, **kwargs):
    return post(c, "actions/" + row["id"] + "/decision", digest=row["digest"], approve=approve, **kwargs)


def history(c):
    return c.get("/api/actions").json()["requests"]


def test_explicit_grant_frozen_input_and_once_only_mcp(web):
    c, provider, *_ = web
    bot, other, *_ = bots(c)
    assert request(c, bot).status_code == 403
    assert c.post("/api/actions/grant", headers={"Origin": ORIGIN}, json={}).status_code == 403
    grant(c, bot)
    assert request(c, other).status_code == 403
    assert request(c, bot, tool="json_format").status_code == 403
    assert request(c, bot, tool="unknown").status_code == 422
    assert request(c, bot, args=["unregistered"]).status_code == 422
    assert request(c, bot, text="  ").status_code == 422
    row = request(c, bot).json()
    assert row["status"] == "pending" and not row["result"]
    assert row["expires_at"] - row["created_at"] == 600
    assert decide(c, row, text="別的內容").status_code == 422
    assert decide(c, dict(row, digest="0" * 64)).status_code == 409
    assert history(c)[0]["status"] == "pending"
    result = decide(c, row).json()
    assert result["status"] == "completed" and "5 字元" in result["result"] and "2 行" in result["result"]
    assert decide(c, row).status_code == 409
    assert len(history(c)) == 1 and not provider.requests


def test_denial_expiry_and_revocation_never_execute(web, monkeypatch):
    from app import actions
    c = web[0]
    bot = bots(c)[0]
    grant(c, bot)
    monkeypatch.setattr(actions, "execute", lambda *_: pytest.fail("blocked request ran"))
    row = request(c, bot).json()
    assert decide(c, row, False).json()["status"] == "rejected"
    assert decide(c, row).status_code == 409
    row = request(c, bot).json()
    grant(c, bot, enabled=False)
    grant(c, bot)
    assert decide(c, row).status_code == 409
    assert history(c)[0]["status"] == "revoked"
    row = request(c, bot).json()
    monkeypatch.setattr(actions, "now", lambda: row["expires_at"])
    assert decide(c, row).status_code == 409
    assert history(c)[0]["status"] == "expired"


def test_task_binding_and_bot_change(web):
    c = web[0]
    primary, member, outsider, *_ = bots(c)
    tid = str(uuid4())
    assert post(c, "tasks", id=tid, primary=primary, project="", members=[member], goal="驗收").is_success
    grant(c, outsider)
    assert request(c, outsider, task_id=tid).status_code == 409
    grant(c, member)
    row = request(c, member, task_id=tid).json()
    assert row["task_id"] == tid
    assert post(c, "bots/" + member, project="新專案").is_success
    assert post(c, "bots/" + member, project="").is_success
    assert decide(c, row).status_code == 409
    assert request(c, member).status_code == 403


def test_fixed_external_tool_and_offline_handoff(web):
    c, provider, *_ = web
    bot = bots(c)[0]
    grant(c, bot, "json_format")
    good = request(c, bot, ' { "明天" : true } ', "json_format").json()
    assert decide(c, good).json()["result"] == '{"明天":true}'
    bad = request(c, bot, "broken-input", "json_format").json()
    failed = decide(c, bad).json()
    assert failed["status"] == "failed" and "broken-input" not in failed["error"]
    assert decide(c, bad).status_code == 409
    grant(c, bot, "codex_handoff")
    row = request(c, bot, "核對版本", "codex_handoff").json()
    output = decide(c, row).json()
    assert output["status"] == "completed" and "核對版本" in output["result"]
    assert "未執行" in output["result"] and not provider.requests


def test_mutation_and_interrupted_recovery(web, tmp_path):
    from app import actions
    c = web[0]
    bot = bots(c)[0]
    grant(c, bot)
    first, second = request(c, bot).json(), request(c, bot).json()
    path = tmp_path / "state.sqlite3"
    with ws.connect(path) as db:
        db.execute("UPDATE tool_requests SET text='changed' WHERE id=?", (first["id"],))
        db.execute("UPDATE tool_requests SET status='running' WHERE id=?", (second["id"],))
    assert decide(c, first).status_code == 409
    actions.initialize(path)
    actions.initialize(path)
    assert {row["status"] for row in history(c)} == {"interrupted", "blocked"}
    assert decide(c, second).status_code == 409


def test_codex_manual_result_attached_once_to_original_task(web):
    c, provider, *_ = web
    primary, member, *_ = bots(c)
    tid = str(uuid4())
    assert post(c, "tasks", id=tid, primary=primary, project="", members=[member], goal="手動交接").is_success
    grant(c, member, "codex_handoff")
    row = request(c, member, "核對說明", "codex_handoff", task_id=tid).json()
    target = "actions/" + row["id"] + "/report"
    assert post(c, target, text="提前回報").status_code == 409
    assert decide(c, row).json()["status"] == "completed"
    assert post(c, target, text="已人工確認").is_success
    assert post(c, target, text="再次回報").status_code == 409
    assert history(c)[0]["report"] == "已人工確認"
    task = c.get("/api/tasks/" + tid).json()
    assert task["status"] == "queued"
    assert sum("已人工確認" in e["message"] for e in task["events"]) == 1
    assert not provider.requests


def test_competing_approvals_and_unavailable_tool(web, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from app import actions
    c = web[0]
    bot = bots(c)[0]
    grant(c, bot)
    calls = []

    async def unavailable(row):
        calls.append(row["id"])
        raise OSError("private subprocess diagnostics")

    monkeypatch.setattr(actions, "execute", unavailable)
    row = request(c, bot).json()
    with ThreadPoolExecutor(max_workers=2) as pool:
        results = list(pool.map(lambda _: decide(c, row), range(2)))
    assert sorted(r.status_code for r in results) == [200, 409]
    outcome = history(c)[0]
    assert outcome["status"] == "failed" and "private subprocess" not in outcome["error"]
    assert calls == [row["id"]]


@pytest.mark.parametrize("version", ["2025-06-18", "2025-11-25"])
def test_standalone_stdio_only_exposes_text_stats(tmp_path, version):
    import json
    import subprocess
    import sys
    from pathlib import Path
    from app import actions

    commands = [
        {"id": 1, "method": "initialize", "params": {"protocolVersion": version, "capabilities": {},
                                                    "clientInfo": {"name": "test", "version": "1"}}},
        {"method": "notifications/initialized"},
        {"id": 2, "method": "tools/list"},
        {"id": 3, "method": "tools/call", "params": {"name": "text_stats", "arguments": {"text": "測試"}}},
        {"id": 4, "method": "tools/call", "params": {"name": "unregistered", "arguments": {"text": "test"}}},
    ]
    wire = "malformed\n[]\n" + "".join(json.dumps(dict(cmd, jsonrpc="2.0")) + "\n" for cmd in commands)
    result = subprocess.run([sys.executable, "-I", "-S", "-B", "-X", "utf8", str(Path(actions.__file__).resolve())],
                            cwd=tmp_path, input=wire, text=True, capture_output=True, timeout=5, check=True)
    malformed, invalid, hello, listed, stats, blocked = map(json.loads, result.stdout.splitlines())
    assert malformed["error"]["code"] == -32700 and invalid["error"]["code"] == -32600
    assert hello["result"]["protocolVersion"] == version
    assert [t["name"] for t in listed["result"]["tools"]] == ["text_stats"]
    assert "2 字元" in stats["result"]["content"][0]["text"]
    assert blocked["error"]["code"] == -32602
    assert not list(tmp_path.iterdir())
