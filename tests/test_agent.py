"""Agent jobs use real temporary files, local tools and a mock subscription."""
import asyncio
import json
from pathlib import Path
from uuid import uuid4

import pytest

from test_drafts import page
from test_tasks import draft, enable, get, post, wait
from test_operations import team


def job(c, **overrides):
    data = dict(id=str(uuid4()), bot_id=team(c)["members"][0], project="", goal="產生報告")
    res = post(c, "agent-tasks", **(data | overrides))
    assert res.is_success, res.text
    return "tasks/" + res.json()["id"]


def grant(c, **changes):
    return dict(bots=[team(c)["members"][0]], tools=["write_file", "text_stats", "json_format"],
                rounds=6, confirmed=True) | changes


def start(c, path, attempt=0, **changes):
    return post(c, path+"/start", model="example", attempt=attempt, agent=grant(c, **changes))


def action(tool, **args):
    return json.dumps(dict(tool=tool, **args), ensure_ascii=False)


def write(text, name="data.json"):
    return action("write_file", name=name, text=text, plan="先整理，再讀回驗證")


def done():
    return action("finish", result="交付報告")


def test_real_tool_correction_and_verified_delivery(web, tmp_path):
    c,p,*_ = web
    enable(web)
    bid = team(c)["members"][0]
    path = job(c, required="data.json", contains="count")
    p.replies = [write('{"bad":}'), done(), action("write_file",name="data.json",text='{"count":2}'),
                 action("json_format",name="data.json"), action("read_file", name="data.json"), done()]
    assert start(c,path).is_success
    item = wait(c,path)
    assert item["status"] == "completed" and item["requests"] == 6
    assert len(p.calls) == 6 and get(c,"usage")["tokens"] == 48
    assert sum(e["tokens"] or 0 for e in item["events"]) == 48
    assert item["steps"][0]["tokens"] == 48
    history = [json.loads(json.loads(call.content)["input"][0]["content"]) for call in p.calls]
    assert "JSON" in str(history[2]["observations"][-1])
    assert "count" in str(history[-1]["observations"][-1])
    f, = item["artifacts"]
    assert f["bot_id"] == bid and f["name"] == "data.json"
    file = tmp_path/f["path"]
    assert file.is_file() and file.resolve().is_relative_to(tmp_path/"workspaces")
    assert json.loads(file.read_text()) == json.loads(f["text"]) == {"count":2}
    assert len([e for e in item["events"] if e["kind"]=="tool"]) >= 5
    assert post(c,path+"/start",model="example",attempt=1,agent=grant(c)).status_code == 409


def test_grants_are_specific_and_cannot_leak_into_chat_or_schedules(web):
    c,p,*_ = web
    enable(web)
    path=job(c)
    assert post(c,path+"/start",model="example",attempt=0).status_code == 403
    for options in (dict(confirmed=False),dict(bots=[team(c)["primary"]]),dict(rounds=21),
                    dict(tools=["shell"]),dict(tools=["codex_review"]),dict(bots=[])):
        assert start(c,path,**options).status_code in (403,409,422)
    assert get(c,path)["attempt"] == 0 and not p.calls
    assert post(c,"tasks",**dict(id=str(uuid4()),goal="x",agent=grant(c),**team(c))).status_code == 422


@pytest.mark.parametrize("call", [
    write("bad", "../escape.md"), write("bad", "/tmp/file.txt"),write("bad","x\\file.txt"),
    write("bad","CON.txt"),write("bad",".env"),action("read_file",name="unknown.txt",plan="先讀取"),
    action("shell",command="something",plan="run"),action("write_file",name="x.md",text="hey",bot="other",plan="寫"),
])
def test_deny_paths_unlisted_tools_and_arguments(web,tmp_path,call):
    c,p,*_=web
    enable(web)
    path=job(c)
    p.replies=[call,done()]
    assert start(c,path).is_success
    result=wait(c,path)
    assert result["status"]=="blocked" and not result["artifacts"]
    assert len(p.calls)==1 and not (tmp_path/"workspaces").exists()


def test_read_only_scope_and_round_limit(web,tmp_path):
    c,p,*_=web
    enable(web)
    path=job(c)
    p.replies=[write("{}")]
    assert start(c,path,tools=[]).is_success
    assert wait(c,path)["status"]=="blocked"
    assert post(c,path+"/start",model="example",attempt=1).status_code==403
    p.replies=[write("{}"),action("read_file",name="data.json"),done()]
    assert start(c,path,attempt=1,rounds=2).is_success
    t=wait(c,path)
    assert t["status"]=="blocked" and t["requests"]==3 and not t["artifacts"]
    assert not (tmp_path/"workspaces").exists()


