"""Exercise the real HTTP client against an isolated, SHA-checked GitHub fixture."""

import base64
import hashlib
import json
import time
from uuid import uuid4

import httpx
import pytest
from fastapi.testclient import TestClient
from test_drafts import page as page  # noqa: PLC0414
from test_library import get, post

from app import github
from app import workspace as ws
from app.main import ORIGIN, create_app

PREFIX = "sync/github/"
TOKEN = "github_pat_" + uuid4().hex
PASSWORD = uuid4().hex
CONFIG = {"name": "bot-sync", "token": TOKEN, "password": PASSWORD, "mode": "join"}


class PrivateRepo:
    def __init__(self):
        self.files = {}
        self.calls = []
        self.properties = {}
        self.empty = False
        self.rewritten = False
        self.race = False
        self.other = False
        self.on_put = None

    @property
    def head(self):
        return list(self.files)[-1]

    def __call__(self, req):
        assert req.url.host == "api.github.com" and req.headers["authorization"] == "Bearer " + TOKEN
        path = req.url.path
        data = json.loads(req.content or "{}")
        self.calls.append((req.method, path, data))
        user = {"login": "alice", "id": 42, "type": "User"}
        if path == "/user":
            return httpx.Response(200, json=user)
        if path == "/user/repos":
            assert req.method == "POST" and data == {"name": "bot-sync", "private": True, "auto_init": True}
            return httpx.Response(201, json={"private": True})
        root = "/repos/alice/bot-sync"
        if path == root:
            return httpx.Response(
                200,
                json={
                    "owner": user,
                    "id": 99,
                    "full_name": "alice/bot-sync",
                    "private": True,
                    "visibility": "private",
                    "default_branch": "stable",
                    "fork": False,
                    "disabled": False,
                    "archived": False,
                }
                | self.properties,
            )
        if path == root + "/branches" and self.empty:
            return httpx.Response(200, json=[])
        if path == root + "/contents/":
            if self.empty and not self.files:
                return httpx.Response(404)
            return httpx.Response(
                200,
                json=[{"type": "file", "path": ("main.py" if self.other else "README.md")}]
                + ([{"type": "file", "path": github.FILE}] if self.files else []),
            )
        if path.startswith(root + "/compare/"):
            base, head = path.rsplit("/", 1)[1].split("...")
            assert base in self.files and head in self.files
            return httpx.Response(
                200, json={"merge_base_commit": {"sha": "0" * 40 if self.rewritten else base}}
            )
        if path == root + "/commits":
            assert req.url.params["sha"] == "stable" and req.url.params["path"] == github.FILE
            return httpx.Response(
                200,
                json=[
                    {"sha": key, "commit": {"committer": {"date": "2026-06-01T10:15:00Z"}}}
                    for key in reversed(self.files)
                ][: int(req.url.params["per_page"])],
            )
        assert path == root + "/contents/" + github.FILE
        if req.method == "GET":
            return httpx.Response(200, json=self.files[req.url.params["ref"]])
        assert req.method == "PUT" and data["branch"] == "stable"
        if self.race or data.get("sha") != (self.files[self.head]["sha"] if self.files else None):
            return httpx.Response(409, json={"error": TOKEN})
        if self.on_put:
            self.on_put()
        raw = base64.b64decode(data["content"], validate=True)
        blob = hashlib.sha1(f"blob {len(raw)}\0".encode() + raw).hexdigest()
        commit = hashlib.sha1((blob + str(len(self.files))).encode()).hexdigest()
        self.files[commit] = {
            "type": "file",
            "sha": blob,
            "encoding": "base64",
            "size": len(raw),
            "content": base64.encodebytes(raw).decode(),
        }
        return httpx.Response(
            201 if len(self.files) == 1 else 200, json={"commit": {"sha": commit}, "content": {"sha": blob}}
        )


@pytest.fixture
def remote(web):
    r = PrivateRepo()
    web[0].app.state.center.github.http = httpx.AsyncClient(transport=httpx.MockTransport(r))
    yield r
    web[0].portal.call(web[0].app.state.center.github.http.aclose)


@pytest.fixture
def second(remote, tmp_path):
    path = tmp_path / "another-host"
    path.mkdir()
    with TestClient(create_app(path, httpx.MockTransport(remote)), base_url=ORIGIN) as client:
        yield client


def call(c, action, **kwargs):
    response = post(c, PREFIX + action, **kwargs)
    assert response.is_success, response.text
    return response.json()["github"]


