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


def test_three_memory_layers_and_project_history(web):
    c, provider, _, _, login = web
    a, b, other, solo = [bot["id"] for bot in roster(c)]
    for bot, project in [(a, " 燈塔 "), (b, "燈塔"), (other, "港口"), (solo, "")]:
        assert change(c, "bots/"+bot, group_name="同組", project=project).is_success
    path = f"bots/{a}/memories"
    assert change(c, path, text="global-note", scope="global").is_success
    assert change(c, path, text="team-note", scope="project", project="燈塔").is_success
    assert change(c, path, text="personal-note").is_success
    login()
    enable(c)
    for bot in (a, b, other, solo):
        data = detail(c, bot)
        assert data["global_memories"][0]["text"] == "global-note"
        assert bool(data["project_memories"]) == (bot in (a, b))
        assert bool(data["memories"]) == (bot == a)
        assert chat(c, bot, "old-context" if bot == a else "hello").is_success
        request = provider.calls[-1].content.decode()
        assert "global-note" in request
        assert ("team-note" in request) == (bot in (a, b))
        assert ("personal-note" in request) == (bot == a)
        assert ("old-context" in request) == (bot == a)
    assert change(c, "bots/"+a, project="港口").is_success
    assert chat(c, a, "stale-tab", project="燈塔").status_code == 409
    assert len(provider.calls) == 4
    assert chat(c, a, "new-context", project="港口").is_success
    body = provider.calls[-1].content.decode()
    assert "old-context" not in body and "team-note" not in body
    assert "personal-note" in body and "global-note" in body
    assert change(c, "bots/"+a, project="燈塔").is_success
    assert chat(c, a, "return").is_success
    body = provider.calls[-1].content.decode()
    assert "old-context" in body and "new-context" not in body and "team-note" in body
    assert [t["project"] for t in detail(c, a)["turns"]] == ["燈塔", "港口", "燈塔"]


def test_shared_memory_permissions_and_lifecycle(web, tmp_path):
    c = web[0]
    solo, b, other, _ = [bot["id"] for bot in roster(c)]
    a = change(c, "bots", name="專案成員", project="一").json()["id"]
    assert change(c, "bots/"+b, project="一").is_success
    assert change(c, "bots/"+other, project="二").is_success
    team = dict(scope="project", project="一")
    path = f"bots/{a}/memories"
    assert change(c, path, scope="unknown", text="x").status_code == 422
    assert change(c, path, scope="global", text="x\x00y").status_code == 422
    assert change(c, "bots/"+a, project="x"*61).status_code == 422
    assert change(c, path, scope="global", project="一", text="x").status_code == 422
    assert change(c, f"bots/{solo}/memories", scope="project", text="x").status_code == 409
    assert change(c, f"bots/{other}/memories", **team, text="stale").status_code == 409
    mid = change(c, path, **team, text="team-1").json()["id"]
    gid = change(c, path, scope="global", text="shared").json()["id"]
    for bot, target in [(a, {}), (a, {"scope": "global"}), (other, {"scope":"project","project":"二"})]:
        url = f"bots/{bot}/memories/{mid}"
        assert change(c, url, **target, text="wrong").status_code == 404
        assert change(c, url+"/delete", **target).status_code == 404
    assert change(c, f"bots/{b}/memories/{mid}", **team, text="team-2").is_success
    assert detail(c, a)["project_memories"][0]["text"] == "team-2"
    copy = change(c, f"bots/{a}/copy").json()["id"]
    assert detail(c, copy)["bot"]["project"] == ""
    assert not detail(c, copy)["project_memories"]
    assert change(c, f"bots/{a}", status="archived").is_success
    assert change(c, f"bots/{a}/delete", confirm="專案成員").is_success
    assert change(c, "bots/"+b, project="").is_success
    with TestClient(create_app(tmp_path), base_url=ORIGIN) as other_client:
        assert "一" in other_client.get("/api/bots").json()["projects"]
        assert change(other_client, "bots/"+b, project="一").is_success
        assert detail(other_client, b)["project_memories"][0]["text"] == "team-2"
        assert change(other_client, f"bots/{b}/memories/{mid}/delete", **team).is_success
        assert change(other_client, f"bots/{solo}/memories/{gid}/delete", scope="global").is_success
        assert not detail(other_client, b)["global_memories"]
        assert not detail(other_client, b)["project_memories"]


def test_memory_limits_per_layer(web):
    c = web[0]
    a, b = [bot["id"] for bot in roster(c)[:2]]
    for bot in (a, b):
        assert change(c, "bots/"+bot, project="甲").is_success
    for target in [dict(scope="global"), dict(scope="project", project="甲")]:
        path = f"bots/{a}/memories"
        assert change(c, path, **target, text="a"*1001).status_code == 422
        for _ in range(8):
            result = change(c, path, **target, text="a"*1000)
            assert result.is_success
        mid = result.json()["id"]
        assert change(c, f"bots/{b}/memories", **target, text="a").status_code == 422
        assert change(c, path+"/"+mid, **target, text="new").is_success
    assert change(c, f"bots/{a}/memories", text="private").is_success


