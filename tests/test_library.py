import json
import time
from uuid import uuid4

import pytest

from app import library
from app.main import ORIGIN


def post(client, endpoint, **data):
    return client.post("/api/"+endpoint, json=data,
                       headers={"Origin": ORIGIN, "X-CSRF": client.app.state.check.csrf})


def get(client, endpoint, **params):
    response = client.get("/api/"+endpoint, params=params)
    assert response.is_success, response.text
    return response.json()


def teams(c):
    bots = get(c, "bots")["bots"]
    for bot, project in zip(bots, ["A", "A", "a", ""]):
        assert post(c, "bots/"+bot["id"], project=project).is_success
    return {"primary": bots[0]["id"], "members": [bots[1]["id"]], "project": "A", "goal": "列出驗證步驟"}


def test_skill_reuse_and_files_frozen_at_queue_time(web, tmp_path):
    c, provider, _, _, login = web
    team = teams(c)
    skill = post(c, "library/skills", name="驗證", instructions="verify-each-step").json()
    doc = post(c, "library/files", project="A", name="需求.md", text="  literal content\n").json()
    post(c, "library/files", project="A", name="other.md", text="unselected")
    post(c, "library/files", project="a", name="需求.md", text="other-project")
    team.update(skill_id=skill["id"], file_ids=[doc["id"]])
    paths = []
    for _ in range(2):
        result = post(c, "tasks", id=str(uuid4()), **team)
        assert result.is_success, result.text
        paths.append("tasks/"+result.json()["id"])
    skey, fkey = "library/skills/"+skill["id"], "library/files/"+doc["id"]
    assert post(c, skey, name="驗證", instructions="changed", version=1).json()["version"] == 2
    assert post(c, skey, name="驗證", instructions="outdated", version=1).status_code == 409
    assert post(c, skey+"/status", version=2, enabled=False).is_success
    assert post(c, "tasks", id=str(uuid4()), **team).status_code == 409
    assert post(c, fkey, project="A", name="需求.md", text="new-file", version=1).is_success
    assert post(c, fkey+"/delete", project="A", version=1).status_code == 409
    assert post(c, fkey+"/delete", project="A", version=2).is_success
    library.initialize(tmp_path/"state.sqlite3")
    assert [s["instructions"] for s in get(c, skey)] == ["changed", "verify-each-step"]
    assert not get(c, "library")["skills"][0]["enabled"]
    assert not provider.calls
    login()
    assert post(c, "enable", credits=True, purchase=True).is_success
    expected = {"skill": {"name": "驗證", "instructions": "verify-each-step", "version": 1},
                "files": [{"name": "需求.md", "version": 1, "text": "  literal content\n"}]}
    for path in paths:
        assert get(c, path)["resources"] == expected
        provider.replies = ['{"steps":[{"bot":1,"goal":"check","depends_on":[]}]}', "checked", "done"]
        assert post(c, path+"/start", model="example", attempt=0).is_success
        end = time.monotonic()+4
        while get(c, path)["status"] == "running" and time.monotonic() < end:
            time.sleep(0.01)
        assert get(c, path)["status"] == "completed"
    assert len(provider.calls) == 6
    for req in provider.calls:
        context = json.loads(json.loads(req.content)["input"][0]["content"])
        assert context["resources"] == expected
    assert post(c, skey+"/status", version=2, enabled=True).is_success
    assert post(c, "tasks", id=str(uuid4()), **team).status_code == 404
    team["file_ids"] = []
    tid = post(c, "tasks", id=str(uuid4()), **team).json()["id"]
    assert get(c, "tasks/"+tid)["resources"] == {"skill": {"name": "驗證", "instructions": "changed", "version": 2}}


