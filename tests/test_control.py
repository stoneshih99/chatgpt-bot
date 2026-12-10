import asyncio
import time
from concurrent.futures import ThreadPoolExecutor
from threading import Event
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient

from app import actions
from app.main import ORIGIN, create_app
from test_tasks import PLAN, draft, enable, get, post, start, wait
from test_actions import decide, grant, history, request
from test_operations import schedule, team, tick


def await_active(c):
    for _ in range(200):
        if get(c, "bots")["running"]:
            return
        time.sleep(.01)
    pytest.fail("no active job")


def test_stop_is_persistent_and_resume_cannot_replay(web, tmp_path):
    c, provider, form, *_ = web
    enable(web)
    due = int(time.time())+100
    sid = schedule(c,due,automatic=True,model="example").json()["id"]
    room = post(c,"rooms",name="測試",**team(c)).json()["id"]
    queued = "tasks/"+draft(c).json()["id"]
    bot = team(c)["primary"]
    grant(c,bot)
    proposal = request(c,bot).json()
    assert c.post("/api/control/stop",headers={"Origin":ORIGIN}).status_code == 403
    assert post(c,"control/stop").json()["paused"] == 1
    assert post(c,"control/stop").json()["paused"] == 0
    assert get(c,"bots")["stopped"] and not c.app.state.check.scheduled_grants
    tick(c,due)
    assert len(get(c,"tasks")["tasks"]) == 1
    assert start(c,queued).status_code == 409
    assert post(c,"bots/"+bot+"/chat",turn_id=str(uuid4()),model="example",text="no").status_code == 409
    assert post(c,"rooms/"+room+"/messages",id=str(uuid4()),members=team(c)["members"],
                text="no",model="example").status_code == 409
    assert post(c,"enable",credits=True,purchase=True).status_code == 409
    assert form("/probe",model="example",credits="off",purchase="off").status_code == 409
    assert schedule(c,due).status_code == 409
    assert post(c,"routines/"+sid,enabled=True).status_code == 409
    assert decide(c,proposal).status_code == 409
    assert history(c)[0]["status"] == "revoked"
    with TestClient(create_app(tmp_path,httpx.MockTransport(provider)),base_url=ORIGIN) as after:
        assert get(after,"bots")["stopped"]
        assert post(after,"control/resume").is_success
        assert not get(after,"bots")["stopped"]
        assert not get(after,"routines")["routines"][0]["enabled"]
        assert get(after,queued)["status"]=="queued"
        assert decide(after,proposal).status_code == 409
    assert not provider.calls


def test_stop_joins_parallel_steps(web, monkeypatch):
    c = web[0]
    enable(web)
    path="tasks/"+draft(c,parallel=True).json()["id"]
    calls, exits = [], []

    async def stream(body):
        calls.append(body)
        if len(calls)==1:
            yield {"delta":PLAN}
            return
        try:
            yield {"delta":"in flight"}
            await asyncio.sleep(30)
        finally:
            exits.append(True)

    monkeypatch.setattr(c.app.state.check,"stream",stream)
    assert start(c,path).is_success
    wait(c,path,2)
    assert post(c,"control/stop").is_success
    assert len(exits)==2 and len(calls)==3
    assert not get(c,"bots")["running"]
    assert get(c,path)["status"] == "cancelled"
    assert post(c,"control/resume").is_success
    assert not get(c,"bots")["enabled"]
    assert start(c,path,1).status_code==403


