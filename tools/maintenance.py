"""Local installer maintenance. Never import or run code from a candidate release."""
import ast
from contextlib import closing, contextmanager
from dataclasses import dataclass
from datetime import datetime
import hashlib
import io
import json
import os
from pathlib import Path
import re
import shutil
import socket
import sqlite3
import ssl
import stat
import sys
import tempfile
import tomllib
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import HTTPRedirectHandler, HTTPSHandler, Request, build_opener
from zipfile import ZipFile

from app import usage_store

from . import install

REPO = "stoneshih99/chatgpt-bot"
ASSET = "chatgpt-bot.zip"
MAX_ZIP = 32 * 1024 * 1024
MAX_UNPACKED = 128 * 1024 * 1024


def _regular(path):
    if path.resolve() != path or (path.exists() and not path.is_file()):
        raise ValueError(f"請使用一般檔案，路徑不可包含連結。{path.name}")
    return path


def _state():
    return _regular(install.ROOT / "runtime/state.sqlite3")


@contextmanager
def _stopped():
    # Hold the port through the swap so two installer windows cannot both proceed.
    with socket.socket() as gate:
        if os.name != "nt":
            gate.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            gate.bind(install.ADDRESS)
            gate.listen()
        except OSError as exc:
            raise RuntimeError("本機 8751 已被占用。請先停止工作台或 SSH 通道。") from exc
        for suffix in ("-wal", "-shm", "-journal"):
            if Path(str(_state()) + suffix).exists():
                raise RuntimeError("資料庫仍有未清理的日誌。請正常啟動並停止工作台，再重試。")
        yield


def _recovery_dir():
    base = install.ROOT / "runtime/backups"
    if base.resolve() != base:
        raise ValueError("備份資料夾不可使用連結。")
    base.mkdir(mode=0o700, parents=True, exist_ok=True)
    return Path(tempfile.mkdtemp(prefix=datetime.now().strftime("%Y%m%d-%H%M%S-"), dir=base))


def _snapshot(source, output, *, restoring=False):
    def progress(status, remaining, total):
        if status in (sqlite3.SQLITE_BUSY, sqlite3.SQLITE_LOCKED):
            raise RuntimeError("資料庫忙碌中，請先停止工作台再重試。")

    try:
        with closing(sqlite3.connect(source.as_uri() + "?mode=ro", uri=True)) as src, \
                closing(sqlite3.connect(output.absolute().as_uri(), uri=True)) as dest:
            src.execute("PRAGMA trusted_schema=OFF")
            src.backup(dest, progress=progress)
            dest.execute("PRAGMA trusted_schema=OFF")
            dest.execute("PRAGMA journal_mode=DELETE")
            if (dest.execute("PRAGMA integrity_check").fetchone() != ("ok",)
                    or dest.execute("PRAGMA foreign_key_check").fetchone()
                    or dest.execute("SELECT 1 FROM sqlite_schema WHERE type='view'").fetchone()):
                raise ValueError("資料庫驗證失敗，未還原。")
            for table, columns in {
                "bots": {"id", "name", "role", "instructions", "group_name", "status",
                         "is_primary", "pinned", "created_at"},
                "memories": {"id", "bot_id", "category", "text", "source", "created_at", "updated_at"},
                "turns": {"id", "bot_id", "prompt", "reply", "status", "model", "tokens",
                          "trace", "error", "created_at", "finished_at"},
            }.items():
                if not columns <= {row[1] for row in dest.execute(f"PRAGMA table_info({table})")}:
                    raise ValueError("請選擇完整的 Doremi 工作台備份。")
            if restoring:
                tables = {row[0] for row in dest.execute("SELECT name FROM sqlite_schema WHERE type='table'")}
                dest.setconfig(sqlite3.SQLITE_DBCONFIG_ENABLE_TRIGGER, False)
                with dest:
                    if _state().exists():
                        usage_store.merge_previous(dest, _state())
                    if "routines" in tables:
                        dest.execute("UPDATE routines SET enabled=0")
                    if "tool_requests" in tables:
                        dest.execute("""UPDATE tool_requests SET status='revoked', finished_at=unixepoch(),
                                     error='還原備份後須重新送審。' WHERE status IN ('pending','running')""")
                    if "tool_grants" in tables:
                        dest.execute("DELETE FROM tool_grants")
                    if dest.execute("PRAGMA main.foreign_key_check").fetchone():
                        raise ValueError("還原後的資料關聯驗證失敗，未取代原始資料庫。")
    except sqlite3.Error as exc:
        raise ValueError("無法讀取或驗證 Doremi 資料庫，請檢查備份檔案與磁碟空間。") from exc


