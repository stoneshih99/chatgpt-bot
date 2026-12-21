"""Exercise the official CLI boundary with a local stub, never a live subscription."""
import asyncio
import json
from pathlib import Path
import sys
import time
from uuid import uuid4

import pytest

from test_actions import grant, request
from test_drafts import page
from test_operations import schedule, tick, team
from test_tasks import draft, enable, get, post, wait

FIRST = "agy:gemini-4-hydrogen-medium"
SECOND = "agy:gemini-helium-high"
STUB = r'''
import os,sys,json
from pathlib import Path
root = Path(__file__).parent
mode = (root/"mode").read_text()
args = sys.argv[1:]
assert not any(k in os.environ for k in ("GEMINI_API_KEY","GOOGLE_API_KEY","OPENAI_API_KEY","GOOGLE_APPLICATION_CREDENTIALS"))
if args == ["login","--status"]:
    print("logged in: demo-2" if mode=="switched" else "logged in: demo")
    sys.exit(int(mode=="logout"))
if args == ["usage","--json"]:
    print('{"sample":true}' if mode!="invalid" else "unavailable")
    sys.exit(int(mode=="api_key"))
if args == ["models"]:
    print("Available models:")
    if mode!="empty":
        print("  gemini-4-hydrogen-medium   Gemini Hydrogen (Medium)")
        print("  gemini-helium-high   Gemini Helium (High)")
    print("  claude-example   Other")
    print("  gemini-pro-orchestrator-neon   Orchestrator")
    sys.exit()
model = args[args.index("--model")+1]
assert "--no-server" in args and "--disable-slash-commands" in args
assert "--dangerously-skip-permissions" not in args
cfg=json.loads(args[args.index("--settings")+1])
assert cfg["useG1Credits"] is False and not cfg["modelProvider"] and not cfg["allowNonWorkspaceAccess"]
assert cfg["toolPermission"]=="strict" and "command(*)" in cfg["permissions"]["deny"]
assert "write_file(*)" in cfg["permissions"]["deny"] and "mcp(*)" in cfg["permissions"]["deny"]
assert not list(Path.cwd().iterdir())
msg=json.loads(sys.stdin.readline())
assert msg["event"]=="user" and not sys.stdin.read()
text=msg["message"]["content"]
assert "private-needle" not in str(args)
with (root/"calls").open("a") as f:
    print(json.dumps([model,text]),file=f)
def event(kind,**fields):
    print(json.dumps(dict(event=kind,**{kind:fields})),flush=True)
event("init",model=model if mode!="wrong" else "other",permission_mode="strict")
if mode in ("quota","auth","failure"):
    event("result",status="ERROR",error={"quota":"RESOURCE_EXHAUSTED 429","auth":"authentication required","failure":"private-needle"}[mode])
    sys.exit(1)
if mode=="hang":
    import time
    time.sleep(60)
if mode=="tool":
    event("step_update",step_type="run_command",state="ACTIVE")
if mode=="partial":sys.exit(0)
answer='{"steps":[{"bot":1,"goal":"review","depends_on":[]}]}' if "members" in text else "Gemini reply"
event("step_update",step_type="agent_response",state="DONE",text_delta=answer)
event("result",status="SUCCESS",response=answer,num_turns=1,usage={"total_tokens":17})
'''


@pytest.fixture
def agent(tmp_path, monkeypatch):
    from app import gemini
    script = tmp_path/"stub.py"
    script.write_text(STUB)
    monkeypatch.setattr(gemini, "command", lambda: (sys.executable, "-I", str(script)))
    monkeypatch.setenv("GEMINI_API_KEY", "do-not-forward")
    monkeypatch.setenv("GOOGLE_API_KEY", "do-not-forward")
    monkeypatch.setenv("GOOGLE_APPLICATION_CREDENTIALS", "do-not-forward")
    (tmp_path/"mode").write_text("ok")
    (tmp_path/"calls").touch()
    return tmp_path


def connect(c):
    return post(c, "gemini/connect", personal=True, credits_off=True)


def send(c, bot, model=FIRST, text="private-needle"):
    return post(c, "bots/"+bot+"/chat", turn_id=str(uuid4()), model=model, text=text)


def calls(agent):
    return [json.loads(s) for s in (agent/"calls").read_text().splitlines()]


def test_gemini_requires_consent_and_does_not_unlock_openai(web):
    c = web[0]
    assert post(c,"gemini/connect",personal=True,credits_off=False).status_code == 403
    assert post(c,"gemini/connect",personal=False,credits_off=True).status_code == 403
    assert not get(c,"bots")["enabled"]


