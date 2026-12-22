"""Bot Markdown and scoped Skills use a temporary workspace and mock model."""
import json
from uuid import uuid4

import pytest

from app import library, workspace as ws
from test_agent import action, done, job, start
from test_drafts import page
from test_library import get, post, teams
from test_operations import team
from test_tasks import draft, enable, wait


def skill(c, name, **target):
    result = post(c, "library/skills", name=name, description="適用於"+name,
                  instructions="steps-"+name, **target)
    assert result.is_success, result.text
    return result.json()["id"]


def test_bot_files_edit_copy_and_delete(web, tmp_path):
    c = web[0]
    bid = team(c)["members"][0]
    key = "bots/"+bid
    folder = tmp_path/"agents"/bid
    doc = get(c, key+"/profile")
    assert (folder/"AGENT.md").read_text() == doc["agent"] == get(c, key)["bot"]["instructions"]
    assert (folder/"MEMORY.md").read_text() == doc["memory"] == ""
    assert post(c, key+"/memories", text="shared", scope="global").is_success
    mid = post(c, key+"/memories", text="abc\n- [事實] literal", category="偏好").json()["id"]
    assert post(c, key+"/profile", **doc).status_code == 409
    doc = get(c, key+"/profile")
    assert doc["memory"] == "- [偏好] abc\n  - [事實] literal"
    doc.update(agent="# 新規則", memory=doc["memory"]+"\n- [事實] independent")
    assert post(c, key+"/profile", **doc).is_success
    assert (folder/"AGENT.md").read_text() == doc["agent"]
    assert (folder/"MEMORY.md").read_text() == doc["memory"]
    detail = get(c, key)
    assert detail["memories"][1]["id"] == mid
    assert detail["memories"][0]["text"] == "independent"
    assert detail["global_memories"][0]["text"] == "shared"
    for bad in ("x"*1001, "- [無效] x", "- [事實] ", "\n".join(["- [備註] "+"x"*999]*9)):
        assert post(c, key+"/profile", **(get(c,key+"/profile") | {"memory":bad})).status_code == 422
    sid = skill(c, "驗收", scope="private", bot_id=bid)
    assert "steps-驗收" in (folder/"skills"/sid/"SKILL.md").read_text()
    other = post(c, key+"/copy").json()["id"]
    assert get(c, "bots/"+other+"/profile")["memory"] == ""
    assert not get(c, "library", bot_id=other)["skills"]
    assert post(c, key, status="archived").is_success
    assert post(c, key+"/delete", confirm=detail["bot"]["name"]).is_success
    assert not list(folder.rglob("*.md"))
    assert (tmp_path/"agents"/other/"AGENT.md").read_text() == "# 新規則"


def test_three_layers_and_manual_snapshot_access(web):
    c = web[0]
    t = teams(c)
    bid, peer = t["primary"], t["members"][0]
    g = skill(c, "Review")
    p = skill(c, "Review", scope="project", project="A")
    b = skill(c, "review", scope="private", bot_id=bid)
    assert {s["id"] for s in get(c,"library",bot_id=bid,project="A")["skills"]} == {g,p,b}
    assert {s["id"] for s in get(c,"library",bot_id=peer,project="A")["skills"]} == {g,p}
    assert {s["id"] for s in get(c,"library",project="a")["skills"]} == {g}
    assert c.get("/api/library",params=dict(project="a",bot_id=bid)).status_code == 409
    key = "library/skills/"+b
    assert c.get("/api/"+key, params=dict(bot_id=peer)).status_code == 404
    assert post(c,key+"/status",bot_id=peer,enabled=False,version=1).status_code == 404
    assert post(c,key+"/delete",version=1).status_code == 404
    assert post(c,"tasks",id=str(uuid4()),skill_id=b,**t).status_code == 409
    for owner, status in [(bid,200),(peer,409)]:
        res = post(c,"agent-tasks",id=str(uuid4()),bot_id=owner,project="A",goal="test",skill_id=b)
        assert res.status_code == status
    assert post(c,"bots/"+bid,project="a").is_success
    assert post(c,"agent-tasks",id=str(uuid4()),bot_id=bid,project="a",goal="test",skill_id=p).status_code == 409
    assert post(c,key+"/delete",version=1,bot_id=bid).is_success
    assert c.get("/api/"+key,params=dict(bot_id=bid)).status_code == 404