def backup(output):
    state = _state()
    if not state.is_file():
        raise ValueError("尚無本機資料，請先啟動工作台。")
    # Never overwrite a previous export, an identity file or an active database.
    if output.exists():
        raise FileExistsError("備份檔已存在，請使用新檔名。")
    if output.suffix.lower() != ".sqlite3":
        raise ValueError("請以 .sqlite3 副檔名儲存備份。")
    with output.open("xb"):
        output.chmod(0o600)
    try:
        _snapshot(state, output)
    except Exception:
        output.unlink(missing_ok=True)
        raise
    return output


def restore(source):
    with _stopped():
        state = _state()
        if not source.is_file() or source.resolve() == state:
            raise ValueError("請另選存放在其他位置的備份檔。")
        state.parent.mkdir(mode=0o700, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=state.parent) as temp:
            incoming = Path(temp) / state.name
            incoming.touch(mode=0o600)
            _snapshot(source.resolve(), incoming, restoring=True)
            previous = None
            if state.exists():
                previous = _recovery_dir() / state.name
                # Preserve even a damaged original, so it can be recovered separately.
                shutil.copyfile(state, previous)
                previous.chmod(0o600)
            os.replace(incoming, state)
            return previous


def _version_number(text):
    if not isinstance(text, str) or not re.fullmatch(r"[0-9]{1,8}\.[0-9]{1,8}\.[0-9]{1,8}", text):
        raise ValueError("版本號須為 X.Y.Z。")
    return tuple(map(int, text.split(".")))


def current_version(root=None):
    with ((root or install.ROOT) / "pyproject.toml").open("rb") as file:
        project = tomllib.load(file).get("project", {})
    if not isinstance(project, dict) or project.get("name") != "chatgpt-bot":
        raise ValueError("這不是 Doremi 安裝包。")
    _version_number(project.get("version"))
    return project["version"]


@dataclass(frozen=True)
class Release:
    version: str
    sha256: str
    tag: str


class _ReleaseRedirects(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        target = urlsplit(newurl)
        if (req.host == "api.github.com" or target.scheme != "https"
                or target.hostname not in {"release-assets.githubusercontent.com", "objects.githubusercontent.com"}):
            raise ValueError("GitHub 下載來源已變更，請改用經驗證的本機安裝包。")
        return super().redirect_request(req, fp, code, msg, headers, newurl)


def _release_context():
    context = ssl.create_default_context()
    # Some framework Python installations on macOS ship without a default CA file.
    # Keep explicit trust settings and lazily loaded certificate directories intact.
    if (sys.platform == "darwin" and not context.cert_store_stats()["x509_ca"]
            and "SSL_CERT_FILE" not in os.environ and "SSL_CERT_DIR" not in os.environ
            and not ssl.get_default_verify_paths().capath):
        context.load_verify_locations(cafile="/etc/ssl/cert.pem")
    return context


def urlopen(request, timeout):
    opener = build_opener(_ReleaseRedirects, HTTPSHandler(context=_release_context()))
    return opener.open(request, timeout=timeout)


def _fetch(url, size):
    try:
        with urlopen(Request(url, headers={"User-Agent": "Doremi-installer"}), timeout=8) as response:
            data = response.read(size + 1)
    except HTTPError as exc:
        if exc.code == 404:
            raise RuntimeError("找不到公開版本。專案可能為私有或尚未發布，可改用本機安裝包。") from exc
        raise RuntimeError(f"GitHub 回應 {exc.code}，請稍後重試或使用本機安裝包。") from exc
    except (URLError, OSError) as exc:
        raise RuntimeError("無法連上 GitHub，請檢查網路或使用本機安裝包。") from exc
    if len(data) > size:
        raise ValueError("下載檔案過大。")
    return data


def check_release():
    raw = _fetch(f"https://api.github.com/repos/{REPO}/releases/latest", 1024 * 1024)
    try:
        record = json.loads(raw)
        tag = record["tag_name"]
        version = tag.removeprefix("v")
        if record.get("draft") or record.get("prerelease"):
            raise ValueError("只支援正式發布版本。")
        if _version_number(version) <= _version_number(current_version()):
            return None
        asset = next((a for a in record["assets"] if a["name"] == ASSET), {})
        digest = asset.get("digest") or ""
        if not re.fullmatch("sha256:[a-fA-F0-9]{64}", digest):
            raise ValueError("正式版本缺少 chatgpt-bot.zip 或 SHA-256，請洽發布者。")
        return Release(version, digest[7:], tag)
    except (AttributeError, TypeError, KeyError, json.JSONDecodeError) as exc:
        raise ValueError("無法辨識 GitHub 版本資訊。") from exc


def install_release(release):
    if not isinstance(release, Release) or release.tag not in (release.version, "v" + release.version):
        raise ValueError("不支援的發布標籤。")
    _version_number(release.version)
    url = f"https://github.com/{REPO}/releases/download/{release.tag}/{ASSET}"
    return update(_fetch(url, MAX_ZIP), release.sha256, release.version)


def install_zip(path, sha256):
    with path.open("rb") as archive:
        return update(archive.read(MAX_ZIP + 1), sha256)


def _unpack(data, target):
    with ZipFile(io.BytesIO(data)) as archive:
        infos = archive.infolist()
        if len(infos) > 1000 or sum(info.file_size for info in infos) > MAX_UNPACKED:
            raise ValueError("安裝包解壓後過大。")
        names = set()
        for info in infos:
            prefix = "chatgpt-bot/"
            name = info.filename.removeprefix(prefix)
            parts = name.split("/")
            if (not info.filename.startswith(prefix) or name.casefold() in names
                    or (name not in install.FILES and parts[0] not in ("app", "tools", "deploy", "docs", "tests"))
                    or any(not re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.-]*", p) or p.endswith(".")
                           for p in parts if name != ".gitignore")
                    or stat.S_IFMT(info.external_attr >> 16) not in (0, stat.S_IFREG)):
                raise ValueError("安裝包含有重複、不支援或非程式檔案。")
            names.add(name.casefold())
            path = target / name
            path.parent.mkdir(exist_ok=True, parents=True)
            path.write_bytes(archive.read(info))
            if info.external_attr >> 16 & 0o111:
                path.chmod(0o755)
        # Releases may add files. Read the literal manifest without importing it.
        try:
            tree = ast.parse((target / "tools/package.py").read_bytes())
            files = next(ast.literal_eval(stmt.value) for stmt in tree.body if isinstance(stmt, ast.Assign)
                         and any(isinstance(t, ast.Name) and t.id == "FILES" for t in stmt.targets))
            required = {"pyproject.toml", "uv.lock", "app/main.py", "tools/gui.py", "tools/package.py",
                        "tools/install.py", "tools/maintenance.py", "Install.command", "Install.cmd", "Install.desktop"}
            if (not isinstance(files, tuple) or len(files) != len(infos) or not required <= set(files)
                    or set(archive.namelist()) != {"chatgpt-bot/" + name for name in files}):
                raise ValueError
        except (OSError, StopIteration, SyntaxError, TypeError, ValueError) as exc:
            raise ValueError("安裝包內容與程式清單不符，請使用完整的正式安裝包。") from exc
        return files


