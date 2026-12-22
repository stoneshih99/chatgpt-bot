"""No live service, installation, credentials or network requests."""
from contextlib import closing
import hashlib
import io
import json
import os
from pathlib import Path
import socket
import sqlite3
import time
from urllib.error import HTTPError
from zipfile import ZipFile

import pytest

from app import workspace
from tools import install, maintenance as m


@pytest.fixture
def local(tmp_path, monkeypatch):
    root = tmp_path / "install"
    (root / "runtime").mkdir(parents=True)
    (root / "runtime/registration.json").write_text("local-only")
    workspace.initialize(root / "runtime/state.sqlite3")
    (root / "pyproject.toml").write_text('[project]\nname="chatgpt-bot"\nversion="0.1.0"')
    (root / "app").mkdir()
    (root / "app/main.py").write_text("old")
    monkeypatch.setattr(install, "ROOT", root)
    monkeypatch.setattr(install, "ADDRESS", ("127.0.0.1", 0))
    return root


def value(path):
    with closing(sqlite3.connect(path)) as db:
        return db.execute("SELECT v FROM custom").fetchone()[0]


def test_snapshot_and_restore_preserve_extra_tables_and_identity(local, tmp_path):
    state = local / "runtime/state.sqlite3"
    output = tmp_path / "export.sqlite3"
    with closing(sqlite3.connect(state)) as db:
        db.executescript("CREATE TABLE custom(v); INSERT INTO custom VALUES(42)")
        m.backup(output)
        db.executescript("UPDATE custom SET v = 7")
    assert value(output) == 42 and b"local-only" not in output.read_bytes()
    if os.name != "nt":
        assert output.stat().st_mode & 0o777 == 0o600
    with pytest.raises(FileExistsError):
        m.backup(output)
    checkpoint = local / "runtime/github-sync.json"
    checkpoint.write_text("{}")
    previous = m.restore(output)
    assert not checkpoint.exists()
    assert value(previous) == 7 and value(state) == 42
    assert (local / "runtime/registration.json").read_text() == "local-only"


def test_reject_incomplete_and_busy_restore(local, tmp_path):
    bad = tmp_path / "other.sqlite3"
    with closing(sqlite3.connect(bad)) as db:
        db.execute("CREATE TABLE bots (id)")
    state = local / "runtime/state.sqlite3"
    before = state.read_bytes()
    with pytest.raises(ValueError):
        m.restore(bad)
    good = tmp_path / "good.sqlite3"
    m.backup(good)
    with socket.socket() as sock:
        sock.bind(install.ADDRESS)
        sock.listen()
        install.ADDRESS = sock.getsockname()
        with pytest.raises(RuntimeError, match="8751"):
            m.restore(good)
        data = package()
        with pytest.raises(RuntimeError, match="8751"):
            m.update(data, digest(data))
    assert state.read_bytes() == before


def digest(data):
    return hashlib.sha256(data).hexdigest()


def package(version="0.2.0", extra=None):
    items = {name: b"new" for name in install.FILES}
    items["tools/maintenance.py"] = b"new"
    items["app/new.py"] = b"added"
    items["pyproject.toml"] = f'[project]\nname="chatgpt-bot"\nversion="{version}"'.encode()
    items["tools/package.py"] = f"FILES = {tuple(items)!r}".encode()
    stream = io.BytesIO()
    with ZipFile(stream, "w") as archive:
        for name, data in items.items():
            archive.writestr("chatgpt-bot/" + name, data)
        if extra:
            archive.writestr(extra, "bad")
    return stream.getvalue()


def test_update_keeps_original_files_and_data(local):
    data = package()
    before = (local / "runtime/state.sqlite3").read_bytes()
    recovery = m.update(data, digest(data), "0.2.0")
    assert (local / "app/main.py").read_text() == "new"
    assert (local / "app/new.py").read_text() == "added"
    assert (local / "runtime/registration.json").read_text() == "local-only"
    assert (local / "runtime/state.sqlite3").read_bytes() == before
    assert (recovery / "app/main.py").read_text() == "old"
    assert (recovery / "state.sqlite3").exists()


