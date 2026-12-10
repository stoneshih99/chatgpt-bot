"""No real subscription calls. Assert the number of requests at the mock transport."""
import asyncio
import json
import time
from uuid import uuid4

import pytest

from app import workspace as ws
from test_actions import decide, grant, history, request
from test_operations import schedule, team, tick
from test_tasks import PLAN, draft, enable, get, post, start, wait


def save(c, daily=0, per_task=0, bots=None):
    return post(c, "usage", daily=daily, per_task=per_task, bots=bots or {})


def chat(c, bot):
    r = post(c, "bots/"+bot+"/chat", model="example", text="local-test", turn_id=str(uuid4()))
    assert r.is_success
    return json.loads(r.text.splitlines()[-1])


def test_daily_limit_rollover_and_persistence(web, monkeypatch, tmp_path):
    c, p, form, *_ = web
    bid = team(c)["primary"]
    assert get(c, "usage")["daily"] == 0
    from app import limits
    monkeypatch.setattr(limits, "today", lambda: "2026-12-10")
    assert save(c, daily=1).is_success
    enable(web)
    assert chat(c, bid)["status"] == "completed"
    assert chat(c, bid)["status"] == "BLOCKED_LOCAL_LIMIT"
    assert get(c, "notifications")["notifications"][0]["kind"] == "BLOCKED_LOCAL_LIMIT"
    assert get(c, "bots")["enabled"]
    assert form("/probe", model="example", credits="off", purchase="off").status_code == 409
    assert len(p.calls) == 1
    limits.initialize(tmp_path/"state.sqlite3")
    view = get(c, "usage")
    assert view["daily"] == view["used"] == 1 and view["tokens"] == 8 and view["unknown"] == 0
    monkeypatch.setattr(limits, "today", lambda: "2026-12-11")
    assert get(c, "usage")["used"] == 0
    assert form("/probe", model="example", credits="off", purchase="off").status_code == 303
    assert chat(c, bid)["status"] == "BLOCKED_LOCAL_LIMIT"
    assert len(p.calls) == 2 and get(c, "usage")["tokens"] == 8


@pytest.mark.parametrize("value", [True, -1, "3", 2.5, 10**12, None])
def test_invalid_limits_are_atomic(web, value):
    c = web[0]
    bid = team(c)["primary"]
    assert save(c, daily=4).is_success
    assert save(c, daily=value).status_code == 422
    assert save(c, per_task=value).status_code == 422
    assert save(c, bots={bid:value}).status_code == 422
    assert save(c, bots={"missing":3}).status_code == 404
    assert get(c, "usage")["daily"] == 4


def test_bot_limit_failure_and_deletion_do_not_refund(web):
    c, p, *_ = web
    enable(web)
    a, b = team(c)["members"]
    assert save(c, daily=2, bots={a:1}).is_success
    p.replies = [500, "second"]
    assert chat(c,a)["status"] == "BLOCKED_ENVIRONMENT"
    assert chat(c,a)["status"] == "BLOCKED_LOCAL_LIMIT"
    assert chat(c,b)["status"] == "completed"
    assert post(c, "bots/"+a, status="archived").is_success
    assert post(c, "bots/"+a+"/delete", confirm="Research").is_success
    assert chat(c,b)["status"] == "BLOCKED_LOCAL_LIMIT"
    view = get(c, "usage")
    assert view["used"] == len(p.calls) == 2 and view["unknown"] == 1
    assert a not in view["bots"] and view["bots"][b]["used"] == 1