def test_legacy_private_memory_and_turn_migration(web, tmp_path):
    from app import actions
    from app.workspace import connect, initialize
    c = web[0]
    a, b = [bot["id"] for bot in roster(c)[:2]]
    path = tmp_path / "state.sqlite3"
    assert change(c, f"bots/{a}/memories", text="legacy").is_success
    with connect(path) as db:
        # The pre-project schema predates tool grants and their project-change trigger.
        db.execute("DROP TRIGGER tool_bot_changed")
        db.execute("DROP TABLE shared_memories")
        db.execute("ALTER TABLE bots DROP COLUMN project")
        db.execute("ALTER TABLE turns DROP COLUMN project")
        db.execute("INSERT INTO turns(id,bot_id,prompt,status,model) VALUES(?,?,?,'completed','example')",
                   (str(uuid4()), a, "kept"))
    for _ in range(2):
        initialize(path)
        actions.initialize(path)
    with connect(path) as db:
        db.execute("INSERT INTO tool_grants VALUES(?, 'mcp_stats')", (b,))
        db.execute("UPDATE bots SET project='new' WHERE id=?", (b,))
        assert db.execute("SELECT count(*) FROM tool_grants").fetchone()[0] == 0
    data = detail(c, a)
    assert data["bot"]["project"] == data["turns"][0]["project"] == ""
    assert data["turns"][0]["prompt"] == "kept"
    assert data["memories"][0]["text"] == "legacy"
    assert not data["project_memories"] and not data["global_memories"]
    assert not detail(c, b)["memories"]


def test_current_model_persists_and_does_not_enable_requests(web, tmp_path):
    c, provider, form, _, login = web
    def selection():
        return c.get("/api/bots").json()["current_model"]

    assert selection() == ""
    assert change(c, "model", model="example").status_code == 403
    login()
    assert selection() == "example"
    check = c.app.state.check
    check.models["second"] = "Second"
    assert c.post("/api/model", headers={"Origin": ORIGIN}, json={"model":"second"}).status_code == 403
    for invalid in ("hidden", "other", ""):
        assert change(c, "model", model=invalid).status_code == 422
    assert change(c, "model", model="second").is_success
    assert selection() == "second"
    assert not c.get("/api/bots").json()["enabled"]
    assert chat(c, roster(c)[0]["id"]).status_code == 403
    assert not provider.calls
    form("/logout")
    assert not selection()
    login()
    assert selection() == ""  # No implicit switch when the saved model is unavailable.
    enable(c)
    bot = roster(c)[0]["id"]
    assert change(c, f"bots/{bot}/chat", text="test", model="second", turn_id=str(uuid4())).status_code == 403
    assert not provider.calls and c.get("/api/usage").json()["used"] == 0
    form("/logout")
    with TestClient(create_app(tmp_path, httpx.MockTransport(provider)), base_url=ORIGIN) as restarted:
        import time
        session = restarted.app.state.check
        session.access, session.status, session.expires = "fixture", "READY", time.monotonic()+60
        session.models = {"example":"Example", "second":"Second"}
        assert restarted.get("/api/bots").json()["current_model"] == "second"
        assert change(restarted,"model",model="example").is_success
        assert restarted.get("/api/bots").json()["current_model"] == "example"
    assert not provider.calls


def test_current_model_and_per_request_override(web, monkeypatch):
    from test_tasks import draft, wait
    c, provider, _, _, login = web
    login()
    enable(c)
    check = c.app.state.check
    check.models["second"] = "Second"
    sent = []
    async def stream(body):
        sent.append(body["model"])
        if "members" in body["input"][0]["content"]:
            yield {"delta":'{"steps":[{"bot":1,"goal":"test","depends_on":[]}]}'}
        else:
            yield {"delta":"done"}
        yield {"tokens":3}
    monkeypatch.setattr(check, "stream", stream)
    assert change(c, "model", model="second").is_success
    state = c.get("/api/bots").json()
    bid = state["bots"][1]["id"]
    assert change(c, f"bots/{bid}/chat", text="hi", model=state["current_model"],
                  turn_id=str(uuid4())).is_success
    assert detail(c,bid)["turns"][0]["model"] == "second"
    tid = draft(c).json()["id"]
    assert change(c, f"tasks/{tid}/start", model="example", attempt=0).is_success
    assert wait(c, f"tasks/{tid}")["status"] == "completed"
    assert sent == ["second","example","example","example"]
    assert c.get("/api/bots").json()["current_model"] == "second"
    assert not provider.calls
