"""Grok transfer fixtures contain synthetic data only."""
import json

import pytest

from app import workspace as ws
from test_library import get, post

BASE = "library/grok/"
A = {"name":"Primary", "role":"規劃", "instructions":"列出步驟",
     "memories":[{"category":"偏好", "text":"按日期排列"}]}
B = {"name":"助理乙", "role":"研究", "memories":None}


def export(*agents, coverage="partial", **changes):
    return json.dumps(dict(format="doremi.grok.v1", agent_count=len(agents),
                           coverage=coverage, agents=agents) | changes, ensure_ascii=False)


def preview(c, text):
    r = post(c, BASE+"preview", text=text)
    assert r.is_success, r.text
    return r.json()


def commit(c, text, plan):
    return post(c, BASE+"import", text=text, digest=plan["digest"], confirmed=True)


def test_preview_import_supplement_and_repeat(web, tmp_path):
    from app import grok
    c,p,*_ = web
    before = get(c,"bots")["bots"]
    text = "\ufeff```json\n"+export(A,B)+"\n```"
    plan = preview(c,text)
    assert plan["agent_count"] == plan["created"] == 2 and plan["added"] == 1
    assert plan["missing"] == 1 and plan["coverage"] == "partial"
    assert plan["agents"][0]["target"] == "Primary (Grok)"
    assert get(c,"bots")["bots"] == before
    for confirmation in (False,1,"true"):
        assert post(c,BASE+"import",text=text,digest=plan["digest"],confirmed=confirmation).status_code in (403,422)
    assert commit(c,export(A),plan).status_code == 409
    assert get(c,"bots")["bots"] == before
    result = commit(c,text,plan).json()
    a,b = result["ids"]
    assert len(get(c,"bots")["bots"]) == 6
    assert not get(c,"bots/"+before[0]["id"])["memories"]
    detail = get(c,"bots/"+a)
    assert detail["memories"][0]["text"] == "按日期排列"
    assert detail["bot"]["instructions"] == A["instructions"] and not detail["bot"]["is_primary"]
    assert detail["bot"]["project"] == "" and not detail["turns"]
    assert not get(c,"bots/"+b)["memories"]
    assert commit(c,text,plan).status_code == 409
    grok.initialize(tmp_path/"state.sqlite3")
    repeated = preview(c,text)
    assert repeated["created"] == repeated["added"] == 0
    assert commit(c,text,repeated).json()["ids"] == [a,b]
    assert post(c,"bots/"+b,name="已改名",instructions="保留本機").is_success
    supplement = export(dict(B,instructions="不覆蓋",memories=[{"text":"乙的資料"}]*2),coverage="single")
    extra = preview(c,supplement)
    assert extra["created"] == 0 and extra["added"] == 1
    assert extra["agents"][0]["target"] == "已改名"
    assert commit(c,supplement,extra).json()["ids"] == [b]
    assert get(c,"bots/"+b)["bot"]["instructions"] == "保留本機"
    assert not p.requests and get(c,"usage")["used"] == 0
    web[-1]()
    assert post(c,"enable",credits=True,purchase=True).is_success
    from test_limits import chat
    chat(c,a)
    chat(c,b)
    texts = [req.content.decode() for req in p.calls]
    assert "乙的資料" not in texts[0] and "按日期排列" in texts[0]
    assert "乙的資料" in texts[1] and "按日期排列" not in texts[1]


@pytest.mark.parametrize("text", [
    export(A,agent_count=2),export(A,agent_count=True),export(A,coverage="guess"),
    export(A,B,coverage="single"),export(A,dict(A,name="primary")),
    export(dict(A,project="共用")),export(dict(A,is_primary=True)),export(dict(A,tools=["run"])),
    export(dict(A,memories=[{"text":"x","scope":"global"}])),
    export(dict(A,memories=[{"text":"x"*1001}])),
    export(dict(A,memories=[{"text":"密碼：test-value"}])),
    export(dict(A,instructions="API_KEY=sample")),export(dict(A,role=" ")),
    export(A,format="unknown"),export(A,agent_count=1.0),export(A)[:-1],
    export(A).replace('"agents":','"agents":[], "agents":'),"說明"+export(A),
    export(A)+'\n'+export(B),export(A,notes="extra"),export(B,dict(A,memories=[{"text":str(i)*1000} for i in range(9)])),
])
def test_reject_bad_documents_without_partial_writes_or_echo(web,text):
    c,p,*_ = web
    for route, kwargs in (("preview",{}),("import",dict(confirmed=True,digest="a"*64))):
        response = post(c, BASE+route, text=text, **kwargs)
        assert response.status_code == 422
        assert "test-value" not in response.text and "API_KEY=sample" not in response.text
    assert len(get(c,"bots")["bots"]) == 4 and not p.requests


def test_changed_target_and_overflow_leave_entire_batch_untouched(web):
    c=web[0]
    raw=export(B)
    bid=commit(c,raw,preview(c,raw)).json()["ids"][0]
    raw=export(A,dict(B,memories=[{"text":"later"}]))
    plan=preview(c,raw)
    assert post(c,"bots/"+bid,name="改名").is_success
    assert commit(c,raw,plan).status_code == 409
    for i in range(8):
        assert post(c,"bots/"+bid+"/memories",text=str(i)*1000).is_success
    assert post(c,BASE+"preview",text=raw).status_code == 422
    assert commit(c,raw,plan).status_code == 422
    assert len(get(c,"bots")["bots"]) == 5 and len(get(c,"bots/"+bid)["memories"]) == 8


def test_deleted_mapping_and_failed_write_rollback(web, monkeypatch):
    c=web[0]
    text=export(B,A)
    plan=preview(c,text)
    from fastapi import HTTPException
    def fail(*args):
        raise HTTPException(409,"模擬第二位寫入失敗")
    with monkeypatch.context() as m:
        m.setattr(ws,"save_memory",fail)
        assert commit(c,text,plan).status_code == 409
    assert len(get(c,"bots")["bots"]) == 4
    bid=commit(c,text,plan).json()["ids"][0]
    assert post(c,"bots/"+bid,status="archived").is_success
    assert post(c,"bots/"+bid+"/delete",confirm=B["name"]).is_success
    assert preview(c,text)["created"] == 1
    assert preview(c,export())["agent_count"] == 0
    assert preview(c,export(dict(A,memories=[])))["missing"] == 0


def test_imported_inventory_shows_current_counts_without_contents(web):
    c,p,*_ = web
    assert get(c,"library/grok") == []
    text=export(A,B)
    a,b=commit(c,text,preview(c,text)).json()["ids"]
    assert post(c,"bots/"+a+"/memories",text="local-only").is_success
    assert post(c,"bots/"+b+"/memories",scope="global",text="global").is_success
    assert post(c,"bots/"+b,name="乙").is_success
    assert get(c,"library/grok") == [
        dict(id=a,source="Primary",target="Primary (Grok)",count=2),
        dict(id=b,source="助理乙",target="乙",count=0)]
    assert not p.requests


def test_bundled_prompts_use_importable_examples(web):
    c,p,*_ = web
    for name, n in (("roster",2),("agent",1)):
        r=c.get("/static/grok-"+name+".txt")
        assert r.is_success
        text=next(line for line in r.text.splitlines() if line.startswith("{"))
        assert preview(c,text)["agent_count"] == n
    assert not p.requests