@pytest.mark.parametrize("kind",["tool","probe","chat"])
def test_stop_cancels_every_entry_point(web,monkeypatch,kind):
    c, provider, form, *_=web
    enable(web)
    bot=team(c)["primary"]
    started=Event()

    async def slow(*args):
        started.set()
        await asyncio.sleep(30)

    async def slow_stream(body):
        yield {"delta":"partial"}
        await slow()

    if kind=="tool":
        monkeypatch.setattr(actions,"execute",slow)
        grant(c,bot)
        pending=request(c,bot).json()
        def send():
            return decide(c,pending)
    elif kind=="probe":
        monkeypatch.setattr(c.app.state.check,"probe",slow)
        def send():
            return form("/probe",model="example",credits="off",purchase="off")
    else:
        monkeypatch.setattr(c.app.state.check,"stream",slow_stream)
        def send():
            return post(c,"bots/"+bot+"/chat",turn_id=str(uuid4()),text="slow",model="example")
    with ThreadPoolExecutor(1) as pool:
        pending_response=pool.submit(send)
        assert started.wait(3)
        await_active(c)
        assert post(c,"control/stop").is_success
        assert pending_response.result(timeout=3).status_code in (200,303,409)
    assert not provider.calls and not get(c,"bots")["running"]
    if kind=="tool":
        assert history(c)[0]["status"]=="interrupted"
    if kind=="chat":
        assert get(c,"bots/"+bot)["turns"][0]["status"]=="cancelled"


def test_review_requires_bound_model_explicit_consent_and_live_authorization(web, monkeypatch, tmp_path):
    from app import codex_review, workspace as ws

    c, provider, *_ = web
    bot = team(c)["primary"]
    grant(c, bot, "codex_review")
    sent = []

    async def review(check, model, text):
        sent.append((model, text))
        return "check the return value"

    monkeypatch.setattr(codex_review, "review", review)
    monkeypatch.setattr(codex_review, "available", lambda: True)
    assert request(c, bot, "code()", "codex_review", model="example").status_code == 403
    enable(web)
    assert request(c, bot, "code()", "codex_review", model="unknown").status_code == 403
    assert request(c, bot, "code()", "json_format", model="example").status_code == 422
    tid = draft(c).json()["id"]
    row = request(c, bot, "code()", "codex_review", model="example", task_id=tid).json()
    assert decide(c, row).status_code == 403 and not sent
    c.app.state.check.enabled = False
    assert decide(c, row, plan_confirmed=True).status_code == 403 and not sent
    c.app.state.check.enabled = True
    assert decide(c, row, plan_confirmed=True).is_success
    assert history(c)[0]["result"] == "check the return value"
    assert "Codex" in get(c, "tasks/"+tid)["events"][0]["message"]
    assert decide(c, row, plan_confirmed=True).status_code == 409
    row = request(c, bot, "code()", "codex_review", model="example").json()
    with ws.connect(tmp_path/"state.sqlite3") as db:
        db.execute("UPDATE tool_requests SET model='different' WHERE id=?", (row["id"],))
    assert decide(c, row, plan_confirmed=True).status_code == 409
    assert sent == [("example","code()")] and not provider.calls
    monkeypatch.setattr(codex_review,"available",lambda:False)
    assert request(c, bot, "code()", "codex_review", model="example").status_code == 409


def test_review_cancellation_and_quota_block(web, monkeypatch):
    from app import codex_review
    from app.subscription import Blocked

    c, provider, *_ = web
    enable(web)
    bot = team(c)["primary"]
    grant(c, bot, "codex_review")
    exits = []

    async def review(check, model, text):
        if text == "quota":
            raise Blocked("BLOCKED_QUOTA", "額度受限")
        try:
            await asyncio.sleep(20)
        finally:
            exits.append(text)

    monkeypatch.setattr(codex_review, "review", review)
    monkeypatch.setattr(codex_review, "available", lambda:True)
    row = request(c, bot, "slow", "codex_review", model="example").json()
    assert decide(c, row, plan_confirmed=True).json()["status"] == "running"
    assert post(c, "bots/"+bot, project="moved").status_code == 409
    assert post(c, "control/stop").is_success
    assert exits == ["slow"] and history(c)[0]["status"] == "interrupted"
    assert post(c, "control/resume").is_success
    assert post(c, "enable",credits=True,purchase=True).is_success
    row = request(c, bot, "quota", "codex_review", model="example").json()
    assert decide(c, row, plan_confirmed=True).is_success
    assert history(c)[0]["status"] == "blocked"
    assert get(c,"bots")["status"] == "BLOCKED_QUOTA" and not get(c,"bots")["enabled"]
    assert not provider.calls