def initialize(c, bots=None, shared=True, auto=True):
    return call(
        c,
        "connect",
        **(
            CONFIG
            | {
                "mode": "initialize",
                "scope": {"bots": bots, "shared": shared},
                "repeat": PASSWORD,
                "auto": auto,
            }
        ),
    )


def join(c):
    status = call(c, "connect", **CONFIG)
    assert status["joining"] and not status["due"]
    return call(
        c, "run", review=status["review"], choices={str(i): "remote" for i in range(status["conflicts"])}
    )


def bot(c, name="Primary"):
    bid = next(b["id"] for b in get(c, "bots")["bots"] if b["name"] == name)
    return "bots/" + bid


def test_two_way_auto_merge_and_local_only_state(web, remote, second, tmp_path):
    a, b = web[0], second
    first, other = bot(a), bot(b)
    assert first != other
    assert post(a, first, project="旅遊").is_success
    for scope in ["private", "project", "global"]:
        assert post(
            a,
            first + "/memories",
            scope=scope,
            project="旅遊" if scope == "project" else "",
            text=scope + "記憶",
        ).is_success
        assert post(
            a,
            "library/skills",
            scope=scope,
            name="查核",
            instructions=scope + "查核",
            project="旅遊" if scope == "project" else "",
            bot_id=first[5:] if scope == "private" else "",
        ).is_success
    with ws.connect(tmp_path / "state.sqlite3") as db:
        db.execute(
            "INSERT INTO turns(id,bot_id,prompt,reply,status,model) VALUES(?,?,?,?,?,?)",
            ("local", first[5:], "local-chat", "local-reply", "done", "local-model"),
        )
        db.execute("UPDATE bots SET preferred_model='per-bot' WHERE id=?", (first[5:],))
        db.execute("INSERT INTO model_preference VALUES(1,'default-model')")
    initial = initialize(a)
    assert initial["head"] == remote.head
    assert join(b)["head"] == initial["head"]
    assert other == bot(b)
    detail = get(b, other)
    assert not detail["turns"] and detail["bot"]["preferred_model"] == "per-bot"
    for field in ["memories", "project_memories", "global_memories"]:
        assert len(detail[field]) == 1
    folder = tmp_path / "another-host/agents" / other[5:]
    assert "private記憶" in (folder / "MEMORY.md").read_text()
    assert len(list((tmp_path / "another-host/agents").rglob("SKILL.md"))) == 3
    assert "local-chat" not in str(b.app.state.center.github.base)
    assert post(a, first, instructions="local A").is_success
    assert post(b, other + "/memories", text="local B").is_success
    center = a.app.state.center
    a.portal.call(center.tick, int(time.time()))
    assert len(remote.files) == 2
    b.portal.call(b.app.state.center.tick, int(time.time()) + 61)
    assert len(remote.files) == 3 and (folder / "AGENT.md").read_text() == "local A"
    a.portal.call(center.tick, int(time.time()) + 61)
    assert get(a, first)["memories"][0]["text"] == "local B"
    assert len(remote.files) == 3
    assert call(a, "run")["head"] == remote.head and len(remote.files) == 3
    for file in remote.files.values():
        data = base64.b64decode(file["content"])
        assert all(
            t.encode() not in data for t in (TOKEN, PASSWORD, "local A", "local B", "local-chat", "旅遊")
        )
    saved = (tmp_path / "github-sync.json").read_text()
    assert all(
        t not in saved + str(get(a, "sync")) for t in (TOKEN, PASSWORD, "local A", "local B", "local-chat")
    )
    assert not web[1].calls


def test_conflict_both_choices_and_stale_review(web, remote, second):
    a, b = web[0], second
    initialize(a)
    join(b)
    for c, value in [(a, "A"), (b, "B")]:
        assert post(c, bot(c), instructions=value, role=value).is_success
    call(a, "run")
    b.portal.call(b.app.state.center.tick, int(time.time()) + 62)
    status = get(b, "sync")["github"]
    assert status["conflicts"] == 2 and not status["due"] and len(remote.files) == 2
    assert post(b, bot(b), instructions="new").is_success
    assert (
        post(b, PREFIX + "run", review=status["review"], choices={"0": "remote", "1": "local"}).status_code
        == 409
    )
    review = get(b, PREFIX + "review")
    assert review["conflicts"][1]["local"] == "new"
    assert post(b, PREFIX + "run", review=review["review"], choices={}).status_code == 409
    final = call(b, "run", review=review["review"], choices={"0": "remote", "1": "local"})
    assert not final["conflicts"] and final["due"] and len(remote.files) == 3
    call(a, "run")
    for c in (a, b):
        detail = get(c, bot(c))["bot"]
        assert detail["role"] == "A" and detail["instructions"] == "new"


