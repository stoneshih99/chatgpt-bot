"""Never contact a real Drive or an installed workbench."""

import json
import os
from pathlib import Path
from uuid import uuid4

import pytest
from test_drafts import page as page  # noqa: PLC0414  Re-export the Playwright fixture.
from test_library import get, post

from app import snapshots


def test_archive_is_allowlisted_and_restore_preserves_safety(web, tmp_path):
    c = web[0]
    bot = get(c, "bots")["bots"][0]["id"]
    assert post(c, "bots/" + bot, instructions="original").is_success
    assert post(c, "bots/" + bot + "/memories", text="private").is_success
    sid = post(c, "library/skills", name="flow", scope="private", bot_id=bot, instructions="steps").json()[
        "id"
    ]
    file = tmp_path / "workspaces" / "demo" / "report.md"
    file.parent.mkdir(parents=True)
    file.write_text("delivered")
    stage = tmp_path / "snapshot"
    snapshots.capture(tmp_path, stage)
    assert {i.name for i in stage.iterdir()} == {"state.sqlite3", "workspaces", "manifest.json"}
    assert post(c, "bots/" + bot, instructions="newer").is_success
    file.write_text("newer")
    original_id = (tmp_path / "registration.json").read_bytes()
    recovery = snapshots.restore(tmp_path, stage)
    assert (recovery / "workspaces/demo/report.md").read_text() == "newer"
    assert file.read_text() == "delivered"
    folder = tmp_path / "agents" / bot
    assert (folder / "AGENT.md").read_text() == "original"
    assert "private" in (folder / "MEMORY.md").read_text()
    assert (folder / "skills" / sid / "SKILL.md").exists()
    assert (tmp_path / "registration.json").read_bytes() == original_id


def test_reject_damaged_or_linked_backup(web, tmp_path):
    stage = tmp_path / "capture"
    snapshots.capture(tmp_path, stage)
    db = tmp_path / "state.sqlite3"
    before = db.read_bytes()
    (stage / "state.sqlite3").write_bytes(b"broken")
    with pytest.raises(ValueError):
        snapshots.restore(tmp_path, stage)
    assert db.read_bytes() == before
    (tmp_path / "workspaces").mkdir()
    (tmp_path / "workspaces" / "link").symlink_to(tmp_path / "registration.json")
    with pytest.raises(ValueError):
        snapshots.capture(tmp_path, tmp_path / "unsafe")


def local_repository(tmp_path):
    import shutil

    from app import drive

    if not os.getenv("DOREMI_TEST_BIN"):
        pytest.skip("Set DOREMI_TEST_BIN to a directory with the two pinned archives")
    folder = tmp_path / "drive-tools"
    folder.mkdir(mode=0o700)
    for _, name in drive.artifacts().values():
        shutil.copyfile(Path(os.environ["DOREMI_TEST_BIN"]) / name, folder / name)
    location = tmp_path / "offline-remote"
    location.mkdir()
    return drive.Repository(
        drive.install_tools(tmp_path),
        {"RCLONE_CONFIG_DOREMI_TYPE": "alias", "RCLONE_CONFIG_DOREMI_REMOTE": str(location)},
    )


def test_real_encrypted_restic_via_rclone(web, tmp_path):
    c = web[0]
    repo = local_repository(tmp_path)
    pw = uuid4().hex
    host = uuid4().hex
    repo.run(pw, "init")
    assert not repo.history(pw)
    bot = get(c, "bots")["bots"][0]["id"]
    text = "random-" + uuid4().hex
    assert post(c, "bots/" + bot, instructions=text).is_success
    files = tmp_path / "workspaces"
    files.mkdir()
    (files / "data.txt").write_text(text)
    snapshots.capture(tmp_path, tmp_path / "stage")
    sid = repo.upload(tmp_path / "stage", pw, host)
    rows = repo.history(pw)
    assert len(rows) == 1 and rows[0]["id"].startswith(sid)
    with pytest.raises(ValueError, match="密碼"):
        repo.history("not-the-password")
    for path in (tmp_path / "offline-remote").rglob("*"):
        if path.is_file():
            raw = path.read_bytes()
            assert text.encode() not in raw and pw.encode() not in raw
    repo.retain(pw, host, 30, 12)
    repo.run(pw, "check", "--read-data")
    repo.fetch(pw, rows[0]["id"], tmp_path / "fetched")
    (files / "data.txt").unlink()
    assert post(c, "bots/" + bot, instructions="changed").is_success
    snapshots.restore(tmp_path, tmp_path / "fetched")
    assert (files / "data.txt").read_text() == text
    assert get(c, "bots/" + bot + "/profile")["agent"] == text