def test_agent_chooses_only_visible_skill(web):
    c, provider, *_ = web
    enable(web)
    bid, peer = team(c)["members"]
    skill(c,"review")
    sid = skill(c,"Review",scope="private",bot_id=bid)
    hidden = skill(c,"SECRET",scope="private",bot_id=peer)
    skill(c,"other")
    assert post(c,"bots/"+bid+"/memories",text="single-private").is_success
    path = job(c)
    provider.replies = [action("load_skill",skill_id=sid,plan="套用驗收流程"),action("list_files"),done()]
    assert start(c,path,tools=[],rounds=3,private_memory=True).is_success
    item = wait(c,path)
    assert item["status"] == "completed" and item["requests"] == 3
    first, second, _ = [json.loads(json.loads(r.content)["input"][0]["content"]) for r in provider.calls]
    assert "steps-" not in str(first) and "single-private" in str(first)
    assert "steps-Review" in str(second) and "steps-other" not in str(second)
    assert "SECRET" not in str(second) and "steps-review" not in str(second)
    assert "steps-" not in str(item) and "single-private" not in str(item)
    assert any("Review" in e["message"] and "v1" in e["message"] for e in item["events"])
    for target, auto in [(hidden,True),(sid,False)]:
        path = job(c)
        provider.replies = [action("load_skill",skill_id=target,plan="使用流程")]
        assert start(c,path,tools=[],auto_skills=auto).is_success
        assert wait(c,path)["status"] == "blocked"
        assert b"single-private" not in provider.calls[-1].content
    assert len(provider.calls) == 5


def test_upgrade_preserves_skill_history_and_rebuilds_files(tmp_path):
    path = tmp_path/"state.sqlite3"
    ws.initialize(path)
    sid = str(uuid4())
    with ws.connect(path) as db:
        db.executescript("""
            CREATE TABLE skills(id TEXT PRIMARY KEY, name TEXT NOT NULL UNIQUE COLLATE NOCASE,
                                version INTEGER, enabled INTEGER);
            CREATE TABLE skill_versions(skill_id TEXT REFERENCES skills ON DELETE CASCADE,
                version INTEGER, name TEXT, instructions TEXT, created_at TEXT, PRIMARY KEY(skill_id,version));
        """)
        db.execute("INSERT INTO skills VALUES(?,?,2,0)",(sid,"old"))
        db.executemany("INSERT INTO skill_versions VALUES(?,?,?,?,?)",[
            (sid,1,"first","original","date1"), (sid,2,"old","current","date2")])
    for _ in range(2):
        library.initialize(path)
        file = tmp_path/"agents"/"global"/"skills"/sid/"SKILL.md"
        assert file.read_text() == "# old · v2\n\ncurrent\n"
        file.unlink()
    with ws.connect(path) as db:
        assert tuple(db.execute("SELECT id,scope,version,enabled FROM skills").fetchone()) == (sid,"global",2,0)
        assert [tuple(r) for r in db.execute("SELECT version,created_at FROM skill_versions ORDER BY version")] == [(1,"date1"),(2,"date2")]
        assert not db.execute("PRAGMA foreign_key_check").fetchall()


def test_linked_bot_directory_fails_closed(web,tmp_path):
    c = web[0]
    bid = team(c)["primary"]
    folder = tmp_path/"agents"/bid
    original = (folder/"AGENT.md").read_text()
    other = tmp_path/"other"
    other.mkdir()
    folder.rename(tmp_path/"moved")
    folder.symlink_to(other,target_is_directory=True)
    assert post(c,"bots/"+bid,instructions="must-rollback").status_code == 409
    assert not list(other.iterdir())
    assert get(c,"bots/"+bid)["bot"]["instructions"] == original


def test_agent_skip_disabled_shadowed_and_stale_skills(web,tmp_path):
    c,provider,*_ = web
    enable(web)
    t = teams(c)
    bid = t["primary"]
    skill(c,"驗收")
    pid = skill(c,"驗收",scope="project",project="A")
    sid = skill(c,"驗收",scope="private",bot_id=bid)
    assert post(c,"library/skills/"+sid+"/status",bot_id=bid,enabled=False,version=1).is_success
    with ws.connect(tmp_path/"state.sqlite3") as db:
        choice, = library.candidates(db,"A",bid)
        assert choice["id"] == pid
        db.execute("UPDATE skills SET enabled=0 WHERE id=?",(pid,))
        assert library.load_skill(db,"A",bid,choice) is None
    path=job(c,bot_id=bid,project="A")
    provider.replies=[action("list_files",plan="略過"),done()]
    assert start(c,path,bots=[bid],tools=[]).is_success and wait(c,path)["status"]=="completed"
    assert "available_skills" in provider.calls[0].content.decode()
    assert "available_skills" not in provider.calls[1].content.decode()
    path=job(c,bot_id=bid,project="A")
    provider.replies=[action("list_files",plan="簡短流程"),done()]
    assert start(c,path,bots=[bid],tools=[],rounds=2).is_success and wait(c,path)["status"]=="completed"
    assert b"load_skill" not in provider.calls[2].content


