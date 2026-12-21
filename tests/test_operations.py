"""Integration tests use local SQLite and mock model streams only."""
import asyncio
import json
import time
from uuid import uuid4

import pytest

from app import operations, tasks, workspace as ws
from app.subscription import Blocked, step_trace
from test_tasks import PLAN, draft, enable, get, post, start, wait


def team(c):
    bots = get(c, "bots")["bots"]
    return dict(primary=bots[0]["id"], project="", members=[b["id"] for b in bots[1:3]])


def schedule(c, due, **options):
    spec = dict(id=str(uuid4()), **team(c), goal="檢查每週進度")
    return post(c, "routines", draft=spec, due=due, **options)


def tick(c, due):
    c.portal.call(c.app.state.tick, due)


def test_two_parallel_workers_then_qa_and_independent_traces(web, monkeypatch):
    c, *_ = web
    enable(web)
    active, seen = set(), []
    path = "tasks/"+draft(c, parallel=True).json()["id"]
    gate = asyncio.Event()

    async def stream(body):
        data = json.loads(body["input"][0]["content"])
        name = data.get("assignment", "plan")
        step_trace.get()["request_id"] = name
        seen.append(name)
        if name in ("research-step", "engineer-step"):
            active.add(name)
            if len(active) == 2:
                gate.set()
            await asyncio.wait_for(gate.wait(), 1)
            assert not data["handoffs"]
            active.remove(name)
        if name == "qa-step":
            assert not active
            assert [h["result"] for h in data["handoffs"]] == ["research-step", "engineer-step"]
        yield {"delta": PLAN if name == "plan" else name}
        yield {"tokens": 3}

    monkeypatch.setattr(c.app.state.check, "stream", stream)
    assert start(c, path).is_success
    done = wait(c, path)
    assert done["status"] == "completed" and gate.is_set() and len(seen) == 5
    assert all(s["trace"]["request_id"] == s["goal"] for s in done["steps"][1:])
    assert sum(e["tokens"] or 0 for e in done["events"]) == 15


@pytest.mark.parametrize("code,expected", [(429, "BLOCKED_QUOTA"), (403, "BLOCKED_AUTH")])
def test_first_parallel_failure_keeps_original_reason(web, code, expected):
    c, provider, *_ = web
    enable(web)
    path = "tasks/" + draft(c, parallel=True).json()["id"]
    # The mock answers before the other worker has entered its preflight check.
    provider.replies = [PLAN, code]
    assert start(c, path).is_success
    task = wait(c, path)
    state = get(c, "bots")
    assert task["status"] == "blocked" and not state["enabled"] and not state["running"]
    assert state["status"] == expected
    assert state["reason"] == task["error"] == task["steps"][1]["error"]
    assert task["steps"][2]["error"] == state["reason"]
    assert start(c, path, 1).status_code == 403
    assert len(provider.calls) == 2


@pytest.mark.parametrize("quota", [True, False])
def test_parallel_stop_does_not_leave_a_peer_or_dispatch_qa(web, monkeypatch, quota):
    c, *_ = web
    enable(web)
    path = "tasks/"+draft(c, parallel=True).json()["id"]
    started, closed = [], []
    gate = asyncio.Event()

    async def stream(body):
        name = json.loads(body["input"][0]["content"]).get("assignment")
        if not name:
            yield {"delta": PLAN}
            return
        started.append(name)
        try:
            yield {"delta": name}
            if len(started) == 2:
                gate.set()
            await gate.wait()
            if quota and name == "research-step":
                raise Blocked("BLOCKED_QUOTA", "額度不足")
            await asyncio.sleep(20)
        finally:
            closed.append(name)

    monkeypatch.setattr(c.app.state.check, "stream", stream)
    assert start(c, path).is_success
    if not quota:
        wait(c, path, 2)
        assert "、" in get(c, "tasks")["tasks"][0]["worker"]
        assert post(c, path+"/cancel").is_success
    item = wait(c, path)
    assert item["status"] == ("blocked" if quota else "cancelled")
    assert len(started) == 2 and sorted(started) == sorted(closed)
    assert all(s["status"] != "running" for s in item["steps"])
    assert all(s["result"] == s["goal"] for s in item["steps"][1:3])
    assert not get(c, "bots")["running"]


def test_second_inflight_failure_does_not_replace_first_blocker(web, monkeypatch):
    c = web[0]
    enable(web)
    path = "tasks/" + draft(c, parallel=True).json()["id"]
    ready = asyncio.Event()

    async def stream(body):
        name = json.loads(body["input"][0]["content"]).get("assignment")
        if not name:
            yield {"delta": PLAN}
            return
        if name == "research-step":
            await ready.wait()
            raise Blocked("BLOCKED_AUTH", "second")
        ready.set()
        raise Blocked("BLOCKED_QUOTA", "first")

    monkeypatch.setattr(c.app.state.check, "stream", stream)
    assert start(c, path).is_success
    task = wait(c, path)
    state = get(c, "bots")
    assert {s["error"] for s in task["steps"][1:3]} == {"first", "second"}
    assert state["status"] == "BLOCKED_QUOTA" and not state["enabled"]
    assert task["error"] == state["reason"] == "first"


