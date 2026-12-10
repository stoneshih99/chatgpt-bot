import time
from uuid import uuid4

import httpx
from fastapi.testclient import TestClient

from app.main import ORIGIN, create_app
from app import workspace as ws
from test_operations import team, schedule, tick
from test_tasks import PLAN, draft, enable, get, post, wait


def setup(web, monkeypatch):
    c = web[0]
    enable(web)
    check = c.app.state.check
    check.models.update({"plan":"Planner","build":"Builder","audit":"Reviewer"})
    ids = [b["id"] for b in get(c,"bots")["bots"]]
    choices = dict(zip(ids,["plan","example","build","audit"]))
    for bid, model in choices.items():
        if model != "example":
            assert post(c,"bots/"+bid+"/model",model=model).is_success
    sent = []
    async def stream(body):
        sent.append(body["model"])
        yield {"delta":PLAN if '"members"' in body["input"][0]["content"] else body["model"]}
        yield {"tokens":2}
    monkeypatch.setattr(check,"stream",stream)
    return c,ids,choices,sent


def test_bot_model_storage_chat_and_reset(web, tmp_path, monkeypatch):
    c=web[0]
    bid=get(c,"bots")["bots"][0]["id"]
    assert post(c,"bots/"+bid+"/model",model="example").status_code == 403
    c,ids,choices,sent=setup(web,monkeypatch)
    assert post(c,"bots/"+bid+"/model",model="hidden").status_code == 422
    assert post(c,"bots/"+bid+"/model",model=None).status_code == 422
    assert post(c,"bots/"+bid,preferred_model="anything").status_code == 422
    assert get(c,"bots")["current_model"] == "example"
    assert get(c,"bots")["bots"][1]["preferred_model"] == ""
    assert not sent and get(c,"usage")["used"]==0
    def send(bot,model):
        return post(c,"bots/"+bot+"/chat",turn_id=str(uuid4()),text="test",model=model)
    assert send(bid,"example").status_code == 409
    assert send(bid,"plan").is_success and send(ids[1],"example").is_success
    assert sent == ["plan","example"]
    assert post(c,"model",model="audit").is_success
    assert send(bid,"plan").is_success and send(ids[1],"audit").is_success
    assert sent[-2:] == ["plan","audit"]
    with TestClient(create_app(tmp_path,httpx.MockTransport(web[1])),base_url=ORIGIN) as restarted:
        assert get(restarted,"bots/"+bid)["bot"]["preferred_model"]=="plan"
    ws.initialize(tmp_path/"state.sqlite3")
    assert get(c,"bots/"+bid)["bot"]["preferred_model"]=="plan"
    assert post(c,"bots/"+bid+"/model",model="").is_success
    assert send(bid,"plan").status_code == 409
    assert send(bid,"audit").is_success
    assert get(c,"bots/"+bid)["bot"]["preferred_model"]==""
    assert get(c,"bots/"+ids[2])["bot"]["preferred_model"]=="build"


def test_parallel_models_and_step_history(web,monkeypatch):
    c,ids,choices,sent=setup(web,monkeypatch)
    path="tasks/"+draft(c,parallel=True).json()["id"]
    for bad in ({ids[0]:"plan"}, choices|{ids[2]:"other"}, choices|{ids[3]:"example"}):
        assert post(c,path+"/start",model="plan",bot_models=bad,attempt=0).status_code in (403,409,422)
    assert not sent and get(c,path)["attempt"]==0
    assert post(c,path+"/start",model="plan",bot_models=choices,attempt=0).is_success
    task=wait(c,path)
    assert task["status"]=="completed"
    expected=["plan","example","build","audit","plan"]
    assert [s["model"] for s in task["steps"]]==expected
    assert sent==expected
    assert {e["position"]:e["model"] for e in task["events"] if e["kind"]!="task"
            and e["status"]=="completed"}==dict(enumerate(expected))
    path="tasks/"+draft(c).json()["id"]
    assert post(c,path+"/start",model="build",attempt=0).is_success
    assert wait(c,path)["status"]=="completed" and sent[5:]==["build"]*5


def test_resume_uses_current_models_only_for_unfinished_steps(web,monkeypatch):
    c,ids,choices,sent=setup(web,monkeypatch)
    path="tasks/"+draft(c).json()["id"]
    assert post(c,"usage",daily=0,per_task=2,bots={}).is_success
    assert post(c,path+"/start",attempt=0,model="plan",bot_models=choices).is_success
    assert wait(c,path)["status"]=="blocked" and sent==["plan","example"]
    assert post(c,"model",model="audit").is_success
    assert post(c,"bots/"+ids[2]+"/model",model="example").is_success
    assert post(c,"usage",daily=0,per_task=0,bots={}).is_success
    remaining={ids[0]:"plan",ids[2]:"example",ids[3]:"audit"}
    assert post(c,path+"/start",attempt=1,model="plan",bot_models=remaining).is_success
    task=wait(c,path)
    assert task["status"]=="completed"
    assert sent==["plan","example","example","audit","plan"]
    assert [s["model"] for s in task["steps"]]==sent


def test_room_and_unavailable_bot(web,monkeypatch):
    c,ids,choices,sent=setup(web,monkeypatch)
    room="rooms/"+post(c,"rooms",name="討論",**team(c)).json()["id"]
    fields=dict(id=str(uuid4()),text="test",members=ids[1:3],model="plan",
                bot_models={bid:choices[bid] for bid in ids[:3]})
    del c.app.state.check.models["build"]
    assert post(c,room+"/messages",**fields).status_code in (403,409)
    assert not sent and not get(c,room)["rounds"]
    c.app.state.check.models["build"]="Builder"
    assert post(c,room+"/messages",**fields).is_success
    assert wait(c,"tasks/"+fields["id"])["status"]=="completed"
    assert [s["model"] for s in get(c,room)["rounds"][0]["replies"]]==["example","build","plan"]
    assert sent==["example","build","plan"]


def test_schedule_freezes_authorized_models_and_queues_if_unavailable(web,monkeypatch):
    c,ids,choices,sent=setup(web,monkeypatch)
    models={bid:choices[bid] for bid in ids[:3]}
    due=int(time.time())+180
    r=schedule(c,due,automatic=True,repeat="daily",model="plan",bot_models=models)
    assert r.is_success
    assert post(c,"bots/"+ids[2]+"/model",model="audit").is_success
    assert post(c,"model",model="build").is_success
    async def stream(body):
        sent.append(body["model"])
        yield {"delta":'{"steps":[{"bot":2,"goal":"code","depends_on":[]}]}' if len(sent)==1 else "ok"}
    monkeypatch.setattr(c.app.state.check,"stream",stream)
    tick(c,due)
    row=get(c,"routines")["routines"][0]
    assert row["bot_models"]==models
    assert wait(c,"tasks/"+row["runs"][0]["task_id"])["status"]=="completed"
    assert sent==["plan","build","plan"]
    del c.app.state.check.models["build"]
    tick(c,due+86400)
    row=get(c,"routines")["routines"][0]
    assert not row["automatic"] and row["runs"][0]["status"]=="queued"
    assert len(sent)==3