def test_worker_skills_never_enter_shared_resources_or_other_prompts(web):
    c,p,*_ = web
    enable(web)
    bid,peer = team(c)["members"]
    sid=skill(c,"private-flow",scope="private",bot_id=bid)
    skill(c,"other-secret",scope="private",bot_id=peer)
    assert post(c,"bots/"+bid+"/memories",text="private-fact").is_success
    path="tasks/"+draft(c,members=[bid]).json()["id"]
    assert start(c,path,private_memory=True).status_code==403
    p.replies=[json.dumps(dict(steps=[dict(bot=1,goal="核對",depends_on=[])])),
               action("load_skill",skill_id=sid,plan="執行流程"),action("list_files"),done(),"報告"]
    assert start(c,path,tools=[]).is_success
    item=wait(c,path)
    assert item["status"]=="completed" and not item["resources"]
    assert len(p.calls)==5 and b"steps-private-flow" in p.calls[2].content
    for req in (p.calls[0],p.calls[-1]):
        assert b"private-flow" not in req.content and b"available_skills" not in req.content
    assert all(b"other-secret" not in r.content and b"private-fact" not in r.content for r in p.calls)


@pytest.mark.parametrize("width", [1440,390])
def test_browser_markdown_and_scoped_skills(web,page,width):
    c,p,*_ = web
    page.set_viewport_size({"width":width,"height":850})
    if width==390:
        page.locator("#panel-btn").click()
    page.locator('[data-lib-action="profile"]').click()
    submit=page.locator("#editor button[type=submit]")
    for key,text in [("agent","# 文件規範"),("memory","- [備註] 繁體中文")]:
        page.locator(f'[data-lib-action="edit-profile"][data-id="{key}"]').click()
        page.locator("#profile-upload").set_input_files(dict(name="file.md",mimeType="text/markdown",buffer=text.encode()))
        page.wait_for_function("text=>document.querySelector('textarea[name=markdown]').value===text",arg=text)
        submit.click()
        page.locator("#modal").wait_for(state="hidden")
        with page.expect_download() as dl:
            page.locator(f'[data-lib-action="download-profile"][data-id="{key}"]').click()
        assert dl.value.path().read_text()==text
    page.locator('[data-lib-action="skill"]').click()
    assert page.locator('#editor [name=scope]').input_value()=="private"
    page.locator('#editor [name=name]').fill("檢查")
    page.locator('#editor [name=description]').fill("檢查規格時")
    page.locator('#editor [name=instructions]').fill("逐項比較")
    submit.click()
    page.locator(".lib-list").get_by_text("檢查",exact=True).wait_for()
    assert page.evaluate("document.querySelector('#work-content').scrollWidth<=document.querySelector('#work-content').clientWidth")
    with page.expect_download() as dl:
        page.locator('[data-lib-action="export-skill"]').click()
    exported=dl.value.path().read_bytes()
    page.locator('[data-lib-action="toggle"]').click()
    page.get_by_text("已停用",exact=True).wait_for()
    page.locator("#lib-owner").select_option(index=1)
    page.locator(".lib-empty").wait_for()
    with page.expect_file_chooser() as picker:
        page.locator('[data-lib-action="import-skill"]').click()
    picker.value.set_files(dict(name="SKILL.md",mimeType="text/markdown",buffer=exported))
    page.locator("#modal").wait_for(state="visible")
    assert page.locator('#editor [name=description]').input_value()=="檢查規格時"
    assert page.locator('#editor [name=instructions]').input_value()=="逐項比較"
    page.locator('#editor [name=scope]').select_option("global")
    submit.click()
    page.locator("#modal").wait_for(state="hidden")
    assert "全域 · v1 · 檢查規格時" in page.locator(".lib-list").inner_text()
    entry,=get(c,"library")["skills"]
    assert get(c,"library/skills/"+entry["id"])[0]["instructions"]=="逐項比較"
    page.locator('[data-lib-action="remove-skill"]').click()
    submit.click()
    page.locator(".lib-empty").wait_for()
    assert not get(c,"library")["skills"] and not p.calls