def test_oauth_state_scope_and_secrets(web, tmp_path, monkeypatch):
    from urllib.parse import parse_qs, urlparse

    import httpx

    from app import drive
    from app.main import ORIGIN

    c = web[0]
    client_id = "123.apps.googleusercontent.com"
    secret = uuid4().hex
    assert c.post("/api/sync/connect", json={}, headers={"Origin": ORIGIN}).status_code == 403
    assert post(c, "sync/backup").status_code == 409
    assert post(c, "sync/connect", client_id="https://bad", client_secret=secret).status_code == 409
    bad = post(c, "sync/open", password=secret[:8])
    assert bad.status_code == 422 and secret[:8] not in bad.text
    monkeypatch.setattr(drive, "install_tools", lambda root: {})
    url = urlparse(post(c, "sync/connect", client_id=client_id, client_secret=secret).json()["url"])
    params = parse_qs(url.query)
    assert url.netloc == "accounts.google.com" and secret not in url.query
    assert params["scope"] == [drive.SCOPE] and params["code_challenge_method"] == ["S256"]
    assert params["redirect_uri"] == [ORIGIN]
    state = params["state"][0]
    assert c.get("/", params={"state": "invalid", "code": "bad"}).status_code == 400

    async def token(url, data):
        assert url == "https://oauth2.googleapis.com/token" and data["client_secret"] == secret
        assert data["code_verifier"] and data["code"] == "test-only"
        return httpx.Response(
            200,
            request=httpx.Request("POST", url),
            json={
                "access_token": secret,
                "refresh_token": secret,
                "token_type": "Bearer",
                "scope": drive.SCOPE,
                "expires_in": 3600,
            },
        )

    async def about(url, params, headers):
        assert headers["Authorization"] == "Bearer " + secret and params["fields"] == "user(emailAddress)"
        return httpx.Response(
            200, request=httpx.Request("GET", url), json={"user": {"emailAddress": "demo@example.org"}}
        )

    http = c.app.state.check.http
    monkeypatch.setattr(http, "post", token)
    monkeypatch.setattr(http, "get", about)
    response = c.get("/", params={"state": state, "code": "test-only"})
    assert response.status_code == 303 and response.headers["location"] == "/#sync"
    assert c.get("/", params={"state": state, "code": "test-only"}).status_code == 400
    assert get(c, "sync")["email"] == "demo@example.org" and secret not in c.get("/api/sync").text
    assert c.app.state.center.repo.remote["RCLONE_CONFIG_DOREMI_SCOPE"] == "drive.file"
    assert post(c, "sync/disconnect").is_success and not c.app.state.center.repo
    assert secret not in (tmp_path / "sync.json").read_text()


class DemoDrive:
    """Isolated snapshot transport for API and browser tests only."""

    def __init__(self, root):
        self.root = root
        self.rows = []
        self.initialized = False
        self.failed = False

    def run(self, password, cmd):
        assert cmd == "init" and not self.initialized
        self.initialized = True

    def upload(self, stage, password, host):
        if self.failed:
            raise OSError(password)
        sid = uuid4().hex + uuid4().hex
        import shutil

        shutil.copytree(stage, self.root / sid)
        self.rows.insert(0, {"id": sid, "host": host, "time": "2026-06-01T08:00:00Z", "size": 1054720})
        return sid

    def history(self, password):
        return self.rows.copy()

    def fetch(self, password, sid, stage):
        import shutil

        shutil.copytree(self.root / sid, stage)


def connected(c, tmp_path):
    center = c.app.state.center
    center.repo = DemoDrive(tmp_path)
    center.email = "demo@example.org"
    return center


