"""Invites, visibility boundaries, addressed rounds and explicit Agent handoff."""
import json
from uuid import uuid4

import pytest

from app import operations, snapshots, tasks, workspace as ws
from test_agent import done, start, write
from test_drafts import page
from test_operations import team
from test_tasks import enable, get, post, wait


def linked(c, **changes):
    roster = team(c)
    args = dict(name="玩法會議", source_bot_id=roster["primary"], **roster)
    res = post(c, "rooms", **(args | changes))
    assert res.is_success, res.text
    return "rooms/" + res.json()["id"]


def send(c, room, **changes):
    args = dict(id=str(uuid4()), model="example", text="方向", revision=1, members=team(c)["members"])
    return post(c, room + "/messages", **(args | changes))


def run(c, room, **changes):
    res = send(c, room, **changes)
    assert res.is_success, res.text
    return wait(c, "tasks/" + res.json()["id"])


def context(call):
    return json.loads(json.loads(call.content)["input"][0]["content"])


def test_shared_history_is_explicit_frozen_and_scoped(web, tmp_path):
    c, p, *_ = web
    enable(web)
    lead = team(c)["primary"]
    a, b = team(c)["members"]
    with ws.connect(tmp_path / "state.sqlite3") as db:
        db.executemany("""INSERT INTO turns(id,bot_id,project,status,prompt,reply,model)
            VALUES(?,?,?,?,?,?,'example')""", [
                ("old", lead, "", "completed", "hidden-old", "old"),
                ("ok", lead, "", "completed", "share-this", "shared-reply"),
                ("bad", lead, "", "failed", "hidden-fail", "error"),
                ("other", lead, "Beta", "completed", "hidden-project", "other"),
                ("bot", a, "", "completed", "hidden-bot", "other")])
    assert post(c, "bots/"+lead+"/memories", text="hidden-note").is_success
    for ids in [["old"], ["bad"], ["other"], ["bot"], ["ok", "ok"]]:
        assert post(c, "rooms", name="拒絕", source_bot_id=lead, share_ids=ids,
                    **team(c)).status_code == 409
    private = linked(c)
    room = linked(c, share_ids=["ok"], members=[a])
    assert not p.calls and "shared-reply" not in str(get(c, "rooms"))
    assert len(get(c, "bots/"+lead)["discussions"]) == 2
    p.replies = ["one", "two", "three", "evidence", "conclusion", "new", "new-end", "ok", "finish"]
    run(c, private)
    assert b"share-this" not in p.calls[0].content
    run(c, room, members=[a])
    assert "shared-reply" in str(context(p.calls[3])["resources"]["history"])
    old_id = get(c, room)["rounds"][0]["id"]
    edit = dict(revision=1, members=[a, b], share_ids=[old_id])
    assert post(c, room+"/members", **edit).is_success
    assert post(c, room+"/members", **edit).status_code == 409
    assert send(c, room).status_code == 409
    assert send(c, room, revision=2, history_ids=[]).status_code == 409
    run(c, room, revision=2, members=[b])
    assert b"conclusion" in p.calls[5].content and b"share-this" not in p.calls[5].content
    assert post(c, room+"/members", revision=2, members=[a]).is_success
    assert send(c, room, revision=3, members=[b]).status_code == 422
    run(c, room, revision=3, members=[a])
    assert context(p.calls[7])["resources"]["history"] == []
    assert all(b"hidden-" not in call.content for call in p.calls)
    assert len(get(c, room)["rounds"]) == 3


def test_mentions_and_capped_debate_to_real_file(web, tmp_path):
    c, p, *_ = web
    enable(web)
    a, b = team(c)["members"]
    assert post(c, "bots/"+a, name="企畫", role="遊戲企畫").is_success
    assert post(c, "bots/"+b, name="美術 製作").is_success
    room = linked(c)
    for opts in [dict(text="@未知"), dict(text="@企畫部"), dict(rounds=6),
                 dict(request_limit=2), dict(rounds=True), dict(request_limit=17)]:
        assert send(c, room, **opts).status_code == 422
    assert not p.calls
    p.replies = ["草圖", "調整", "回應", "修訂", "決議製作卡片", write('{"card":1}'), done()]
    item = run(c, room, text="請@美術 製作、@企畫 @企畫 試試 a@b.com", rounds=4, request_limit=5)
    assert item["status"] == "completed" and item["requests"] == 5
    assert [s["bot_id"] for s in item["steps"]] == [b, a, b, a, team(c)["primary"]]
    assert "第 2 輪" in context(p.calls[2])["assignment"]
    assert [h["result"] for h in context(p.calls[2])["handoffs"]] == ["草圖", "調整"]
    assert get(c, room)["rounds"][0]["requests"] == 5
    args = dict(id=str(uuid4()), discussion_id=item["id"], goal="製作卡片", project="",
                bot_id=a, required="data.json")
    outsider = get(c, "bots")["bots"][-1]["id"]
    assert post(c, "agent-tasks", **(args | {"bot_id": outsider})).status_code == 409
    result = post(c, "agent-tasks", **args)
    assert result.is_success, result.text
    path = "tasks/"+args["id"]
    assert get(c, path)["status"] == "queued" and len(p.calls) == 5
    assert post(c, path+"/start", model="example", attempt=0).status_code == 403
    assert start(c, path).is_success
    task = wait(c, path)
    assert task["status"] == "completed" and (tmp_path/task["artifacts"][0]["path"]).is_file()
    assert context(p.calls[5])["resources"]["discussion"]["summary"] == "決議製作卡片"
    assert "草圖" not in str(context(p.calls[5]))
    assert post(c, room+"/members", revision=1, members=[a]).is_success
    assert post(c, "agent-tasks", **(args | {"id": str(uuid4())})).status_code == 409