def test_rollback_is_new_commit_and_checks_dirty_head(web, remote, second):
    a, b = web[0], second
    old = initialize(a)["head"]
    join(b)
    assert post(a, bot(a), instructions="revised").is_success
    created = post(a, "bots", name="Reviewer").json()["id"]
    latest = call(a, "run")["head"]
    call(b, "run")
    history = call(a, "history")["history"]
    assert [h["id"] for h in history] == [latest, old]
    options = {"version": old, "head": latest, "confirm": old[:8]}
    assert post(a, PREFIX + "revert", **(options | {"confirm": "xxx"})).status_code == 409
    assert post(a, bot(a), instructions="dirty").is_success
    assert post(a, PREFIX + "revert", **options).status_code == 409
    assert post(a, bot(a), instructions="revised").is_success
    new = call(a, "revert", **options)["head"]
    assert new != old and new != latest and len(remote.files) == 3
    assert post(b, PREFIX + "revert", **options).status_code == 409
    call(b, "run")
    for c in (a, b):
        assert get(c, "bots/" + created)["bot"]["status"] == "archived"
        assert get(c, bot(c))["bot"]["instructions"] != "revised"
        call(c, "run")
    assert len(remote.files) == 3
    call(b, "revert", version=latest, head=new, confirm=latest[:8])
    call(a, "run")
    assert get(a, "bots/" + created)["bot"]["status"] == "active"


def test_selection_reconnect_and_credential_guards(web, remote, second):
    a, b = web[0], second
    assert post(a, bot(a, "QA"), instructions="excluded").is_success
    assert post(a, bot(a) + "/memories", scope="global", text="excluded").is_success
    initialize(a, bots=[bot(a)[5:]], shared=False)
    assert "excluded" not in str(a.app.state.center.github.base)
    assert post(b, PREFIX + "connect", **(CONFIG | {"password": PASSWORD + "wrong"})).status_code == 409
    assert not get(b, "sync")["github"]["repo"]
    join(b)
    assert get(b, bot(b, "QA"))["bot"]["instructions"] != "excluded"
    assert not get(b, bot(b))["global_memories"]
    call(b, "disconnect")
    assert post(a, bot(a), name="Main").is_success
    call(a, "run")
    assert not call(b, "connect", **CONFIG)["joining"]
    assert bot(b, "Main")
    assert not get(b, "sync")["email"]
    assert not call(a, "auto", enabled=False)["due"]
    assert call(a, "auto", enabled=True)["due"]
    call(a, "disconnect")
    response = post(a, PREFIX + "connect", **(CONFIG | {"name": "../bad"}))
    assert response.status_code == 422 and TOKEN not in response.text and PASSWORD not in response.text
    assert a.post("/api/" + PREFIX + "connect", json=CONFIG, headers={"Origin": ORIGIN}).status_code == 403


def test_private_only_create_cas_failure_and_pause(web, remote):
    c = web[0]
    create = CONFIG | {"mode": "create", "repeat": PASSWORD, "scope": {"bots": None, "shared": True}}
    for invalid in (
        {"private": False},
        {"archived": True},
        {"fork": True},
        {"owner": {"type": "User", "id": 123}},
    ):
        remote.properties = invalid
        assert post(c, PREFIX + "connect", **(create | {"mode": "initialize"})).status_code == 409
    remote.properties = {}
    remote.other = True
    assert post(c, PREFIX + "connect", **(create | {"mode": "initialize"})).status_code == 409
    assert not remote.files
    remote.other = False
    call(c, "connect", **create)
    assert any(path == "/user/repos" for _, path, _ in remote.calls)
    assert post(c, bot(c), instructions="unpublished").is_success
    remote.race = True
    result = post(c, PREFIX + "run")
    assert result.status_code == 409 and TOKEN not in result.text
    assert not get(c, "sync")["github"]["due"] and len(remote.files) == 1
    remote.race = False
    remote.properties = {"id": 101}
    assert post(c, PREFIX + "run").status_code == 409
    remote.properties = {"visibility": "public"}
    assert post(c, PREFIX + "run").status_code == 409
    assert get(c, bot(c))["bot"]["instructions"] == "unpublished"
    assert len(remote.files) == 1