def test_shared_state_schedule_and_restore_guards(web, tmp_path):
    from app import workspace as ws
    from app.main import ORIGIN

    c = web[0]
    center = connected(c, tmp_path)
    password = uuid4().hex
    assert post(c, "sync/open", password=password, create=True, repeat="different").status_code == 422
    assert not center.repo.initialized
    assert post(c, "sync/open", password=password, create=True, repeat=password).is_success
    before = post(c, "sync/pulse", device=uuid4().hex).json()
    bot = get(c, "bots")["bots"][0]["id"]
    assert post(c, "bots/" + bot, instructions="keep this").is_success
    after = post(c, "sync/pulse", device=uuid4().hex).json()
    assert after["online"] == 2 and after["change"] != before["change"]
    assert post(c, "sync/schedule", hours=2, prune=False, daily=1, monthly=0).status_code == 422
    due = post(c, "sync/schedule", hours=1, prune=False, daily=30, monthly=12).json()["due"]
    c.portal.call(center.tick, due)
    sid = get(c, "sync")["history"][0]["id"]
    assert post(c, "bots/" + bot, instructions="newer").is_success
    with ws.connect(tmp_path / "state.sqlite3") as db:
        db.execute("UPDATE request_limits SET daily=1")
        db.execute("INSERT INTO model_requests(day,bot_id,request_uid) VALUES('day',?,'unique')", (bot,))
    restore = {"snapshot": sid, "confirm": sid[:8], "password": password}
    assert post(c, "sync/restore", **(restore | {"password": "bad"})).status_code == 403
    assert post(c, "sync/restore", **(restore | {"confirm": "bad"})).status_code == 403
    center.running["test"] = None
    try:
        assert post(c, "sync/restore", **restore).status_code == 409
    finally:
        center.running.clear()
    center.repo.failed = True
    c.portal.call(center.tick, center.due)
    status = get(c, "sync")
    assert status["due"] is None and status["schedule"]["hours"] == 0 and password not in json.dumps(status)
    old = c.app.state.check.csrf
    assert post(c, "sync/restore", **restore).is_success
    assert c.post("/api/sync/backup", json={}, headers={"Origin": ORIGIN, "X-CSRF": old}).status_code == 403
    assert get(c, "bots")["stopped"] and get(c, "bots/" + bot + "/profile")["agent"] == "keep this"
    status = get(c, "sync")
    assert not status["unlocked"] and not status["email"] and (tmp_path / status["recovery"]).is_dir()
    assert password not in (tmp_path / "sync.json").read_text()
    with ws.connect(tmp_path / "state.sqlite3") as db:
        assert db.execute("SELECT daily FROM request_limits").fetchone()[0] == 1
        assert db.execute("SELECT count(*) FROM model_requests").fetchone()[0] == 1


def test_swap_failure_rolls_back(web, tmp_path, monkeypatch):
    c = web[0]
    stage = tmp_path / "source"
    snapshots.capture(tmp_path, stage)
    bot = get(c, "bots")["bots"][0]["id"]
    assert post(c, "bots/" + bot, instructions="after backup").is_success
    files = tmp_path / "workspaces"
    files.mkdir()
    (files / "file").write_text("latest")
    original = os.replace

    def replace(src, dest):
        if dest == files and src.parent.parent == tmp_path:
            raise OSError("simulated failure")
        return original(src, dest)

    monkeypatch.setattr(os, "replace", replace)
    with pytest.raises(OSError, match="simulated failure"):
        snapshots.restore(tmp_path, stage)
    assert not (tmp_path / snapshots.JOURNAL).exists()
    assert (files / "file").read_text() == "latest"
    assert get(c, "bots/" + bot + "/profile")["agent"] == "after backup"


@pytest.mark.parametrize("width", [1440, 390])
def test_sync_center_browser(web, page, tmp_path, width):
    c = web[0]
    center = connected(c, tmp_path)
    page.set_viewport_size({"width": width, "height": 844})
    if width < 680:
        page.locator('main [data-action="menu"]').click()
    page.locator('[data-task-action="sync"]').click()
    action = lambda key: page.locator(f'[data-sync-action="{key}"]').first.click()
    submit = page.locator("#editor button[type=submit]")
    action("create")
    pw = uuid4().hex
    page.locator("#editor input[name=password]").fill(pw)
    page.locator("#editor input[name=repeat]").fill(pw)
    submit.click()
    action("schedule")
    page.locator("#editor [name=hours]").select_option("1")
    submit.click()
    action("backup")
    page.locator(".sync-version").wait_for()
    assert page.locator("#work-content").evaluate("el=>el.scrollWidth<=el.clientWidth")
    assert center.due and center.repo.initialized
    action("restore")
    page.locator("#editor input[name=confirm]").fill(center.rows[0]["id"][:8])
    page.locator("#editor input[name=password]").fill(pw)
    submit.click()
    page.locator(".sync-note", has_text="上次還原前").wait_for()
    assert not center.repo and get(c, "bots")["stopped"]