def test_parallel_batch_and_resume_cannot_exceed_task_budget(web):
    c, p, *_ = web
    enable(web)
    path = "tasks/"+draft(c, parallel=True).json()["id"]
    p.replies = [PLAN, "a", "b", "qa", "summary"]
    assert save(c, per_task=2).is_success
    assert start(c, path).is_success
    task = wait(c, path)
    assert task["status"] == "blocked" and len(p.calls) == 1
    assert task["requests"] == 1 and get(c, "bots")["enabled"]
    assert save(c, per_task=4).is_success
    assert start(c, path, 1).is_success
    assert wait(c, path)["status"] == "blocked" and len(p.calls) == 4
    assert start(c, path, 2).is_success
    assert wait(c, path)["status"] == "blocked" and len(p.calls) == 4
    assert save(c, per_task=5).is_success
    assert start(c, path, 3).is_success
    assert wait(c, path)["status"] == "completed" and len(p.calls) == 5
    assert get(c,"usage")["tokens"] == 40


def test_room_schedule_and_approved_review_obey_limit(web, monkeypatch):
    from app import codex_review
    c, p, *_ = web
    enable(web)
    bot = team(c)["primary"]
    assert save(c, daily=1).is_success
    assert chat(c, bot)["status"] == "completed"
    room = post(c, "rooms", name="進度", **team(c)).json()["id"]
    mid = str(uuid4())
    assert post(c, f"rooms/{room}/messages", id=mid, text="hi", members=team(c)["members"],
                model="example").is_success
    assert wait(c, "tasks/"+mid)["status"] == "blocked"
    due = int(time.time())+100
    assert schedule(c, due, automatic=True, model="example").is_success
    tick(c, due)
    path = "tasks/"+get(c, "routines")["routines"][0]["runs"][0]["task_id"]
    assert wait(c, path)["status"] == "blocked"
    monkeypatch.setattr(codex_review, "available", lambda: True)
    monkeypatch.setattr(codex_review, "review", lambda *_: pytest.fail("over limit"))
    grant(c, bot, "codex_review")
    row = request(c, bot, "code()", "codex_review", model="example").json()
    assert decide(c, row, plan_confirmed=True).is_success
    assert history(c)[0]["status"] == "blocked" and len(p.calls) == 1
    assert get(c, "usage")["used"] == 1


def test_pause_checkpoint_and_explicit_resume(web, tmp_path, monkeypatch):
    c, p, *_ = web
    enable(web)
    tid = draft(c).json()["id"]
    path = "tasks/"+tid
    assert post(c, path+"/pause", attempt=0).status_code == 409
    async def slow(body):
        assignment = json.loads(body["input"][0]["content"]).get("assignment")
        yield {"delta": PLAN if not assignment else "saved" if assignment=="research-step" else "partial"}
        if assignment == "engineer-step":
            await asyncio.sleep(30)
        yield {"tokens": 1}
    with monkeypatch.context() as m:
        m.setattr(c.app.state.check, "stream", slow)
        assert start(c,path).is_success
        wait(c,path,2)
        with ws.connect(tmp_path/"state.sqlite3") as db:
            assert db.execute("SELECT result FROM task_steps WHERE position=2").fetchone()[0] == "partial"
        assert post(c,path+"/pause",attempt=0).status_code == 409
        assert post(c,path+"/pause",attempt=1).is_success
        assert wait(c,path)["status"] == "interrupted"
    p.replies = ["replacement", "qa", "report"]
    assert start(c,path,1).is_success
    task = wait(c,path)
    assert task["status"] == "completed" and len(p.calls) == 3
    assert task["steps"][1]["result"] == "saved" and task["steps"][2]["result"] == "replacement"
    assert task["fragments"][0]["result"] == "partial"
    assert all(b"partial" not in req.content for req in p.calls)
    assert task["requests"] == 6


