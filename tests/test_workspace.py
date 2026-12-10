import json
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from app.main import ORIGIN, create_app


def change(c, path, **data):
    return c.post("/api/" + path, json=data, headers={
        "Origin": ORIGIN, "X-CSRF": c.app.state.check.csrf})


def roster(c):
    return c.get("/api/bots").json()["bots"]


def detail(c, bot):
    return c.get("/api/bots/" + bot).json()


def chat(c, bot, text="hi", **extra):
    return change(c, f"bots/{bot}/chat", text=text, model="example",
                  turn_id=str(uuid4()), **extra)


def enable(c):
    assert change(c, "enable", credits=True, purchase=True).status_code == 200


def test_seed_lifecycle_and_restart(web, tmp_path):
    c, p, _, _, login = web
    initial = roster(c)
    assert [b["name"] for b in initial] == ["Primary", "Research", "Engineer", "QA"]
    primary, research = [b["id"] for b in initial[:2]]
    assert change(c, "bots/"+primary, status="paused").status_code == 409
    assert change(c, "bots/"+research, is_primary=True).is_success
    assert change(c, "bots/"+primary, status="archived").is_success
    assert change(c, "bots/"+primary, status="active").is_success
    custom = change(c, "bots", name="筆記", role="編輯", instructions="用繁體中文").json()["id"]
    path = "bots/"+custom
    assert change(c, path, name="改名", group_name="專案", pinned=True).is_success
    assert change(c, path+"/memories", text="只屬於我", category="偏好").is_success
    login()
    enable(c)
    assert chat(c, custom, "private example").is_success
    copy = change(c, path+"/copy").json()["id"]
    assert not detail(c, copy)["memories"] and not detail(c, copy)["turns"]
    assert change(c, path, status="paused").is_success
    assert chat(c, custom).status_code == 409
    assert len(p.calls) == 1
    assert change(c, path, status="archived").is_success
    assert change(c, path+"/delete", confirm="wrong").status_code == 409
    with TestClient(create_app(tmp_path, httpx.MockTransport(p)), base_url=ORIGIN) as other:
        assert len(roster(other)) == 6
        assert [b["id"] for b in roster(other) if b["is_primary"]] == [research]
        state = detail(other, custom)
        assert state["bot"]["status"] == "archived"
        assert state["bot"]["name"] == "改名" and state["bot"]["pinned"]
        assert state["turns"][0]["reply"] == "example"
        assert state["memories"][0]["text"] == "只屬於我"
        assert chat(other, research).status_code == 403
        assert change(other, path, status="active").is_success
        assert change(other, path+"/delete", confirm="改名").status_code == 409
        change(other, path, status="archived")
        assert change(other, path+"/delete", confirm="改名").is_success
        assert other.get("/api/"+path).status_code == 404
        assert detail(other, copy)["bot"]["id"] == copy


def test_input_isolation_and_memory_controls(web):
    c, p, _, _, login = web
    a, b = [bot["id"] for bot in roster(c)[:2]]
    login()
    enable(c)
    m = change(c, f"bots/{a}/memories", category="事實", text="private-memory").json()["id"]
    assert change(c, f"bots/{b}/memories/{m}", text="bad", category="事實").status_code == 404
    assert change(c, f"bots/{b}/memories/{m}/delete").status_code == 404
    result = chat(c, a, "secret-history answer-a")
    events = [json.loads(line) for line in result.iter_lines()]
    assert events[0]["delta"] == "answer-a" and events[-1]["status"] == "completed"
    chat(c, b, "answer-b")
    chat(c, a, "again")
    requests = [r.content.decode() for r in p.calls]
    assert "private-memory" in requests[0] and "private-memory" in requests[2]
    assert "private-memory" not in requests[1] and "secret-history" not in requests[1]
    assert "secret-history" in requests[2] and "answer-b" not in requests[2]
    assert json.loads(requests[2])["input"][1]["role"] == "assistant"
    assert change(c, f"bots/{a}/memories/{m}", text="updated", category="偏好").is_success
    assert detail(c, a)["memories"][0]["text"] == "updated"
    assert change(c, f"bots/{a}/memories/{m}/delete").is_success
    assert not detail(c, a)["memories"]
    assert len(detail(c, a)["turns"]) == 2 and len(detail(c, b)["turns"]) == 1