@pytest.mark.parametrize("extra", ["chatgpt-bot/runtime/registration.json", "../other", "chatgpt-bot/app/../../other"])
def test_reject_bad_paths(local, extra):
    data = package(extra=extra)
    with pytest.raises(ValueError):
        m.update(data, digest(data))
    assert (local / "app/main.py").read_text() == "old"


def test_reject_mismatch_downgrade_and_checkout(local):
    data = package()
    older = package("0.0.9")
    for payload, sha, version in [(data, "0"*64, None), (data, digest(data), "0.3.0"),
                                  (older, digest(older), None)]:
        with pytest.raises(ValueError):
            m.update(payload, sha, version)
    (local / ".git").mkdir()
    with pytest.raises(ValueError, match="Git"):
        m.update(data, digest(data))
    assert (local / "app/main.py").read_text() == "old"


def test_update_rolls_back_on_write_error(local, monkeypatch):
    original = os.replace
    failed = False

    def replace(src, dst):
        nonlocal failed
        if Path(dst) == local / "app/new.py" and not failed:
            failed = True
            raise OSError("disk failure")
        return original(src, dst)

    monkeypatch.setattr(os, "replace", replace)
    data = package()
    with pytest.raises(OSError, match="disk failure"):
        m.update(data, digest(data))
    assert failed and (local / "app/main.py").read_text() == "old"
    assert not (local / "app/new.py").exists()
    assert m.current_version() == "0.1.0"


def test_check_release_and_download(local, monkeypatch):
    data = package("0.10.0")
    asset = {"name": "chatgpt-bot.zip", "digest": "sha256:" + digest(data)}
    record = {"tag_name":"v0.10.0", "assets":[asset]}
    requests = []

    def fetch(request, timeout):
        requests.append(request.full_url)
        return io.BytesIO(json.dumps(record).encode() if request.full_url.endswith("/latest") else data)

    monkeypatch.setattr(m, "urlopen", fetch)
    release = m.check_release()
    assert release.version == "0.10.0"
    m.install_release(release)
    assert requests == ["https://api.github.com/repos/stoneshih99/chatgpt-bot/releases/latest",
                        "https://github.com/stoneshih99/chatgpt-bot/releases/download/v0.10.0/chatgpt-bot.zip"]
    assert m.check_release() is None
    record["tag_name"] = "v0.11.0"
    del asset["digest"]
    with pytest.raises(ValueError, match="SHA-256"):
        m.check_release()


def test_release_unavailable(monkeypatch, local):
    def unavailable(request, timeout):
        raise HTTPError(request.full_url, 404, "not found", {}, None)

    monkeypatch.setattr(m, "urlopen", unavailable)
    with pytest.raises(RuntimeError, match="私有"):
        m.check_release()


@pytest.mark.parametrize("platform,custom,loaded,expected", [
    ("darwin", None, False, True), ("darwin", "SSL_CERT_FILE", False, False),
    ("darwin", "SSL_CERT_DIR", False, False), ("darwin", None, True, False),
    ("darwin", "capath", False, False), ("linux", None, False, False),
])
def test_release_certificate_fallback(monkeypatch, platform, custom, loaded, expected):
    import ssl
    import sys
    from unittest.mock import Mock

    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    load = Mock()
    monkeypatch.setattr(context, "load_verify_locations", load)
    monkeypatch.setattr(context, "cert_store_stats", lambda: {"x509_ca": int(loaded)})
    monkeypatch.setattr(ssl, "create_default_context", lambda: context)
    monkeypatch.setattr(ssl, "get_default_verify_paths", lambda: Mock(capath="/etc/certs" if custom == "capath" else None))
    monkeypatch.setattr(sys, "platform", platform)
    monkeypatch.delenv("SSL_CERT_FILE", raising=False)
    monkeypatch.delenv("SSL_CERT_DIR", raising=False)
    if custom and custom != "capath":
        monkeypatch.setenv(custom, "/custom/trust")
    assert m._release_context() is context
    assert context.check_hostname and context.verify_mode == ssl.CERT_REQUIRED
    if expected:
        load.assert_called_once_with(cafile="/etc/ssl/cert.pem")
    else:
        load.assert_not_called()