def test_process_death_preserves_only_durable_work(web, tmp_path):
    """Crash after the first delta. No lifespan cleanup, no HTTP, no real account."""
    import subprocess
    import sys
    import httpx
    from fastapi.testclient import TestClient
    from app.main import ORIGIN, create_app
    c, p, *_ = web
    tid = draft(c).json()["id"]
    child = '''
import asyncio, json, os, sys
from pathlib import Path
from types import SimpleNamespace
from app import tasks, workspace as ws

path, tid, plan = Path(sys.argv[1]), sys.argv[2], sys.argv[3]
async def stream(body):
    name = json.loads(body["input"][0]["content"]).get("assignment")
    yield {"delta": plan if not name else "kept" if name=="research-step" else "fragment"}
    if name=="engineer-step":
        os._exit(23)
    yield {"tokens": 8}
with ws.connect(path) as db:
    tasks.begin(db,tid,tasks.Start(model="example",attempt=0))
check = SimpleNamespace(stopped=False, enabled=True, models={"example":"Example"}, stream=stream)
asyncio.run(tasks.execute(path,tid,check,lambda:True,asyncio.Lock(),{}))
'''
    proc = subprocess.run([sys.executable, "-c", child, str(tmp_path/"state.sqlite3"), tid, PLAN],
                          timeout=15, check=False)
    assert proc.returncode == 23
    path = "tasks/"+tid
    for _ in range(2):
        with TestClient(create_app(tmp_path,httpx.MockTransport(p)),base_url=ORIGIN) as reboot:
            task = get(reboot,path)
            assert task["status"] == task["steps"][2]["status"] == "interrupted"
            assert task["steps"][2]["result"] == "fragment"
            assert task["steps"][1]["result"] == "kept" and task["requests"] == 3
            assert get(reboot, "usage")["unknown"] == 1
            assert start(reboot,path,1).status_code == 403
    assert not p.calls
    enable(web)
    p.replies = ["new", "qa", "summary"]
    assert start(c,path,1).is_success
    assert wait(c,path)["status"] == "completed"
    assert len(p.calls) == 3 and b"kept" in p.calls[1].content and b"fragment" not in p.calls[1].content


def test_peer_cap_rolls_back_whole_parallel_batch(web):
    c,p,*_ = web
    enable(web)
    first,second = team(c)["members"]
    assert save(c, bots={second:1}).is_success
    assert chat(c,second)["status"] == "completed"
    path = "tasks/"+draft(c,parallel=True).json()["id"]
    p.replies = [PLAN]
    assert start(c,path).is_success
    task = wait(c,path)
    assert task["status"] == "blocked" and "Engineer" in task["error"]
    assert task["requests"] == 1 and len(p.calls) == 2
    assert get(c,"usage")["bots"][first]["used"] == 0
    assert all(s["status"] == "blocked" for s in task["steps"][1:3])


def test_competing_reservations_cannot_spend_last_slot_twice(web,tmp_path):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Barrier
    from app import limits
    from app.subscription import Blocked
    c = web[0]
    assert save(c,daily=1).is_success
    ready = Barrier(2)
    def reserve_one(bid):
        ready.wait(timeout=5)
        try:
            limits.reserve(tmp_path/"state.sqlite3",[bid])
            return "ok"
        except Blocked as exc:
            return exc.status
    with ThreadPoolExecutor(max_workers=2) as pool:
        assert sorted(pool.map(reserve_one,team(c)["members"])) == ["BLOCKED_LOCAL_LIMIT","ok"]
    assert get(c,"usage")["used"] == 1


def test_chat_checkpoint_is_written_before_stream_finishes(web,tmp_path,monkeypatch):
    c,p,*_ = web
    enable(web)
    bid = team(c)["primary"]
    observed = []
    async def stream(body):
        yield {"delta":"first"}
        with ws.connect(tmp_path/"state.sqlite3") as db:
            observed.append(tuple(db.execute("SELECT status,reply FROM turns").fetchone()))
        yield {"delta":" second"}
        yield {"tokens":7}
    monkeypatch.setattr(c.app.state.check,"stream",stream)
    assert chat(c,bid)["status"] == "completed"
    assert observed == [("running","first")]
    assert get(c,"bots/"+bid)["turns"][0]["reply"] == "first second"
    assert get(c,"usage")["tokens"] == 7 and not p.calls