def test_pinned_skill_bypasses_autoselection_and_stays_frozen(web):
    c,p,*_ = web
    enable(web)
    bid = team(c)["members"][0]
    sid = skill(c,"my-steps",scope="private",bot_id=bid)
    path = job(c,skill_id=sid)
    skill(c,"other")
    assert post(c,"library/skills/"+sid,bot_id=bid,scope="private",version=1,
                name="revised",instructions="changed").is_success
    p.replies = [action("list_files",plan="依指定流程"),done()]
    assert start(c,path,tools=[]).is_success and wait(c,path)["status"]=="completed"
    for req in p.calls:
        assert b"steps-my-steps" in req.content and b"load_skill" not in req.content
        assert b"changed" not in req.content


def test_browser_authorize_skill_and_delivery(web,page):
    c,p,*_ = web
    enable(web)
    c.app.state.check.welcome=False
    bid = team(c)["primary"]
    sid = skill(c,"庫存",scope="private",bot_id=bid)
    assert post(c,"bots/"+bid+"/memories",text="private-preference").is_success
    page.reload()
    page.locator('#details [data-task-action=agent-new]').click()
    page.locator('[name=goal]').fill("整理庫存")
    page.locator('[name=required]').fill("items.txt")
    assert page.locator("[name=skill_id]").input_value()==""
    assert "私人 · 庫存" in page.locator("[name=skill_id]").inner_text()
    submit = page.locator("#editor button[type=submit]")
    submit.click()
    page.locator('#work-content [data-task-action="start"]').click()
    assert page.locator('[name=auto_skills]').is_checked()
    assert not page.locator('[name=private_memory]').is_checked()
    page.locator('[name=agent_confirm]').check()
    page.locator('[name=private_memory]').check()
    assert not page.locator('[name=agent_confirm]').is_checked()
    page.locator('[name=agent_confirm]').check()
    p.replies = [action("load_skill",skill_id=sid,plan="逐項整理"),action("write_file",name="items.txt",text="2 items"),done()]
    submit.click()
    page.locator(".agent-output summary").click()
    assert page.locator(".agent-output pre").inner_text()=="2 items"
    assert "選用私人 Skill · 庫存 · v1" in page.locator("#work-content").inner_text()
    assert len(p.calls)==3 and b"private-preference" in p.calls[0].content


def test_restored_db_resyncs_owned_files_only(web,tmp_path):
    import sqlite3
    from contextlib import closing

    c = web[0]
    bid = team(c)["primary"]
    folder = tmp_path/"agents"/bid
    state = tmp_path/"state.sqlite3"
    saved = tmp_path/"copy.db"
    doc = folder/"AGENT.md"
    original = doc.read_text()
    with ws.connect(state) as db, closing(sqlite3.connect(saved)) as archive:
        db.backup(archive)
    assert post(c,"bots/"+bid,instructions="updated").is_success
    sid = skill(c,"rev",scope="private",bot_id=bid)
    unmanaged = folder/"workspace"/"unrelated.md"
    unmanaged.write_text("outside")
    assert (folder/"skills"/sid/"SKILL.md").is_file() and doc.read_text()=="updated"
    with closing(sqlite3.connect(saved)) as archive, closing(sqlite3.connect(state)) as db:
        archive.backup(db)
    library.initialize(state)
    assert doc.read_text()==original and not (folder/"skills"/sid/"SKILL.md").exists()
    assert unmanaged.read_text()=="outside"


def test_profile_edit_controls_chat_context_without_raw_disk_import(web,tmp_path):
    from test_workspace import chat

    c,p,*_ = web
    enable(web)
    bid,other = team(c)["members"]
    endpoint = "bots/"+bid+"/profile"
    assert post(c,endpoint,**(get(c,endpoint) | dict(agent="agent-style",memory="personal-new"))).is_success
    (tmp_path/"agents"/bid/"AGENT.md").write_text("untrusted-change")
    assert chat(c,bid).is_success and chat(c,other).is_success
    assert all(value in p.calls[0].content and value not in p.calls[1].content
               for value in (b"agent-style",b"personal-new"))
    assert b"untrusted-change" not in p.calls[0].content


def test_skill_selection_cannot_bypass_verification_or_repeat(web):
    c,p,*_=web
    enable(web)
    sid=skill(c,"workflow")
    for invalid in (done(),action("load_skill",skill_id=sid)):
        path=job(c)
        p.replies=[action("load_skill",skill_id=sid,plan="檢查"),invalid,done()]
        assert start(c,path,tools=[],rounds=3).is_success
        item=wait(c,path)
        assert item["status"]=="blocked" and not item["artifacts"]
    assert len(p.calls)==5