@pytest.mark.parametrize("width", [1440, 390])
def test_github_center_browser(web, remote, second, page, width):
    c = web[0]
    page.set_viewport_size({"width": width, "height": 900})
    if width < 680:
        page.locator('main [data-action="menu"]').click()
    page.locator('[data-task-action="sync"]').click()

    def action(key):
        page.locator(f'[data-sync-action="github/{key}"]').first.click()

    def submit():
        page.locator("#editor button[type=submit]").click()
        page.locator("#modal").wait_for(state="hidden")

    def connect(mode):
        action("connect")
        page.locator("#editor [name=mode]").select_option(mode)
        page.locator("#editor [name=name]").fill(CONFIG["name"])
        page.locator("#editor [name=token]").fill(TOKEN)
        page.locator("#editor [name=password]").fill(PASSWORD)
        if mode != "join":
            page.locator("#editor [name=repeat]").fill(PASSWORD)
            page.locator("#editor [name=scope]").select_option("selected")
            page.locator("#gh-bots input").first.check()
            page.locator("#editor [name=shared]").check()
        submit()

    connect("initialize")
    page.locator(".github", has_text="alice/bot-sync").wait_for()
    assert page.locator("#editor [name=token]").count() == 0
    first = remote.head
    join(second)
    assert post(second, bot(second), instructions="遠端修改").is_success
    call(second, "run")
    assert post(c, bot(c), instructions="本機修改 <input name=evil>").is_success
    action("run")
    page.locator(".github", has_text="1 項衝突").wait_for()
    action("review")
    assert page.locator(".gh-conflict input").count() == 0
    assert page.locator(".gh-conflict").evaluate("el=>el.scrollWidth<=el.clientWidth")
    page.locator(".gh-conflict select").select_option("remote")
    submit()
    assert get(c, bot(c))["bot"]["instructions"] == "遠端修改"
    action("history")
    page.locator(".github .sync-version").first.wait_for()
    assert page.locator("#work-content").evaluate("el=>el.scrollWidth<=el.clientWidth")
    assert page.locator('[data-sync-action="connect"]').is_visible()
    action("revert")
    page.locator("#editor [name=confirm]").fill(first[:8])
    submit()
    assert len(remote.files) == 3
    action("auto")
    page.locator(".github", has_text="已停用").wait_for()
    action("disconnect")
    submit()
    assert not get(c, "sync")["github"]["repo"]
    (c.app.state.center.github.cache).unlink()
    connect("join")
    action("review")
    page.locator("#editor", has_text="本機 · Primary").wait_for()
    submit()
    assert get(c, "sync")["github"]["head"] == remote.head


def test_both_hosts_create_matching_names_and_rename(web, remote, second):
    a, b = web[0], second
    initialize(a)
    join(b)
    ids = []
    for c, val in ((a, "one"), (b, "two")):
        created = post(c, "bots", name="Editor", instructions=val).json()["id"]
        skill = post(c, "library/skills", name="Review", instructions=val).json()["id"]
        ids.append((created, skill))
    call(a, "run")
    result = call(b, "run")
    assert result["conflicts"] == 2
    call(b, "run", review=result["review"], choices={"0": "remote", "1": "local"})
    call(a, "run")
    for (bid, sid), c in zip(ids, [a, b]):
        assert get(c, "bots/" + bid)["bot"]["instructions"] == "one"
        assert get(c, "library/skills/" + sid)[0]["instructions"] == "two"
    assert post(b, "bots/" + ids[1][0], name="New Editor").is_success
    call(b, "run")
    call(a, "run")
    assert bot(a, "New Editor")[5:] == ids[0][0]


def test_rewritten_history_and_modified_ciphertext_stop(web, remote, second):
    a, b = web[0], second
    old = initialize(a)["head"]
    join(b)
    assert post(a, bot(a), instructions="changed").is_success
    call(a, "run")
    item = remote.files[remote.head]
    original = item["content"]
    raw = base64.b64decode(original)
    item["content"] = base64.b64encode(raw[:-1] + bytes([raw[-1] ^ 1])).decode()
    assert post(b, PREFIX + "run").status_code == 409
    assert get(b, "sync")["github"]["head"] == old
    item["content"] = original
    call(b, "run")
    remote.rewritten = True
    assert post(a, bot(a), instructions="unexpected").is_success
    call(a, "run")
    assert post(b, PREFIX + "run").status_code == 409
    assert get(b, bot(b))["bot"]["instructions"] == "changed"