def test_limits_and_quota_apply_each_round(web,tmp_path):
    c,p,*_=web
    enable(web)
    path=job(c)
    assert post(c,"usage",daily=0,per_task=1,bots={}).is_success
    p.replies=[write("{}"),done()]
    assert start(c,path).is_success
    result=wait(c,path)
    assert len(p.calls)==1 and result["status"]=="blocked" and result["requests"]==1
    assert post(c,"usage",daily=0,per_task=0,bots={}).is_success
    p.replies=[write("{}"),429,done()]
    assert start(c,path,attempt=1).is_success
    assert wait(c,path)["status"]=="blocked" and not get(c,"bots")["enabled"]
    assert len(p.calls)==3 and not (tmp_path/"workspaces").exists()


def test_worker_in_existing_delegation(web):
    c,p,*_=web
    enable(web)
    worker=team(c)["members"][0]
    path="tasks/"+draft(c,members=[worker]).json()["id"]
    p.replies=[json.dumps({"steps":[{"bot":1,"goal":"整理","depends_on":[]}]}),
               write("report","report.md"),action("text_stats", name="report.md"),done(),"final summary"]
    assert start(c,path).is_success
    t=wait(c,path)
    assert t["status"]=="completed" and t["requests"]==5
    assert t["artifacts"][0]["bot_id"]==worker and "report.md" in json.loads(p.calls[-1].content)["input"][0]["content"]
    assert t["steps"][-1]["result"]=="final summary"

def test_inputs_and_sandbox_cannot_alias_or_access_private_desks(web, tmp_path):
    c,p,*_=web
    enable(web)
    bid=team(c)["members"][0]
    other=team(c)["primary"]
    doc=post(c,"desks/"+bid,project="",name="source.txt",text="  line 1\nline2\n").json()
    for bot_id,version in ((other,1),(bid,2)):
        res=post(c,"agent-tasks",id=str(uuid4()),bot_id=bot_id,project="",goal="read",
                 desk_files=[dict(id=doc["id"],version=version)])
        assert res.status_code in (404,409)
    path=job(c, desk_files=[dict(id=doc["id"],version=1)])
    assert post(c,"desks/"+bid+"/"+doc["id"],project="",version=1,name="source.txt",text="updated").is_success
    p.replies=[action("read_file",name="source.txt",plan="讀取附件"), action("text_stats",name="source.txt"), done()]
    assert start(c,path,tools=["text_stats"]).is_success
    t=wait(c,path)
    assert t["status"]=="completed" and not t["artifacts"]
    context=json.loads(json.loads(p.calls[-1].content)["input"][0]["content"])
    assert context["observations"][0]["observation"]["text"]=="  line 1\nline2\n"
    assert "2 行" in context["observations"][1]["observation"]["output"]
    assert not (tmp_path/"workspaces").exists()


def test_input_validation_and_exact_delivery(web):
    c,p,*_=web
    enable(web)
    bid=team(c)["primary"]
    source=dict(name="notes.md",text="  input  \n")
    for inputs in ([source,source], [dict(source,name="a/notes.md")], [dict(source,text="a"*8001)]):
        assert post(c,"agent-tasks",id=str(uuid4()),bot_id=bid,project="",inputs=inputs,goal="x").status_code==422
    path=job(c, inputs=[source], required="report.md",contains="PASS")
    assert get(c,path)["resources"]["files"][0]["text"]==source["text"]
    assert start(c,path,tools=[]).status_code==403
    p.replies=[write("something","report.md"),done(),action("write_file",name="report.md", text="PASS"),done()]
    assert start(c,path).is_success
    t=wait(c,path)
    assert t["status"]=="completed" and t["requests"]==4
    assert t["artifacts"][0]["text"]=="PASS"
    assert "缺少" in json.loads(p.calls[2].content)["input"][0]["content"]


