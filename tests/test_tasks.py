import asyncio
import json
import time
from uuid import uuid4

import pytest

from app import workspace as ws
from app.main import ORIGIN


def post(c, path, **data):
    return c.post("/api/"+path, json=data, headers={"Origin": ORIGIN, "X-CSRF": c.app.state.check.csrf})


def get(c, path):
    response = c.get("/api/"+path)
    assert response.is_success, response.text
    return response.json()


def draft(c, **changes):
    bots = get(c, "bots")["bots"]
    data = dict(id=str(uuid4()), primary=bots[0]["id"], project="", goal="設計測試方案",
                members=[b["id"] for b in bots[1:]], criteria="列出風險", priority="high")
    return post(c, "tasks", **(data | changes))


def enable(web):
    web[-1]()
    assert post(web[0], "enable", credits=True, purchase=True).is_success


def start(c, path, attempt=0):
    return post(c, path+"/start", model="example", attempt=attempt)


def wait(c, path, target=None):
    end = time.monotonic()+4
    while time.monotonic()<end:
        task = get(c, path)
        if (target and any(s["status"] == "running" and s["position"] == target for s in task["steps"])
                or not target and task["status"] != "running"):
            return task
        time.sleep(0.01)
    pytest.fail("Task did not reach expected state")


PLAN = json.dumps({"steps": [
    {"bot": 1, "goal": "research-step", "depends_on": []},
    {"bot": 2, "goal": "engineer-step", "depends_on": []},
    {"bot": 3, "goal": "qa-step", "depends_on": [1, 2]}]})


def test_primary_dispatch_handoffs_and_activity(web):
    c, provider, *_ = web
    bots = get(c, "bots")["bots"]
    for b in bots:
        assert post(c, "bots/"+b["id"], project="甲").is_success
        assert post(c, "bots/"+b["id"]+"/memories", text="private-note").is_success
    owner = "bots/"+bots[0]["id"]
    assert post(c, owner+"/memories", scope="project", project="甲", text="team-note").is_success
    assert post(c, owner+"/memories", scope="global", text="shared-note").is_success
    result = draft(c, project="甲")
    assert result.is_success
    path = "tasks/"+result.json()["id"]
    assert get(c, path)["status"] == "queued"
    assert start(c, path).status_code == 403 and not provider.calls
    enable(web)
    assert post(c, owner+"/chat", text="hidden-chat", model="example", turn_id=str(uuid4())).is_success
    provider.replies = [PLAN, "evidence-a", "evidence-b", "checked", "report"]
    assert start(c, path).is_success
    task = wait(c, path)
    assert task["status"] == "completed" and task["attempt"] == 1
    assert [s["name"] for s in task["steps"]] == ["Primary","Research","Engineer","QA","Primary"]
    assert task["steps"][-1]["result"] == "report"
    assert task["steps"][3]["depends_on"] == [1, 2]
    assert all(s["tokens"] == 8 and s["trace"]["request_id"] == "req_demo" for s in task["steps"])
    calls = [r.content.decode() for r in provider.calls[1:]]
    assert len(calls) == 5
    assert all("private-note" not in r and "hidden-chat" not in r for r in calls)
    assert all("team-note" in r and "shared-note" in r for r in calls)
    assert "evidence-a" not in calls[2] and "research-step" not in calls[2]
    assert "evidence-a" in calls[3] and "evidence-b" in calls[3] and "checked" in calls[4]
    assert len(get(c, owner)["turns"]) == 1
    assert all(not get(c,"bots/"+b["id"])["turns"] for b in bots[1:])
    assert start(c,path,1).status_code == 409
    assert post(c,path+"/cancel").status_code == 409
    assert len(provider.calls) == 6
    assert get(c,"tasks")["tasks"][0]["status"] == "completed"
    activity = get(c, "activity")["events"]
    assert activity[0]["task_id"] == task["id"] and activity[0]["status"] == "completed"
    assert any(e["kind"]=="chat" for e in activity)
    assert sum(e["tokens"] or 0 for e in task["events"]) == 40
    assert "private-note" not in json.dumps(activity)


def test_team_validation_and_queued_cancel(web):
    c,p,*_ = web
    a,b,d,e = [x["id"] for x in get(c,"bots")["bots"]]
    assert draft(c,primary=b,members=[d]).status_code == 409
    assert draft(c,project="舊專案").status_code == 409
    for ids in ([],[a],[b,b],[b,d,e,a],["unknown"]):
        assert draft(c,members=ids).status_code in (404,409,422)
    for x in [dict(goal=" "),dict(priority="urgent"),dict(tools=["run"])]:
        assert draft(c,**x).status_code == 422
    tid = str(uuid4())
    assert draft(c,id=tid,members=[b]).is_success
    assert draft(c,id=tid,members=[b]).status_code == 409
    path = "tasks/"+tid
    enable(web)
    assert post(c,"bots/"+b,project="另案").is_success
    assert draft(c,members=[b]).status_code == 409
    assert start(c,path).status_code == 409
    assert post(c,"bots/"+d,status="paused").is_success
    assert draft(c,members=[d]).status_code == 409
    assert post(c,path+"/cancel").is_success
    assert get(c,path)["status"] == "cancelled"
    assert start(c,path).status_code == 409
    assert not p.calls


@pytest.mark.parametrize("plan", ["bad", '{"steps":[]}', PLAN.replace('"bot": 1','"bot": 4'),
                                  PLAN.replace('"bot": 1','"bot": 2'), PLAN.replace('[1, 2]', '[3]')])