def test_any_chat_host_and_stale_resume(web):
    c, p, *_ = web
    enable(web)
    a, b = team(c)["members"]
    for bid in [a,b]:
        assert post(c, "bots/"+bid, project="Game").is_success
    room = linked(c, source_bot_id=a, primary=a, members=[b], project="Game")
    assert post(c, room+"/members", revision=1, members=[team(c)["primary"]]).status_code == 409
    p.replies = ["主持人回覆", "ok", ""]
    single = run(c, room, text="@Research 請回答", members=[b])
    assert single["status"] == "completed" and single["requests"] == 1
    failed = run(c, room, members=[b], request_limit=2)
    assert failed["status"] != "completed"
    assert post(c, "tasks/"+failed["id"]+"/start", model="example", attempt=1).status_code == 409
    assert post(c, room+"/members", revision=1, members=[b]).is_success
    assert send(c, room, members=[b], revision=1).status_code == 409
    assert len(p.calls) == 3


@pytest.mark.parametrize("width", [1440, 390])
def test_invite_mention_edit_and_handoff_in_browser(web, page, width):
    c, p, *_ = web
    enable(web)
    roster = team(c)
    a, b = roster["members"]
    assert post(c, "bots/"+a, name="企畫", role="遊戲企畫").is_success
    assert post(c, "bots/"+b, name="美術製作", role="道具美術").is_success
    p.replies = ["這次以森林為主題", "選綠色", "要有辨識度", "加入星星", "加上光暈",
                 "綠底搭配星星", write('{"stars":3}'), done()]
    assert post(c, "bots/"+roster["primary"]+"/chat", model="example", text="設計道具",
                turn_id=str(uuid4())).is_success
    page.set_viewport_size({"width": width, "height": 844})
    c.app.state.check.welcome = False
    page.reload()
    page.locator('#text[placeholder*="Primary"]').wait_for()
    page.locator("#text").fill("保留的私聊草稿")
    submit = page.locator("#editor button[type=submit]")
    page.locator("#invite").click()
    page.locator("#editor [name=name]").fill("道具會議")
    page.locator(f'#editor [value="{a}"]').check()
    assert page.locator("#editor [name=share]").input_value() == "0"
    page.locator("#editor [name=share]").select_option("1")
    assert "森林" in page.locator("#share-preview").inner_text()
    submit.click()
    page.locator("[data-ops-action=members]").click()
    page.locator(f'#editor [value="{b}"]').check()
    page.locator("#editor [name=share]").select_option("1")
    submit.click()
    page.locator("#modal").wait_for(state="hidden")
    assert len(p.calls) == 1
    page.locator("#work-content [data-task-action=chat]").click()
    page.locator("#chat-rooms button").wait_for()
    assert page.locator("#text").input_value() == "保留的私聊草稿"
    page.locator("#chat-rooms button").click()
    page.locator("[data-ops-action=message]").click()
    field = page.locator("#editor [name=text]")
    field.fill("@企畫 請提案")
    assert "美術製作" not in page.locator("#team-models").inner_text()
    field.fill("@錯誤")
    submit.click()
    assert len(p.calls) == 1 and page.locator("#modal").is_visible()
    field.fill("@企畫 ")
    page.locator(".mentions button").get_by_text("@美術製作").click()
    assert field.input_value().strip() == "@企畫 @美術製作"
    field.press("End")
    field.press_sequentially("請討論森林道具的配色與圖案。")
    page.locator("#editor [name=rounds]").select_option("3")
    page.locator("#editor [name=request_limit]").fill("5")
    assert "2 輪" in page.locator("#discussion-cost").inner_text()
    assert not page.locator("#editor .error").is_visible()
    assert page.locator("#modal").evaluate("e=>e.scrollWidth<=e.clientWidth")
    submit.click()
    page.locator("[data-ops-action=convert]").wait_for()
    assert "第 2 輪" in page.locator(".round").inner_text()
    assert page.locator("#work-content").evaluate("e=>e.scrollWidth<=e.clientWidth")
    page.locator("[data-ops-action=convert]").click()
    assert "綠底" in page.locator("#modal .shared-preview").inner_text()
    page.locator("#editor [name=goal]").fill("交付道具設定")
    page.locator("#editor [name=required]").fill("data.json")
    submit.click()
    page.locator('#work-content [data-task-action="start"]').click()
    assert len(p.calls) == 6
    page.locator('[name="agent_confirm"]').check()
    submit.click()
    page.locator(".agent-output summary").click()
    assert page.locator(".agent-output pre").text_content() == '{"stars":3}'
    assert len(p.calls) == 8
    page.locator('#work-content [data-task-action="rooms"]').click()
    page.get_by_role("button", name="自主任務 1 · 已完成").click()
    page.locator(".agent-output summary").wait_for()