def update(data, expected_sha256, expected_version=None):
    root = install.ROOT
    if (root / ".git").exists():
        raise ValueError("偵測到 Git 工作目錄，請使用 Git 更新，或於解壓安裝的資料夾執行。")
    if len(data) > MAX_ZIP or hashlib.sha256(data).hexdigest() != expected_sha256.strip().lower():
        raise ValueError("安裝包過大或 SHA-256 不符，未更新。")
    with tempfile.TemporaryDirectory(dir=root) as temp:
        staged = Path(temp)
        files = _unpack(data, staged)
        version = current_version(staged)
        if ((expected_version and expected_version != version)
                or _version_number(version) <= _version_number(current_version())):
            raise ValueError("安裝包須為較新的版本，且與發布標籤相符。")
        with _stopped():
            recovery = _recovery_dir()
            if _state().exists():
                backup(recovery / "state.sqlite3")
            # Finish the recovery copy before replacing any installed file.
            changed = []
            paths = tuple(dict.fromkeys((*install.FILES, *files)))
            for name in paths:
                path = _regular(root / name)
                if path.exists():
                    if name not in install.FILES:
                        raise ValueError(f"新增的程式檔會覆寫既有檔案，已取消更新。{name}")
                    (recovery / name).parent.mkdir(exist_ok=True, parents=True)
                    shutil.copy2(path, recovery / name)
            try:
                for name in paths:
                    path = root / name
                    if name in files:
                        path.parent.mkdir(exist_ok=True, parents=True)
                        os.replace(staged / name, path)
                    elif path.exists():
                        path.unlink()
                    changed.append(name)
            except Exception:
                try:
                    for name in reversed(changed):
                        if (recovery / name).is_file():
                            shutil.copy2(recovery / name, root / name)
                        else:
                            (root / name).unlink(missing_ok=True)
                except OSError as exc:
                    raise RuntimeError(f"更新中斷，無法完整回復。請先勿啟動，舊版位於 {recovery}") from exc
                raise
            return recovery