def test_restore_clears_approvals_and_pauses_schedules(local, tmp_path):
    from app import actions

    state = local / "runtime/state.sqlite3"
    actions.initialize(state)
    with closing(sqlite3.connect(state)) as db:
        db.executescript("""
            CREATE TABLE routines (enabled INTEGER);
            INSERT INTO routines VALUES(1);
            INSERT INTO tool_grants SELECT id,'text_stats' FROM bots LIMIT 1;
            INSERT INTO tool_requests(id,bot_id,name,project,tool,text,created_at,expires_at,digest,status)
              SELECT id,id,name,project,'text_stats','',1,2,'abc','pending' FROM bots;
        """)
    output = tmp_path / "export.sqlite3"
    m.backup(output)
    m.restore(output)
    with closing(sqlite3.connect(state)) as db:
        assert db.execute("SELECT enabled FROM routines").fetchone() == (0,)
        assert not db.execute("SELECT * FROM tool_grants").fetchall()
        assert db.execute("SELECT DISTINCT status FROM tool_requests").fetchall() == [("revoked",)]
    with closing(sqlite3.connect(output)) as db:
        assert db.execute("SELECT enabled FROM routines").fetchone() == (1,)
        assert db.execute("SELECT DISTINCT status FROM tool_requests").fetchall() == [("pending",)]


def test_gui_backup_restore_and_update(local, tmp_path, monkeypatch):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")
    from tools import gui

    app = gui.QApplication.instance() or gui.QApplication([])
    window = gui.Installer()
    window.show()
    window.maintenance_button.click()
    pane = window.maintenance
    exported = tmp_path / "workspace.sqlite3"
    data = package()
    package_path = tmp_path / "program.zip"
    package_path.write_bytes(data)

    def finish():
        deadline = time.monotonic() + 5
        while (pane.checking or pane.busy) and time.monotonic() < deadline:
            app.processEvents()
            time.sleep(0.01)
        assert not pane.checking and not pane.busy
        app.processEvents()

    monkeypatch.setattr(m, "check_release", lambda: m.Release("0.2.0", digest(data), "v0.2.0"))
    pane.retry.click()
    finish()
    assert pane.isVisible() and pane.apply.isEnabled() and "0.2.0" in pane.notice.text()
    monkeypatch.setattr(gui.QFileDialog, "getSaveFileName", lambda *_: (str(exported), ""))
    pane.save.click()
    finish()
    assert exported.is_file() and "已建立" in pane.message.text()
    monkeypatch.setattr(gui.QFileDialog, "getOpenFileName", lambda *_: (str(exported), ""))
    monkeypatch.setattr(gui.QMessageBox, "question", lambda *_: gui.QMessageBox.No)
    pane.load.click()
    assert not pane.busy and not (local / "runtime/backups").exists()
    monkeypatch.setattr(gui.QMessageBox, "question", lambda *_: gui.QMessageBox.Yes)
    pane.load.click()
    finish()
    assert "已還原" in pane.message.text()
    monkeypatch.setattr(gui.QFileDialog, "getOpenFileName", lambda *_: (str(package_path), ""))
    monkeypatch.setattr(gui.QInputDialog, "getText", lambda *_: (digest(data), True))
    monkeypatch.setattr(gui.QMessageBox, "information", lambda *_: gui.QMessageBox.Ok)
    pane.choose.click()
    finish()
    assert not window.isVisible() and m.current_version() == "0.2.0"


def test_restore_into_fresh_install_and_failure_before_swap(local, tmp_path, monkeypatch):
    state = local / "runtime/state.sqlite3"
    saved = tmp_path / "other.sqlite3"
    m.backup(saved)
    state.unlink()
    assert m.restore(saved) is None and state.is_file()
    before = state.read_bytes()

    def abort(*args):
        raise OSError("not enough space")

    monkeypatch.setattr(os, "replace", abort)
    with pytest.raises(OSError, match="space"):
        m.restore(saved)
    assert state.read_bytes() == before