def test_project_isolation_and_attachment_limits(web):
    c = web[0]
    team = teams(c)
    file_ids = []
    for i in range(4):
        result = post(c, "library/files", name=f"{i}.txt", project="A", text="x"*6000)
        assert result.is_success
        file_ids.append(result.json()["id"])
    catalog = get(c, "library", project="A")
    assert len(catalog["files"]) == 4 and all("text" not in f for f in catalog["files"])
    assert not get(c, "library", project="a")["files"] and not get(c, "library")["files"]
    key = "library/files/"+file_ids[0]
    assert c.get("/api/"+key, params={"project":"a"}).status_code == 404
    assert post(c, key, name="other.txt", project="a", version=1, text="wrong").status_code == 409
    assert post(c, key+"/delete", project="a", version=1).status_code == 409
    assert get(c, key, project="A")["text"] == "x"*6000
    assert post(c, "library/files", project="unknown", name="x.txt", text="x").status_code == 409
    wrong = post(c, "library/files", project="a", name="x.txt", text="wrong").json()["id"]
    for ids in ([wrong], file_ids, file_ids[:3], [file_ids[0]]*2):
        assert post(c, "tasks", id=str(uuid4()), file_ids=ids, **team).status_code in (404, 422)
    assert post(c, "tasks", id=str(uuid4()), file_ids=file_ids[:2], **team).is_success
    for bid in [team["primary"], *team["members"]]:
        assert post(c, "bots/"+bid, project="").is_success
    assert c.get("/api/"+key, params={"project":"A"}).status_code == 409
    team.update(project="")
    assert post(c, "tasks", id=str(uuid4()), file_ids=file_ids[:1], **team).status_code == 409
    result = post(c, "tasks", id=str(uuid4()), **team)
    assert get(c, "tasks/"+result.json()["id"])["resources"] == {}


@pytest.mark.parametrize("patch", [
    {"name":"../file.txt"}, {"name":r"dir\file.txt"}, {"name":".env.txt"}, {"name":"image.png"},
    {"text":"abc\0def"}, {"text":"  "}, {"text":"x"*8001}, {"project":""}, {"url":"file:///tmp"},
])
def test_files_validate_before_storage(web, patch):
    c = web[0]
    teams(c)
    data = {"project":"A", "name":"readme.txt", "text":"hello"} | patch
    assert post(c, "library/files", **data).status_code == 422
    assert not get(c, "library", project="A")["files"]


def test_template_is_allowlisted_and_creates_independent_bot(web):
    c = web[0]
    team = teams(c)
    original = "bots/"+team["members"][0]
    assert post(c, original, instructions="internal", group_name="team", pinned=True).is_success
    assert post(c, original+"/memories", text="private facts").is_success
    public = {"format":"doremi.bot.v1", "name":"New Research", "role":"分析", "instructions":"核對來源"}
    assert post(c, "library/templates/validate", **public).json() == public
    for patch in ({"format":"future"}, {"project":"A"}, {"memories":[]}, {"is_primary":True},
                  {"instructions":"API_KEY=sample"}, {"name":"Bearer example"}, {"role":"密碼：abc"},
                  {"access_token":"demo"}, {"tools":["shell"]}):
        for route in ("validate","import"):
            assert post(c, "library/templates/"+route, **(public | patch)).status_code == 422
    assert len(get(c, "bots")["bots"]) == 4
    bid = post(c, "library/templates/import", **public).json()["id"]
    assert post(c, "library/templates/import", **public).status_code == 409
    result = get(c, "bots/"+bid)
    assert not result["memories"] and not result["turns"]
    bot = result["bot"]
    assert not bot["is_primary"] and not bot["pinned"] and bot["status"] == "active"
    assert bot["group_name"] == bot["project"] == ""
    assert {key:bot[key] for key in ("name","role","instructions")} == {
        "name":"New Research", "role":"分析", "instructions":"核對來源"}


def test_skill_invalid_input_and_conflicts_leave_history_unchanged(web):
    c = web[0]
    path = "library/skills"
    data = {"name": "Review", "instructions": "verify"}
    assert c.post("/api/"+path, json=data, headers={"Origin": ORIGIN}).status_code == 403
    for patch in ({"instructions": " "}, {"instructions": "x"*4001}, {"name": "\0"}, {"enabled": True}):
        assert post(c, path, **(data | patch)).status_code == 422
    assert not get(c, "library")["skills"]
    sid = post(c, path, **data).json()["id"]
    assert post(c, path, name="review", instructions="other").status_code == 409
    assert post(c, path, name="Other", instructions="other").is_success
    key = path+"/"+sid
    assert post(c, key, name="Other", instructions="revision", version=1).status_code == 409
    assert post(c, key+"/status", enabled="false", version=1).status_code == 422
    assert post(c, key+"/status", enabled=False, version=2).status_code == 409
    assert [v["instructions"] for v in get(c, key)] == ["verify"]
    assert all(s["enabled"] for s in get(c, "library")["skills"])