def test_gemini_only_discovery_preferences_chat_disconnect(web, agent):
    c, provider, *_ = web
    bid = team(c)["primary"]
    assert connect(c).is_success
    state = get(c,"bots")
    assert set(state["models"]) == {FIRST,SECOND} and not state["chatgpt_enabled"]
    assert not calls(agent) and get(c,"usage")["used"] == 0
    assert post(c,"enable",credits=True,purchase=True).status_code == 403
    assert post(c,"model",model="agy:gemini-fake").status_code == 422
    assert post(c,"model",model=SECOND).is_success
    assert post(c,"bots/"+bid+"/model",model=FIRST).is_success
    assert send(c,bid,SECOND).status_code == 409
    assert send(c,bid).is_success
    last=get(c,"bots/"+bid)["turns"][-1]
    assert (last["model"],last["status"],last["reply"],last["tokens"]) == (FIRST,"completed","Gemini reply",17)
    assert len(calls(agent))==1 and "private-needle" in calls(agent)[0][1]
    assert get(c,"usage")["tokens"]==17
    assert post(c,"gemini/disconnect").is_success
    assert not get(c,"bots")["enabled"] and send(c,bid).status_code == 403
    assert not provider.calls


def test_mixed_delegation_and_room_never_mix_private_memories(web,agent):
    c,p,*_ = web
    enable(web)
    assert connect(c).is_success
    lead = team(c)["primary"]
    worker = team(c)["members"][0]
    assert get(c,"bots")["current_model"]=="example"
    assert post(c,"bots/"+lead+"/model",model=FIRST).is_success
    assert post(c,"bots/"+lead+"/memories",text="hidden-private").is_success
    models={lead:FIRST,worker:"example"}
    path="tasks/"+draft(c,members=[worker]).json()["id"]
    p.replies=["worker answer","room answer"]
    assert post(c,path+"/start",model=FIRST,bot_models=models,attempt=0).is_success
    assert wait(c,path)["status"]=="completed"
    room=post(c,"rooms",name="room",primary=lead,members=[worker],project="").json()["id"]
    msg=post(c,"rooms/"+room+"/messages",members=[worker],text="question",model=FIRST,bot_models=models,id=str(uuid4()))
    assert wait(c,"tasks/"+msg.json()["id"])["status"]=="completed"
    assert len(calls(agent))==3 and len(p.calls)==2
    assert "worker answer" in calls(agent)[1][1] and "room answer" in calls(agent)[2][1]
    assert "hidden-private" not in str(calls(agent)) and all(b"hidden-private" not in r.content for r in p.calls)


@pytest.mark.parametrize("mode,status",[("quota","BLOCKED_QUOTA"),("auth","BLOCKED_AUTH"),("failure","BLOCKED_ENVIRONMENT"),
                                        ("partial","BLOCKED_ENVIRONMENT"),("wrong","BLOCKED_ENVIRONMENT"),("tool","BLOCKED_ENVIRONMENT")])
def test_no_retry_or_provider_fallback(web,agent,mode,status):
    c,p,*_ = web
    enable(web)
    assert connect(c).is_success
    bid=team(c)["primary"]
    assert post(c,"model",model=FIRST).is_success
    (agent/"mode").write_text(mode)
    response=send(c,bid)
    result=json.loads(response.text.splitlines()[-1])
    assert result["status"]==status and "private-needle" not in response.text
    assert len(calls(agent))==1 and not p.calls
    state=get(c,"bots")
    assert state["chatgpt_enabled"] and not state["gemini_enabled"] and state["current_model"]==""
    assert send(c,bid).status_code==403 and not p.calls


def test_no_cli_missing_login_or_models(web, agent, monkeypatch):
    from app import gemini
    c = web[0]
    for mode in ("logout", "empty", "api_key", "invalid"):
        (agent/"mode").write_text(mode)
        assert connect(c).status_code == 403
        assert not get(c, "bots")["gemini_enabled"]
    monkeypatch.setattr(gemini, "command", lambda: (str(agent / "absent"),))
    assert connect(c).status_code == 403 and not calls(agent)


def test_login_change_and_local_limit_block_before_prompt(web, agent):
    c = web[0]
    bid = team(c)["primary"]
    assert connect(c).is_success
    assert post(c, "usage", daily=1, per_task=0, bots={}).is_success
    assert post(c, "bots/"+bid+"/memories", text="private-note").is_success
    assert send(c, bid).is_success
    assert "private-note" in calls(agent)[0][1]
    assert "BLOCKED_LOCAL_LIMIT" in send(c, bid).text
    assert len(calls(agent)) == 1 and get(c, "bots")["gemini_enabled"]
    assert post(c, "usage", daily=0, per_task=0, bots={}).is_success
    (agent/"mode").write_text("switched")
    assert "BLOCKED_AUTH" in send(c, bid).text
    assert len(calls(agent)) == 1 and not get(c, "bots")["gemini_enabled"]