@pytest.mark.parametrize("legacy", [False, True])
def test_restore_keeps_daily_bot_and_task_reservations(local, tmp_path, monkeypatch, legacy):
    from app import limits
    from app.subscription import Blocked

    state = local / "runtime/state.sqlite3"
    saved = tmp_path / "before.sqlite3"
    if legacy:
        m.backup(saved)  # A release without usage tables.
    limits.initialize(state)
    with workspace.connect(state) as db:
        bot, other = [row[0] for row in db.execute("SELECT id FROM bots LIMIT 2")]
        db.execute("UPDATE request_limits SET daily=1, per_task=1")
        db.execute("INSERT INTO bot_limits VALUES(?,1)", (bot,))
    if not legacy:
        m.backup(saved)
    rid, = limits.reserve(state, [bot], "work")
    limits.report(state, rid, 23)
    before = saved.read_bytes()
    for _ in range(2):
        m.restore(saved)
        limits.initialize(state)
        with workspace.connect(state) as db:
            assert tuple(db.execute("SELECT count(*),sum(tokens) FROM model_requests").fetchone()) == (1, 23)
            assert limits.task_count(db, "work") == 1
            assert not db.execute("PRAGMA foreign_key_check").fetchall()
        with pytest.raises(Blocked) as blocked:
            limits.reserve(state, [other])
        assert "工作台每日" in blocked.value.reason
    assert saved.read_bytes() == before
    with workspace.connect(state) as db:
        db.execute("UPDATE request_limits SET daily=0")
    with pytest.raises(Blocked) as blocked:
        limits.reserve(state, [bot])
    assert "每日" in blocked.value.reason
    monkeypatch.setattr(limits, "today", lambda: "2100-01-01")
    with pytest.raises(Blocked) as blocked:
        limits.reserve(state, [other], "work")
    assert "單一任務" in blocked.value.reason
    limits.reserve(state, [bot])


def test_restore_deduplicates_snapshot_and_protects_stricter_limits(local, tmp_path):
    from app import limits

    state = local / "runtime/state.sqlite3"
    limits.initialize(state)
    with workspace.connect(state) as db:
        bot = db.execute("SELECT id FROM bots LIMIT 1").fetchone()[0]
        db.execute("UPDATE request_limits SET daily=3, per_task=0")
        db.execute("INSERT INTO bot_limits VALUES(?,0)", (bot,))
    rid, = limits.reserve(state, [bot])
    old = m.backup(tmp_path / "old.sqlite3")
    limits.report(state, rid, 11)
    with workspace.connect(state) as db:
        db.execute("UPDATE request_limits SET daily=5, per_task=2")
        db.execute("UPDATE bot_limits SET daily=1")
        new = workspace.insert(db, workspace.Bot(name="later").model_dump())["id"]
    limits.reserve(state, [new])
    for _ in range(2):
        m.restore(old)
        with workspace.connect(state) as db:
            assert tuple(db.execute("SELECT daily,per_task FROM request_limits").fetchone()) == (3, 2)
            assert db.execute("SELECT daily FROM bot_limits WHERE bot_id=?", (bot,)).fetchone()[0] == 1
            assert tuple(db.execute("SELECT count(*),sum(tokens),count(bot_id) FROM model_requests").fetchone()) == (2, 11, 1)
            assert not db.execute("PRAGMA foreign_key_check").fetchall()