@pytest.mark.parametrize("stop",["pause","cancel","global"])
def test_stop_mid_loop_cleans_up_and_rechecks_permission(web,tmp_path,monkeypatch,stop):
    from threading import Event
    from app import agent
    c,p,*_=web
    enable(web)
    path=job(c)
    p.replies=[write("{}"),done()]
    gate=Event()
    active=[]
    real=agent.Workspace.use

    async def use(self,action):
        await real(self,action)
        active.append(self.folder)
        gate.set()
        await asyncio.sleep(60)

    monkeypatch.setattr(agent.Workspace,"use",use)
    assert start(c,path).is_success and gate.wait(3)
    if stop=="global":
        assert post(c,"control/stop").is_success
    else:
        assert post(c,path+"/"+stop,**({"attempt":1} if stop=="pause" else {})).is_success
    result=wait(c,path)
    assert result["status"]==("interrupted" if stop=="pause" else "cancelled")
    assert not result["artifacts"] and not active[0].exists() and len(p.calls)==1
    if stop=="pause":
        assert post(c,path+"/start",attempt=1,model="example").status_code==403
    assert not (tmp_path/"workspaces").exists()


def test_workspace_output_symlinks_rejected(web,tmp_path):
    c,p,*_=web
    enable(web)
    path=job(c)
    other=tmp_path/"outside"
    other.mkdir()
    try:
        (tmp_path/"workspaces").symlink_to(other, target_is_directory=True)
    except OSError:
        pytest.skip("No symlink support")
    p.replies=[write("{}"),done()]
    assert start(c,path).is_success
    item=wait(c,path)
    assert item["status"]=="blocked" and not item["artifacts"] and not list(other.iterdir())


def test_gemini_not_used_as_external_tool_loop(web, monkeypatch):
    from types import SimpleNamespace
    c,p,*_=web
    enable(web)
    check=c.app.state.check
    check.gemini=SimpleNamespace(models={"agy:gemini-test":"Gemini"})
    path=job(c)
    assert post(c,path+"/start",attempt=0,model="agy:gemini-test",agent=grant(c)).status_code==403
    assert not p.calls and not get(c,path)["requests"]


@pytest.mark.parametrize("width",[1440,390])
def test_agent_browser_create_consent_execute_and_download(web,page,tmp_path,width):
    c,p,*_=web
    enable(web)
    c.app.state.check.welcome=False
    page.set_viewport_size({"width":width,"height":852})
    page.reload()
    page.locator('#text[placeholder*="Primary"]').wait_for()
    if width==390:
        page.locator("main [data-action=menu]").click()
    page.locator('#sidebar [data-task-action="board"]').click()
    page.locator("#work-content .agent-new").click()
    page.locator('#editor [name=goal]').fill("整理庫存")
    page.locator('#editor [name=required]').fill("data.json")
    page.locator('#editor [name=contains]').fill("item")
    page.locator('#editor [name=inputs]').set_input_files(dict(name="raw.txt",mimeType="text/plain",buffer=b"item 2"))
    submit=page.locator("#editor button[type=submit]")
    submit.click()
    page.locator('#work-content [data-task-action="start"]').click()
    assert not p.calls and not page.locator('[name="agent_confirm"]').is_checked()
    submit.click()
    assert not p.calls and page.locator("#modal").is_visible()
    page.locator('[name="agent_confirm"]').check()
    page.locator('[name="rounds"]').fill("4")
    assert not page.locator('[name="agent_confirm"]').is_checked()
    assert page.locator("#max-calls").text_content()=="4 次"
    page.locator('[name="agent_confirm"]').check()
    p.replies=[write('{"item":2}'),action("read_file",name="data.json"),done()]
    submit.click()
    page.locator(".agent-output summary").click()
    assert page.locator(".agent-output pre").text_content()=='{"item":2}'
    assert page.evaluate("document.documentElement.scrollWidth<=window.innerWidth")
    with page.expect_download() as download:
        page.locator(".agent-output button").click()
    assert download.value.suggested_filename=="data.json"
    assert download.value.path().read_text()=='{"item":2}'
    assert len(p.calls)==3


def test_cannot_finish_twice_without_work(web):
    c,p,*_=web
    enable(web)
    path=job(c)
    p.replies=[action("finish",plan="直接交付",result="已做完"),done()]
    assert start(c,path,tools=[],rounds=2).is_success
    assert wait(c,path)["status"]=="blocked"
    assert "先執行工具" in json.loads(p.calls[1].content)["input"][0]["content"]