def test_gemini_schedule_runs_then_revokes_only_affected_grants(web, agent):
    c = web[0]
    enable(web)
    assert connect(c).is_success
    due = int(time.time())+200
    assert schedule(c, due, model=FIRST, automatic=True, repeat="daily").is_success
    assert schedule(c, due+2*86400, model="example", automatic=True).is_success
    tick(c, due)
    row = get(c,"routines")["routines"][0]
    assert wait(c,"tasks/"+row["runs"][0]["task_id"])["status"] == "completed"
    assert len(calls(agent)) == 3
    assert post(c,"gemini/disconnect").is_success and connect(c).is_success
    rows = get(c,"routines")["routines"]
    assert {r["model"]:r["automatic"] for r in rows} == {FIRST:False, "example":True}
    tick(c, due+86400)
    row = get(c,"routines")["routines"]
    assert next(r for r in row if r["model"] == FIRST)["runs"][0]["status"] == "queued"
    assert len(calls(agent)) == 3


def test_global_stop_terminates_agent_revokes_consent(web, agent, monkeypatch):
    c = web[0]
    assert connect(c).is_success
    launched = []
    spawn = asyncio.create_subprocess_exec

    async def track(*args, **kwargs):
        proc = await spawn(*args, **kwargs)
        launched.append((proc, Path(kwargs["cwd"])))
        return proc

    monkeypatch.setattr(asyncio, "create_subprocess_exec", track)
    (agent/"mode").write_text("hang")
    path = "tasks/"+draft(c).json()["id"]
    assert post(c, path+"/start", attempt=0, model=FIRST).is_success
    deadline = time.monotonic()+4
    while not calls(agent) and time.monotonic() < deadline:
        time.sleep(0.02)
    assert len(calls(agent)) == 1
    assert post(c,"gemini/disconnect").status_code == 409
    assert post(c,"control/stop").is_success
    assert launched and all(p.returncode is not None and not folder.exists() for p, folder in launched)
    assert connect(c).status_code == 409 and post(c, "control/resume").is_success
    assert not get(c,"bots")["gemini_enabled"] and get(c,"usage")["used"] == 1


def test_gemini_cannot_authorize_codex_or_unconfirmed_chatgpt(web, agent, monkeypatch):
    c, p, *_, login = web
    login()
    assert connect(c).is_success
    bid = team(c)["primary"]
    assert send(c, bid, "example").status_code == 403
    monkeypatch.setattr("app.actions.codex_review.available", lambda: True)
    grant(c, bid, "codex_review")
    assert post(c, "enable", credits=True, purchase=True).is_success
    assert request(c, bid, tool="codex_review", model=FIRST).status_code == 403
    assert not calls(agent) and not p.calls


@pytest.mark.parametrize("width", [1440, 390])
def test_select_gemini_in_workspace_and_bot(page, web, agent, width):
    c = web[0]
    page.set_viewport_size({"width":width, "height":844})
    if width == 390:
        page.locator("main [data-action=menu]").click()
    page.locator("#gemini-connect").click()
    submit = page.locator("#editor button[type=submit]")
    submit.click()
    assert page.locator("#modal").is_visible() and not get(c,"bots")["gemini_enabled"]
    for name in ("personal","credits_off"):
        page.locator(f"#editor [name={name}]").check()
    submit.click()
    page.locator("#modal").wait_for(state="hidden")
    if width == 390:
        page.locator("main [data-action=menu]").click()
    assert page.locator("#workspace-model optgroup").first.get_attribute("label").startswith("Gemini")
    page.locator("#workspace-model").select_option(SECOND)
    page.locator('#model:not([disabled])').wait_for()
    if width == 390:
        page.locator("#sidebar [data-action=close]").click()
    page.locator("#model").select_option(FIRST)
    page.locator("#mode",has_text="Gemini").wait_for()
    page.locator('#model:not([disabled])').wait_for()
    state = get(c, "bots")
    assert state["current_model"] == SECOND and state["bots"][0]["preferred_model"] == FIRST
    assert not calls(agent)
    page.locator("#text").fill("sample")
    page.locator("#send").click()
    page.locator("#chat .answer", has_text="Gemini reply").wait_for()
    page.locator('#send[title="送出訊息"]').wait_for()
    assert len(calls(agent)) == 1 and not web[1].calls
    assert page.evaluate("document.documentElement.scrollWidth <= window.innerWidth")
    if width == 390:
        page.locator("main [data-action=menu]").click()
    page.locator("#gemini-connect").click()
    submit.click()
    page.locator("#modal").wait_for(state="hidden")
    assert not get(c,"bots")["gemini_enabled"]


def test_stop_and_resume_cannot_complete_old_gemini_consent(web, agent, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event
    from app import gemini

    c = web[0]
    started, finish = Event(), Event()
    discover = gemini.connect

    async def pending():
        session = await discover()
        started.set()
        await asyncio.to_thread(finish.wait, 4)
        return session

    monkeypatch.setattr(gemini, "connect", pending)
    with ThreadPoolExecutor(1) as executor:
        result = executor.submit(connect, c)
        try:
            assert started.wait(4)
            assert post(c, "control/stop").is_success
            assert post(c, "control/resume").status_code == 409
        finally:
            finish.set()
        assert result.result().status_code == 409
    assert post(c, "control/resume").is_success
    assert not get(c, "bots")["gemini_enabled"] and not calls(agent)