def test_invalid_plan_stops_before_delegation(web, plan):
    c,p,*_ = web
    enable(web)
    path = "tasks/"+draft(c).json()["id"]
    p.replies = [plan]
    assert start(c,path).is_success
    task = wait(c,path)
    assert task["status"] == "failed" and task["error"]
    assert len(p.calls)==1 and len(task["steps"])==1


def test_quota_and_manual_resume_do_not_repeat_finished_work(web):
    c,p,*_ = web
    enable(web)
    path = "tasks/"+draft(c).json()["id"]
    p.replies = [PLAN,"done-once",429]
    assert start(c,path).is_success
    task = wait(c,path)
    assert task["status"] == "blocked" and "額度" in task["error"]
    assert len(p.calls) == 3 and not get(c,"bots")["enabled"]
    assert start(c,path,1).status_code == 403
    web[2]("/logout")
    enable(web)
    assert start(c,path,0).status_code == 409
    p.replies = ["engineer-result","review","summary"]
    assert start(c,path,1).is_success
    task = wait(c,path)
    assert task["status"] == "completed" and task["attempt"] == 2
    assert len(p.calls)==6 and "done-once" in p.calls[-1].content.decode()
    assert any(e["status"]=="blocked" for e in task["events"])


def test_running_task_exclusion_and_cancel(web, monkeypatch):
    c,p,*_ = web
    enable(web)
    path = "tasks/"+draft(c).json()["id"]
    a,b,*_ = [x["id"] for x in get(c,"bots")["bots"]]
    requests = []

    async def stream(body):
        requests.append(body)
        if len(requests)==1:
            yield {"delta": PLAN}
            yield {"tokens": 4}
        else:
            yield {"delta":"partial"}
            await asyncio.sleep(10)

    monkeypatch.setattr(c.app.state.check,"stream",stream)
    assert start(c,path).is_success
    wait(c,path,1)
    assert start(c,path).status_code == 409
    assert post(c,"bots/"+a+"/chat",text="hi",model="example",turn_id=str(uuid4())).status_code==409
    assert post(c,"bots/"+b,status="paused").status_code==409
    assert post(c,"bots/"+b,is_primary=True).status_code==409
    assert post(c,path+"/cancel").is_success
    task = wait(c,path)
    assert task["status"]=="cancelled" and task["steps"][1]["result"]=="partial"
    assert all(s["status"]=="cancelled" for s in task["steps"][1:])
    assert len(requests)==2 and not get(c,"bots")["running"]


def test_restart_interruption_does_not_resend(web,tmp_path):
    from app.tasks import initialize
    c,p,*_ = web
    tid=draft(c).json()["id"]
    path=tmp_path/"state.sqlite3"
    with ws.connect(path) as db:
        db.execute("UPDATE tasks SET status='running', attempt=1 WHERE id=?", (tid,))
        db.execute("UPDATE task_steps SET status='running' WHERE task_id=?", (tid,))
    initialize(path)
    initialize(path)
    task=get(c,"tasks/"+tid)
    assert task["status"]=="interrupted" and task["steps"][0]["status"]=="interrupted"
    assert len([e for e in task["events"] if e["status"]=="interrupted"])==1
    assert not p.calls


def test_primary_selects_subset_and_keeps_other_projects_out(web):
    c, p, *_ = web
    a, b, d, e = [x["id"] for x in get(c, "bots")["bots"]]
    assert post(c, "bots/"+e, project="其他專案").is_success
    assert post(c, "bots/"+e+"/memories", project="其他專案", scope="project", text="other-project").is_success
    enable(web)
    path = "tasks/"+draft(c, members=[b,d]).json()["id"]
    p.replies = ['```json\n{"steps":[{"bot":2,"goal":"design","depends_on":[]}]}\n```', "design", "final"]
    assert post(c, path+"/start", model="other", attempt=0).status_code == 403
    assert start(c, path).is_success
    task = wait(c, path)
    assert task["status"] == "completed"
    assert [s["bot_id"] for s in task["steps"]] == [a,d,a]
    assert len(p.calls) == 3 and all(b"other-project" not in r.content for r in p.calls)
    assert post(c, "bots/"+d, status="archived").is_success
    assert post(c, "bots/"+d+"/delete", confirm="Engineer").is_success
    assert get(c,path)["steps"][1]["result"] == "design"


def test_expiry_between_steps_preserves_work(web, monkeypatch):
    c, p, *_ = web
    enable(web)
    path = "tasks/"+draft(c).json()["id"]
    calls = []

    async def stream(body):
        calls.append(body)
        yield {"delta":PLAN}
        yield {"tokens":9}
        c.app.state.check.expires = 0

    monkeypatch.setattr(c.app.state.check,"stream",stream)
    assert start(c,path).is_success
    task = wait(c,path)
    assert task["status"]=="blocked" and task["steps"][0]["status"]=="completed"
    assert task["steps"][1]["status"]=="blocked"
    assert len(calls)==1 and not get(c,"bots")["enabled"]


def test_shutdown_allows_only_manual_continuation(web, tmp_path, monkeypatch):
    import httpx
    from fastapi.testclient import TestClient
    from app.main import create_app
    c, p, *_ = web
    path = "tasks/"+draft(c).json()["id"]
    app = create_app(tmp_path, httpx.MockTransport(p))

    async def slow(body):
        yield {"delta":"partial"}
        await asyncio.sleep(10)

    with TestClient(app, base_url=ORIGIN) as client:
        check=client.app.state.check
        check.access,check.expires,check.status="fixture",time.monotonic()+100,"READY"
        check.models,check.enabled={"example":"example"},True
        monkeypatch.setattr(check,"stream",slow)
        assert start(client,path).is_success
        assert get(client,path)["status"]=="running"
    assert get(c,path)["status"]=="interrupted"
    assert not p.calls