def test_parallel_agents_have_separate_files_and_consent(web,tmp_path):
    c,p,*_=web
    enable(web)
    workers=team(c)["members"]
    path="tasks/"+draft(c,members=workers,parallel=True).json()["id"]
    plan=[dict(bot=i,goal="交付清單",depends_on=[]) for i in (1,2)]
    p.replies=[json.dumps(dict(steps=plan[:1]))]
    assert start(c,path,bots=workers).is_success
    assert wait(c,path)["status"]=="failed" and len(p.calls)==1
    assert post(c,path+"/start",model="example",attempt=1).status_code==403
    p.replies=[json.dumps(dict(steps=plan)),write("A","report.txt"),write("B","report.txt"),done(),done(),"報告已完成"]
    assert start(c,path,bots=workers,attempt=1).is_success
    item=wait(c,path)
    assert item["status"]=="completed"
    files=item["artifacts"]
    assert len(files)==2 and {f["bot_id"] for f in files}==set(workers)
    assert {f["name"] for f in files}=={"report.txt"}
    assert {f["text"] for f in files}=={"A","B"}
    assert len({Path(f["path"]).parent for f in files})==2
    for f in files:
        assert (tmp_path/f["path"]).read_text()==f["text"]
    assert "allowed_tools" not in json.loads(p.calls[-1].content)["input"][0]["content"]


def test_agent_browser_select_worker(web,page):
    from app.main import ORIGIN
    c,p,*_=web
    enable(web)
    c.app.state.check.welcome=False
    worker=team(c)["members"][0]
    path="tasks/"+draft(c,members=[worker]).json()["id"]
    page.goto(ORIGIN+"/#"+path)
    page.reload()
    page.locator('#work-content [data-task-action="start"]').click()
    assert not page.locator('#agent-permissions').is_visible()
    assert page.locator("#max-calls").text_content()=="3 次"
    page.locator("#use-agent").check()
    page.locator(f'[name=executor][value="{worker}"]').check()
    page.locator('[name=capability][value="write_file"]').check()
    assert page.locator("#max-calls").text_content()=="8 次"
    page.locator('[name="agent_confirm"]').check()
    p.replies=[json.dumps(dict(steps=[dict(bot=1,goal="交付摘要",depends_on=[])])),write("OK","report.md"),done(),"彙整完成"]
    page.locator("#editor button[type=submit]").click()
    page.locator(".agent-output summary").wait_for()
    assert "report.md" in page.locator(".agent-output summary").text_content()
    assert get(c,path)["agent_bots"]==[worker]
    assert len(p.calls)==4


def test_invalid_collaboration_filenames_block_before_first_request(web):
    c,p,*_=web
    enable(web)
    actor=team(c)["members"][0]
    for member in (actor,team(c)["primary"]):
        assert post(c,"bots/"+member,project="A").is_success
    fid=post(c,"library/files",project="A",name="CON.txt",text="content").json()["id"]
    path="tasks/"+draft(c,project="A",members=[actor],file_ids=[fid]).json()["id"]
    assert start(c,path,bots=[actor]).status_code==422
    assert not p.calls and get(c,path)["requests"]==0


def test_expired_consent_mid_action_stops_publication(web,monkeypatch,tmp_path):
    from app import agent
    c,p,*_=web
    enable(web)
    path=job(c)
    original=agent.Workspace.use
    async def revoke(self,act):
        res=await original(self,act)
        c.app.state.check.expires=0
        return res
    monkeypatch.setattr(agent.Workspace,"use",revoke)
    p.replies=[write("{}"),done()]
    assert start(c,path).is_success
    assert wait(c,path)["status"]=="blocked"
    assert len(p.calls)==1 and not (tmp_path/"workspaces").exists()


def test_usage_unavailable_stops_without_revoking_login(web,monkeypatch):
    import httpx
    from app.subscription import read_stream
    c,p,*_=web
    enable(web)
    path=job(c)
    async def failed(body):
        error={"code":"subscription_sharing_usage_unavailable"}
        msg={"type":"response.failed","response":{"error":error}}
        response=httpx.Response(200,text="data: "+json.dumps(msg)+"\n\n")
        async for item in read_stream(response):
            yield item
    monkeypatch.setattr(c.app.state.check,"stream",failed)
    assert start(c,path).is_success
    task=wait(c,path)
    assert task["status"]=="blocked" and task["requests"]==1
    assert "無法確認訂閱用量" in task["error"]
    assert c.app.state.check.chatgpt_authorized()