def test_edit_during_push_does_not_overwrite_local_work(web, remote, tmp_path):
    c = web[0]
    original = initialize(c)["head"]
    assert post(c, bot(c), instructions="before").is_success

    def change():
        with ws.connect(tmp_path / "state.sqlite3") as db:
            db.execute("UPDATE bots SET instructions='during' WHERE is_primary=1")

    remote.on_put = change
    assert post(c, PREFIX + "run").status_code == 409
    assert remote.head != original and get(c, bot(c))["bot"]["instructions"] == "during"
    remote.on_put = None
    status = call(c, "run")
    assert status["conflicts"] == 1
    call(c, "run", review=status["review"], choices={"0": "local"})
    assert get(c, bot(c))["bot"]["instructions"] == "during"


def test_network_failure_pauses_and_does_not_expose_token(web, remote):
    c = web[0]
    initialize(c)
    center = c.app.state.center
    original = center.github.http

    def fail(request):
        raise httpx.ConnectError(TOKEN + PASSWORD)

    center.github.http = center.github.repo.http = httpx.AsyncClient(transport=httpx.MockTransport(fail))
    try:
        c.portal.call(center.tick, center.github.due)
        state = get(c, "sync")["github"]
        assert not state["due"] and state["error"]
        assert TOKEN not in str(state) and PASSWORD not in str(state)
    finally:
        c.portal.call(center.github.http.aclose)
        center.github.http = center.github.repo.http = original
    assert call(c, "run")["due"]


def test_deleted_bot_archives_peer_and_skill_history_is_preserved(web, remote, second):
    a, b = web[0], second
    bot_path = bot(a, "QA")
    skill = "library/skills/" + post(a, "library/skills", name="Checklist", instructions="first").json()["id"]
    initialize(a)
    join(b)
    assert post(a, bot_path, status="archived").is_success
    assert post(a, bot_path + "/delete", confirm="QA").is_success
    assert post(a, skill, name="Checklist", instructions="second", version=1).is_success
    call(a, "run")
    call(b, "run")
    assert get(b, bot(b, "QA"))["bot"]["status"] == "archived"
    assert [v["instructions"] for v in get(b, skill)] == ["second", "first"]
    assert post(a, skill + "/delete", version=2).is_success
    assert post(b, skill, name="Checklist", instructions="third", version=2).is_success
    call(a, "run")
    result = call(b, "run")
    assert result["conflicts"] == 1
    call(b, "run", review=result["review"], choices={"0": "local"})
    call(a, "run")
    assert get(a, skill)[0]["instructions"] == "third"


def test_drive_full_restore_disconnects_github_and_invalidates_baseline(web, remote, tmp_path):
    from test_sync import connected

    c = web[0]
    center = connected(c, tmp_path)
    password = uuid4().hex
    assert post(c, "sync/open", password=password, repeat=password, create=True).is_success
    initialize(c)
    sid = post(c, "sync/backup").json()["history"][0]["id"]
    assert center.github.cache.is_file() and center.github.repo
    assert post(c, "sync/restore", snapshot=sid, confirm=sid[:8], password=password).is_success
    assert not center.github.cache.exists() and not center.github.repo
    assert not get(c, "sync")["github"]["due"]
    assert call(c, "connect", **CONFIG)["joining"]


def test_empty_repository_and_size_limit(web, remote, monkeypatch):
    c = web[0]
    remote.empty = True
    initial = initialize(c, auto=False)
    assert not initial["due"] and initial["head"] == remote.head
    monkeypatch.setattr(github, "LIMIT", 100)
    assert post(c, bot(c), instructions="over-limit").is_success
    failure = post(c, PREFIX + "run")
    assert failure.status_code == 409 and "上限" in failure.text
    assert len(remote.files) == 1


def test_primary_conflict_shows_names_and_preserves_one_primary(web, remote, second):
    a, b = web[0], second
    initialize(a)
    join(b)
    assert post(a, bot(a, "Research"), is_primary=True).is_success
    assert post(b, bot(b, "Engineer"), is_primary=True).is_success
    call(a, "run")
    pending = call(b, "run")
    assert pending["conflicts"] == 1
    row = get(b, PREFIX + "review")["conflicts"][0]
    assert row["local"] == "Engineer" and row["remote"] == "Research" and row["base"] == "Primary"
    call(b, "run", review=pending["review"], choices={"0": "remote"})
    assert [s["name"] for s in get(b, "bots")["bots"] if s["is_primary"]] == ["Research"]