def test_guards_idempotency_and_quota(web):
    c, p, post, _, login = web
    bot = roster(c)[0]["id"]
    assert change(c, "enable", credits=True, purchase=True).status_code == 403
    assert chat(c, bot).status_code == 403
    assert c.post("/api/bots", headers={"Origin":ORIGIN}, json={}).status_code == 403
    login()
    assert chat(c, bot).status_code == 403
    assert change(c, "enable", credits=False, purchase=True).status_code == 403
    enable(c)
    path = f"bots/{bot}/chat"
    turn = dict(model="example", text="hello", turn_id=str(uuid4()))
    assert change(c, path, **turn).is_success
    assert change(c, path, **turn).status_code == 409
    assert len(p.calls) == 1
    p.status = 429
    assert "BLOCKED_QUOTA" in chat(c, bot).text
    assert chat(c, bot).status_code == 403
    assert len(p.calls) == 2
    assert detail(c, bot)["turns"][-1]["status"] == "BLOCKED_QUOTA"
    post("/logout")
    assert not c.get("/api/bots").json()["enabled"]


@pytest.mark.parametrize("payload", [{"name":"  "}, {"name":"x"*81}, {"name":"Primary"},
                                     {"name":"test","status":"fake"},{"name":"test","tools":["shell"]}])
def test_reject_invalid_bot(web, payload):
    c = web[0]
    assert change(c, "bots", **payload).status_code in (409, 422)
    assert len(roster(c)) == 4


def test_recovery_skips_interrupted_turns(web, tmp_path):
    from app.workspace import connect, initialize
    c, provider, _, _, login = web
    bot = roster(c)[1]["id"]
    db_path = tmp_path / "state.sqlite3"
    with connect(db_path) as db:
        db.execute("INSERT INTO turns(id,bot_id,prompt,status,model) VALUES(?,?,?,'running','example')",
                   (str(uuid4()), bot, "unfinished-prompt"))
    initialize(db_path)
    assert detail(c, bot)["turns"][0]["status"] == "interrupted"
    assert not provider.calls
    login()
    enable(c)
    chat(c, bot)
    assert len(provider.calls) == 1 and b"unfinished-prompt" not in provider.calls[0].content


def test_stop_saves_partial_output_and_incomplete_turn_is_excluded(web, monkeypatch):
    import asyncio
    import threading
    from concurrent.futures import ThreadPoolExecutor
    c, p, _, _, login = web
    login()
    enable(c)
    bot = roster(c)[0]["id"]
    first_token = threading.Event()

    async def slow_stream(body):
        yield {"delta": "partial-answer"}
        first_token.set()
        await asyncio.sleep(10)

    with monkeypatch.context() as patch:
        patch.setattr(c.app.state.check, "stream", slow_stream)
        with ThreadPoolExecutor(max_workers=1) as executor:
            response = executor.submit(chat, c, bot, "unfinished-message")
            assert first_token.wait(3)
            tid = c.get("/api/bots").json()["running"]
            assert chat(c, bot).status_code == 409
            assert change(c, f"bots/{bot}", name="busy").status_code == 409
            assert change(c, f"turns/{tid}/stop").json()["stopping"]
            assert "cancelled" in response.result(timeout=3).text
    partial = detail(c, bot)["turns"][0]
    assert partial["status"] == "cancelled" and partial["reply"] == "partial-answer"
    chat(c, bot)
    assert len(p.calls) == 1
    assert b"partial-answer" not in p.calls[0].content
    assert b"unfinished-message" not in p.calls[0].content


def test_model_and_memory_limits(web):
    c, p, _, _, login = web
    bot = roster(c)[0]["id"]
    login()
    enable(c)
    for _ in range(8):
        assert change(c, f"bots/{bot}/memories", text="a"*1000).is_success
    assert change(c, f"bots/{bot}/memories", text="b").status_code == 422
    assert change(c, f"bots/{bot}/chat", text="ok", model="hidden", turn_id=str(uuid4())).status_code == 403
    assert chat(c, bot, " ").status_code == 422
    assert not p.calls


def test_workspace_routes_and_history_window(web):
    c, p, _, _, login = web
    assert "Bot 工作台" in c.get("/").text
    assert c.get("/static/workspace.js").status_code == 200
    assert "訂閱驗證" in c.get("/subscription").text
    bot = roster(c)[0]["id"]
    login()
    enable(c)
    for i in range(12):
        chat(c, bot, f"pair-{i}")
    body = json.loads(p.calls[-1].content)
    assert len(body["input"]) == 21
    assert body["input"][0]["content"] == "pair-1"
    assert len(detail(c, bot)["turns"]) == 12
    assert all(x["role"] in {"assistant", "user"} for x in body["input"])
    assert all("tools" not in json.loads(call.content) for call in p.calls)