def test_legacy_room_and_restricted_resume(web, tmp_path):
    c, p, *_ = web
    a, b = team(c)["members"]
    rid = str(uuid4())
    with ws.connect(tmp_path / "state.sqlite3") as db:
        roster = [dict(row) for row in db.execute("SELECT id,name,role FROM bots ORDER BY rowid LIMIT 3")]
        db.execute("INSERT INTO rooms VALUES(?,?,?,?)", (rid, "舊會議", "", json.dumps(roster)))
    room = "rooms/"+rid
    assert get(c, room)["revision"] == 0
    enable(web)
    p.replies = ["討論結果", "old-summary", "", "new-result", "draft"]
    old = run(c, room, revision=0, text="@Research 發言")
    assert len(old["steps"]) == 2
    with ws.connect(tmp_path / "state.sqlite3") as db:
        db.execute("UPDATE tasks SET resources=? WHERE id=?", ('{"history":[]}', old["id"]))
    assert post(c, room+"/members", revision=0, members=[a, b], share_ids=[old["id"]]).is_success
    blocked = run(c, room, text="@Engineer 請建議", request_limit=2)
    path = "tasks/"+blocked["id"]
    assert blocked["requests"] == 1 and b"old-summary" in p.calls[-1].content
    tasks.initialize(tmp_path / "state.sqlite3")
    operations.initialize(tmp_path / "state.sqlite3")
    assert post(c, path+"/start", model="example", attempt=1).is_success
    result = wait(c, path)
    assert result["requests"] == 2 and result["status"] == "blocked"
    assert "請求上限" in result["error"] and len(p.calls) == 4
    assert post(c, path+"/start", model="example", attempt=2).status_code == 409
    assert post(c, "usage", daily=0, per_task=1, bots={}).is_success
    pending = run(c, room, members=[a], request_limit=4)
    assert pending["status"] == "blocked" and pending["requests"] == 1
    assert post(c, room+"/members", revision=1, members=[b]).is_success
    assert post(c, "tasks/"+pending["id"]+"/start", model="example", attempt=1).status_code == 409
    assert len(p.calls) == 5


def test_running_invite_is_refused_and_cancel_stops_debate(web, monkeypatch):
    import asyncio
    import threading
    c = web[0]
    enable(web)
    room = linked(c)
    started = []
    ready = threading.Event()

    async def hold(body):
        started.append(body)
        yield {"delta": "討論中"}
        ready.set()
        await asyncio.Event().wait()

    monkeypatch.setattr(c.app.state.check, "stream", hold)
    res = send(c, room, rounds=5)
    path = "tasks/"+res.json()["id"]
    assert ready.wait(3)
    assert post(c, room+"/members", revision=1, members=team(c)["members"][:1]).status_code == 409
    assert post(c, path+"/cancel").is_success
    assert wait(c, path)["status"] == "cancelled"
    assert len(started) == 1 and get(c, room)["history"] == []
    assert post(c, "agent-tasks", id=str(uuid4()), discussion_id=res.json()["id"], project="",
                goal="禁止轉交取消的討論", bot_id=team(c)["primary"]).status_code == 409


def test_snapshot_preserves_host_visibility_and_budget(web, tmp_path):
    c, p, *_ = web
    lead = team(c)["primary"]
    with ws.connect(tmp_path / "state.sqlite3") as db:
        db.execute("""INSERT INTO turns(id,bot_id,status,prompt,reply,model)
                     VALUES('big',?,'completed','hidden',?,'example')""", (lead, "樹"*13000))
    room = linked(c, share_ids=["big"])
    enable(web)
    p.replies = ["one", "two", "three"]
    item = run(c, room)
    assert context(p.calls[0])["resources"]["history"] == [{"name":"Primary", "text":"樹"*12000}]
    stage = tmp_path / "snapshot"
    snapshots.capture(tmp_path, stage)
    assert post(c, room+"/members", revision=1, members=team(c)["members"][:1]).is_success
    assert get(c, room)["history"] == []
    snapshots.restore(tmp_path, stage)
    restored = get(c, room)
    assert restored["source_bot_id"] == lead and restored["revision"] == 1
    assert restored["history"][-1]["id"] == item["id"]
    assert restored["rounds"][0]["requests"] == 3