def test_legacy_usage_survives_upgrade_and_restore_in_either_order(local, tmp_path):
    from app import limits

    state = local / "runtime/state.sqlite3"
    with workspace.connect(state) as db:
        db.executescript("""
            CREATE TABLE request_limits(id INTEGER PRIMARY KEY,daily INTEGER,per_task INTEGER);
            INSERT INTO request_limits VALUES(1,5,0);
            CREATE TABLE bot_limits(bot_id TEXT PRIMARY KEY,daily INTEGER);
            CREATE TABLE model_requests(id INTEGER PRIMARY KEY,day TEXT,bot_id TEXT,task_id TEXT,tokens INTEGER);
            INSERT INTO model_requests SELECT 1,'2025-12-31',id,'old-task',9 FROM bots LIMIT 1;
        """)
    early = m.backup(tmp_path / "early.sqlite3")
    with workspace.connect(state) as db:
        db.execute("INSERT INTO model_requests VALUES(2,'2026-01-01',NULL,NULL,NULL)")
    m.restore(early)
    limits.initialize(state)
    limits.initialize(state)
    limits.reserve(state, [None])
    m.restore(early)
    with workspace.connect(state) as db:
        assert limits.task_count(db, "old-task") == 1
        assert tuple(db.execute("""SELECT count(*),count(DISTINCT request_uid),sum(tokens)
                                   FROM model_requests""").fetchone()) == (3, 3, 9)
        assert db.execute("SELECT daily FROM request_limits").fetchone()[0] == 5


def test_restore_does_not_collapse_distinct_reservations_with_equal_row_ids(local, tmp_path):
    from app import limits

    state = local / "runtime/state.sqlite3"
    limits.initialize(state)
    empty = m.backup(tmp_path / "empty.sqlite3")
    limits.reserve(state, [None])
    branch = m.backup(tmp_path / "branch.sqlite3")
    state.write_bytes(empty.read_bytes())
    limits.reserve(state, [None])
    m.restore(branch)
    m.restore(branch)
    with workspace.connect(state) as db:
        assert db.execute("SELECT count(*) FROM model_requests").fetchone()[0] == 2


def test_reject_untrusted_release_redirect():
    request = m.Request("https://github.com/stoneshih99/chatgpt-bot/releases/download/v0.2.0/chatgpt-bot.zip")
    redirects = m._ReleaseRedirects()
    for url in ("https://example.com/file", "http://release-assets.githubusercontent.com/file"):
        with pytest.raises(ValueError):
            redirects.redirect_request(request, None, 302, "", {}, url)
    target = "https://release-assets.githubusercontent.com/file"
    assert redirects.redirect_request(request, None, 302, "", {}, target).full_url == target


def test_gui_automatic_update_requires_persisted_consent(local, monkeypatch):
    os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
    pytest.importorskip("PySide6")
    from tools import gui

    app = gui.QApplication.instance() or gui.QApplication([])
    data = package()
    release = m.Release("0.2.0", digest(data), "v0.2.0")
    monkeypatch.setattr(m, "check_release", lambda: release)
    monkeypatch.setattr(m, "install_release", lambda r: m.update(data, r.sha256, r.version))
    monkeypatch.setattr(gui.QMessageBox, "information", lambda *_: gui.QMessageBox.Ok)

    def startup():
        window = gui.Installer()
        window.show()
        pane = window.maintenance
        pane.check_on_launch()
        deadline = time.monotonic()+5
        while (pane.busy or pane.checking) and time.monotonic()<deadline:
            app.processEvents()
            time.sleep(0.01)
        assert not pane.busy and not pane.checking
        return window

    window = startup()
    assert m.current_version() == "0.1.0" and not window.maintenance.auto.isChecked()
    monkeypatch.setattr(gui.QMessageBox, "question", lambda *_: gui.QMessageBox.No)
    window.maintenance.auto.click()
    assert not window.maintenance.auto.isChecked()
    monkeypatch.setattr(gui.QMessageBox, "question", lambda *_: gui.QMessageBox.Yes)
    window.maintenance.auto.click()
    assert window.maintenance.auto.isChecked()
    window.maintenance.auto.click()
    window.close()
    window = startup()
    assert not window.maintenance.auto.isChecked() and m.current_version() == "0.1.0"
    window.maintenance.auto.click()
    window.close()
    updated = startup()
    assert m.current_version() == "0.2.0" and not updated.isVisible()