def test_room_selection_history_boundaries_and_duplicate_send(web):
    c, provider, *_ = web
    roster = team(c)
    a, b = roster["members"]
    room = "rooms/"+post(c, "rooms", name="進度", **roster).json()["id"]
    other = "rooms/"+post(c, "rooms", name="其他", **roster).json()["id"]
    msg = dict(model="example", text="first", id=str(uuid4()), members=[a,b])
    assert post(c, room+"/messages", **msg).status_code == 403
    enable(web)
    for bad in [[a,a], [roster["primary"]], ["unknown"], []]:
        assert post(c, room+"/messages", **(msg | {"members":bad})).status_code == 422
    assert post(c, "bots/"+b+"/memories", text="secret-private").is_success
    provider.replies = ["A-evidence", "B-evidence", "first-summary", "second", "second-summary", "third", "end"]
    assert post(c, room+"/messages", **msg).is_success
    assert wait(c, "tasks/"+msg["id"])["status"] == "completed"
    assert post(c, room+"/messages", **msg).status_code == 409
    assert b"A-evidence" in provider.calls[1].content and b"B-evidence" in provider.calls[2].content
    for target in [room,other]:
        result = post(c, target+"/messages", model="example", id=str(uuid4()), members=[b], text="next")
        assert wait(c, "tasks/"+result.json()["id"])["status"] == "completed"
    assert b"first-summary" in provider.calls[3].content
    assert b"first-summary" not in provider.calls[5].content
    assert len(provider.calls) == 7 and all(b"secret-private" not in r.content for r in provider.calls)
    rounds = get(c, room)["rounds"]
    assert [s["name"] for s in rounds[0]["replies"]] == ["Research", "Engineer", "Primary"]
    assert len(rounds) == 2 and len(get(c, "rooms")["rooms"]) == 2
    assert post(c, "bots/"+b, project="changed").is_success
    assert post(c, room+"/messages", **msg).status_code == 409


def test_schedule_pause_restart_coalescing_and_exactly_once(web, tmp_path):
    c, provider, *_ = web
    due = int(time.time())+120
    assert schedule(c, 1).status_code == 422
    assert schedule(c, due, automatic=True, model="example").status_code == 403
    result = schedule(c, due, repeat="daily")
    sid = result.json()["id"]
    assert post(c, "routines/"+sid, enabled=False).is_success
    tick(c, due)
    assert not get(c, "tasks")["tasks"]
    operations.initialize(tmp_path/"state.sqlite3")
    assert not get(c, "routines")["routines"][0]["enabled"]
    assert post(c, "routines/"+sid, enabled=True).is_success
    for _ in range(2):
        tick(c, due+2*86400)
    r = get(c, "routines")["routines"][0]
    assert r["due"] == due+3*86400 and len(r["runs"]) == 1
    assert len(get(c, "tasks")["tasks"]) == 1 and not provider.calls
    assert post(c, "bots/"+r["draft"]["members"][0], status="paused").is_success
    tick(c, r["due"])
    r = get(c, "routines")["routines"][0]
    assert not r["enabled"] and r["runs"][0]["task_id"] is None


def test_scheduled_run_requires_fresh_grant_and_idle_slot(web):
    c, provider, logout, *_ = web
    enable(web)
    due = int(time.time())+180
    def auto():
        return schedule(c, due, automatic=True, model="example").json()["id"]
    old = auto()
    logout("/logout")
    enable(web)
    current, busy = auto(), auto()
    provider.replies = ['{"steps":[{"bot":1,"goal":"task","depends_on":[]}]}', "ok", "summary"]
    tick(c, due)
    schedules = {r["id"]:r for r in get(c,"routines")["routines"]}
    first, second, third = [schedules[x]["runs"][0] for x in (old,current,busy)]
    assert wait(c, "tasks/"+second["task_id"])["status"] == "completed"
    assert first["status"] == third["status"] == "queued"
    tick(c, due+5)
    assert len(provider.calls) == 3 and not any(r["enabled"] for r in schedules.values())
    assert post(c, "routines/"+busy, enabled=True).status_code == 409


def test_overdue_auto_is_not_replayed(web):
    c, provider, *_ = web
    enable(web)
    due = int(time.time())+120
    assert schedule(c, due, automatic=True, repeat="weekly", model="example").is_success
    tick(c, due+70)
    assert get(c, "tasks")["tasks"][0]["status"] == "queued" and not provider.calls
    assert get(c, "routines")["routines"][0]["due"] == due+7*86400


def test_real_background_tick_queues_without_browser_or_model(web):
    c, provider, *_ = web
    assert schedule(c, int(time.time())+2).is_success
    time.sleep(4.3)
    row = get(c, "routines")["routines"][0]
    assert not row["enabled"] and row["runs"][0]["status"] == "queued" and not provider.calls


def test_old_task_schema_is_migrated_twice_without_data_loss(tmp_path):
    path = tmp_path/"old.sqlite3"
    ws.initialize(path)
    with ws.connect(path) as db:
        db.executescript("""
            CREATE TABLE tasks (id TEXT PRIMARY KEY, team TEXT, status TEXT, goal TEXT);
            INSERT INTO tasks VALUES('existing','[]','queued','legacy goal');
        """)
    tasks.initialize(path)
    tasks.initialize(path)
    with ws.connect(path) as db:
        old = tasks.find(db,"existing")
        assert old["goal"] == "legacy goal" and not old["parallel"] and old["resources"] == {}