def test_restore_to_new_installation_and_restart(web, tmp_path):
    import httpx
    from fastapi.testclient import TestClient

    from app.main import ORIGIN, create_app

    source = web[0]
    bot = get(source, "bots")["bots"][0]["id"]
    assert post(source, "bots/" + bot, instructions="migrate").is_success
    assert post(source, "bots/" + bot + "/memories", text="private note").is_success
    file = tmp_path / "workspaces" / "report.md"
    file.parent.mkdir()
    file.write_text("report")
    center = connected(source, tmp_path)
    pw = uuid4().hex
    assert post(source, "sync/open", password=pw).is_success
    row = post(source, "sync/backup").json()["history"][0]
    target = tmp_path / "new"

    def offline(request):
        pytest.fail("unexpected network request")

    def start():
        return TestClient(create_app(target, httpx.MockTransport(offline)), base_url=ORIGIN)

    with start() as fresh:
        other = fresh.app.state.center
        other.email = center.email
        other.repo = center.repo
        host = get(fresh, "sync")["host"]
        registration = (target / "registration.json").read_bytes()
        assert host != row["host"]
        sid = post(fresh, "sync/open", password=pw).json()["history"][0]["id"]
        assert post(fresh, "sync/restore", snapshot=sid, confirm=sid[:8], password=pw).is_success
        assert get(fresh, "sync")["host"] == host
    with start() as fresh:
        assert get(fresh, "bots")["stopped"] and get(fresh, "sync")["host"] == host
        assert get(fresh, "bots/" + bot + "/profile")["agent"] == "migrate"
        assert "private note" in (target / "agents" / bot / "MEMORY.md").read_text()
        assert (target / "workspaces" / "report.md").read_text() == "report"
        assert (target / "registration.json").read_bytes() == registration


def test_recover_after_interrupted_swap(web, tmp_path):
    db = tmp_path / "state.sqlite3"
    old = tmp_path / "backups" / ("restore-" + uuid4().hex)
    old.mkdir(parents=True)
    (tmp_path / snapshots.JOURNAL).write_text(old.name)
    original = db.read_bytes()
    db.replace(old / db.name)
    db.write_bytes(b"incomplete swap")
    snapshots.recover(tmp_path)
    snapshots.recover(tmp_path)
    assert db.read_bytes() == original and not (tmp_path / snapshots.JOURNAL).exists()


def test_sync_rejects_concurrent_work_and_corrupt_remote(web, tmp_path, monkeypatch):
    from concurrent.futures import ThreadPoolExecutor
    from threading import Event

    c = web[0]
    center = connected(c, tmp_path)
    pw = uuid4().hex
    assert post(c, "sync/open", password=pw).is_success
    bot = get(c, "bots")["bots"][0]["id"]
    started = Event()
    release = Event()
    capture = snapshots.capture

    def hold_capture(*args):
        started.set()
        assert release.wait(5)
        return capture(*args)

    monkeypatch.setattr(snapshots, "capture", hold_capture)
    with ThreadPoolExecutor() as pool:
        job = pool.submit(post, c, "sync/backup")
        assert started.wait(5)
        try:
            assert get(c, "sync")["busy"]
            assert post(c, "bots/" + bot, instructions="during capture").status_code == 409
            assert post(c, "sync/backup").status_code == 409
        finally:
            release.set()
        sid = job.result().json()["history"][0]["id"]
    assert post(c, "bots/" + bot, instructions="newest version").is_success
    (tmp_path / sid / "state.sqlite3").write_bytes(b"bad snapshot")
    assert post(c, "sync/restore", snapshot=sid, confirm=sid[:8], password=pw).status_code == 409
    assert get(c, "bots/" + bot + "/profile")["agent"] == "newest version"
    assert center.password and not center.busy and not center.restoring
    assert not (tmp_path / snapshots.JOURNAL).exists()
