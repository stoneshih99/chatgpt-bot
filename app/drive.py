"""Google Drive OAuth and a private, pinned Restic/rclone installation."""

import base64
import bz2
import hashlib
import json
import os
import platform
import re
import secrets
import shutil
import subprocess
import tempfile
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import urlencode
from zipfile import ZipFile

import httpx

from . import snapshots


class DriveError(ValueError):
    """A safe message that may be shown in the workbench."""


SCOPE = "https://www.googleapis.com/auth/drive.file"
REDIRECT = "http://127.0.0.1:8751"
TAG = "doremi-v1"
REPOSITORY = "rclone:doremi:Doremi-Backups-v1"
# SHA256SUMS from the two versioned release directories, not supplied by the client.
HASHES = {
    "restic_0.20.0_darwin_amd64.bz2": "21f0070ef2bc6f3da2e33c070628e3e026e5237ba5fcddb1f9e0e8cabdd809d5",
    "restic_0.20.0_darwin_arm64.bz2": "0962c515acd9fb6937a658e9d8505200f72a6a0c6a2d334c0290b8002377dfb7",
    "restic_0.20.0_linux_amd64.bz2": "0ccd9fa7885074a24603b051e01bf9bd8b5e45d6a1791e9d9887e9e9372107f7",
    "restic_0.20.0_linux_arm64.bz2": "1188daded239bccb5952a01d2ad33e77a0d3dc34f9d9fc1e7fdda618d44938ef",
    "restic_0.20.0_windows_amd64.zip": "bba9061c3dce081701ab353ec8cb73a78be73b71a538aad560f2d1067602b7fe",
    "rclone-v1.76.1-linux-amd64.zip": "76e009a1d5d9325eeec3f9e0f6140c48f7b06a8cc66cec4d8ce8f1024ffa6c31",
    "rclone-v1.76.1-linux-arm64.zip": "3eef4b7ed3f71f9d8c37ab63939caafb35f61441819bb91c53b4ce5c1181c698",
    "rclone-v1.76.1-osx-amd64.zip": "e87e6578a46f1f4fc6c47f06cc998b738c6ef4499ead8409f1a85fef63386213",
    "rclone-v1.76.1-osx-arm64.zip": "f8a11796fca19cf93e8f2ea9975c63ce976b48975af3f3ccf734441479eac292",
    "rclone-v1.76.1-windows-amd64.zip": "dd427474e0cdb8bf1461c742340c893f153ec7bede92e5c1c80659248ec1dfa8",
    "rclone-v1.76.1-windows-arm64.zip": "66b5f01604aa913284689a6b0c1111523c4d8317d47650232cf995a9fe50f805",
}


def artifacts():
    system = platform.system().lower()
    arch = {"x86_64": "amd64", "aarch64": "arm64"}.get(platform.machine().lower(), platform.machine().lower())
    if system == "windows" and arch == "arm64":
        arch = "amd64"
    suffix = "zip" if system == "windows" else "bz2"
    files = {
        "restic": (
            "https://github.com/restic/restic/releases/download/v0.20.0/",
            f"restic_0.20.0_{system}_{arch}.{suffix}",
        ),
        "rclone": (
            "https://downloads.rclone.org/v1.76.1/",
            f"rclone-v1.76.1-{'osx' if system == 'darwin' else system}-{arch}.zip",
        ),
    }
    if any(name not in HASHES for _, name in files.values()):
        raise DriveError("此作業系統或處理器尚未提供驗證過的備份工具。")
    return files


def download(url, archive):
    with httpx.stream("GET", url, follow_redirects=True, timeout=90, trust_env=False) as resp:
        resp.raise_for_status()
        with archive.open("xb") as out:
            for chunk in resp.iter_bytes(1024 * 1024):
                out.write(chunk)
                if out.tell() > 128 * 1024 * 1024:
                    raise DriveError("備份工具下載超出大小限制。")


def digest(path):
    snapshots.safe(path)
    with path.open("rb") as file:
        return hashlib.file_digest(file, "sha256").hexdigest()


def install_tools(root):
    folder = root / "drive-tools"
    folder.mkdir(mode=0o700, exist_ok=True)
    snapshots.safe(folder, folder=True)
    result = {}
    with tempfile.TemporaryDirectory(dir=folder) as tmp:
        for tool, (url, name) in artifacts().items():
            archive = folder / name
            source = archive if archive.exists() else Path(tmp) / name
            if source != archive:
                download(url + name, source)
            if digest(source) != HASHES[name]:
                raise DriveError("備份工具校驗失敗，請檢查 runtime/drive-tools。")
            if source != archive:
                os.replace(source, archive)
            exe = tool + (".exe" if os.name == "nt" else "")
            stage = Path(tmp) / exe
            with stage.open("xb") as out:
                if name.endswith(".bz2"):
                    with bz2.open(archive) as src:
                        shutil.copyfileobj(src, out)
                else:
                    with ZipFile(archive) as z:
                        (member,) = [
                            m
                            for m in z.namelist()
                            if Path(m).name == exe or (tool == "restic" and m == name[:-4] + ".exe")
                        ]
                        with z.open(member) as src:
                            shutil.copyfileobj(src, out)
            stage.chmod(0o700)
            result[folder / exe] = digest(stage)
            os.replace(stage, folder / exe)
    return result


def begin(client, secret):
    if not re.fullmatch(r"[\w-]{1,200}\.apps\.googleusercontent\.com", client, re.ASCII) or not secret:
        raise DriveError("請載入 Google 桌面應用程式的 OAuth JSON。")
    state, verifier = secrets.token_urlsafe(32), secrets.token_urlsafe(48)
    challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
    params = {
        "client_id": client,
        "redirect_uri": REDIRECT,
        "response_type": "code",
        "scope": SCOPE,
        "access_type": "offline",
        "prompt": "consent select_account",
        "state": state,
        "code_challenge": challenge,
        "code_challenge_method": "S256",
    }
    return (
        "https://accounts.google.com/o/oauth2/v2/auth?" + urlencode(params),
        (state, time.monotonic() + 600, client, secret, verifier),
    )


async def exchange(http, pending, code):
    _, _, client, secret, verifier = pending
    response = await http.post(
        "https://oauth2.googleapis.com/token",
        data={
            "client_id": client,
            "client_secret": secret,
            "code": code,
            "code_verifier": verifier,
            "grant_type": "authorization_code",
            "redirect_uri": REDIRECT,
        },
    )
    response.raise_for_status()
    token = response.json()
    if (
        token["scope"].split() != [SCOPE]
        or not token.get("refresh_token")
        or not token.get("access_token")
        or token.get("token_type", "").lower() != "bearer"
    ):
        raise DriveError("未取得所需的 Google Drive 檔案授權。")
    about = await http.get(
        "https://www.googleapis.com/drive/v3/about",
        params={"fields": "user(emailAddress)"},
        headers={"Authorization": "Bearer " + token["access_token"]},
    )
    about.raise_for_status()
    expires = datetime.now(UTC) + timedelta(seconds=int(token["expires_in"]))
    credentials = {k: token[k] for k in ("access_token", "refresh_token", "token_type")}
    credentials["expiry"] = expires.isoformat()
    env = {
        "RCLONE_CONFIG_DOREMI_TYPE": "drive",
        "RCLONE_CONFIG_DOREMI_SCOPE": "drive.file",
        "RCLONE_CONFIG_DOREMI_CLIENT_ID": client,
        "RCLONE_CONFIG_DOREMI_CLIENT_SECRET": secret,
        "RCLONE_CONFIG_DOREMI_TOKEN": json.dumps(credentials),
    }
    return about.json()["user"]["emailAddress"], env


class Repository:
    def __init__(self, binaries, remote):
        self.binaries = binaries
        self.remote = remote

    def run(self, password, *args, cwd=None):
        for path, expected in self.binaries.items():
            if digest(path) != expected:
                raise DriveError("備份工具已變更，請中斷後重新連接。")
        tools = next(iter(self.binaries)).parent
        env = {
            k: os.environ[k]
            for k in (
                "HOME",
                "SYSTEMROOT",
                "USERPROFILE",
                "TEMP",
                "TMP",
                "TMPDIR",
                "LANG",
                "LOCALAPPDATA",
                "APPDATA",
            )
            if k in os.environ
        }
        env.update(
            self.remote,
            PATH=str(tools),
            RESTIC_PASSWORD=password,
            RCLONE_CONFIG=os.devnull,
            RCLONE_LOG_LEVEL="ERROR",
        )
        exe = tools / ("restic.exe" if os.name == "nt" else "restic")
        # No shell, arbitrary remote, user config, inherited provider variables or log output.
        command = [str(exe), "-r", REPOSITORY, "--no-cache", "--json", *args]
        res = subprocess.run(
            command,
            check=False,
            cwd=cwd,
            env=env,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL,
            timeout=1800,
        )
        if res.returncode:
            raise DriveError(
                {
                    10: "找不到備份庫，請確認 Google 帳號與原來的 OAuth 用戶端，或首次建立。",
                    11: "備份庫正被使用，請稍後再試。",
                    12: "備份密碼不正確，未取代工作台。",
                }.get(res.returncode, "雲端操作失敗，請檢查授權、容量、網路及備份庫狀態。")
            )
        return res.stdout

    def history(self, password):
        rows = json.loads(self.run(password, "snapshots", "--tag", TAG))
        return sorted(
            [
                {
                    "id": r["id"],
                    "time": r["time"],
                    "host": r["hostname"],
                    "size": r.get("summary", {}).get("total_bytes_processed", 0),
                }
                for r in rows
                if re.fullmatch(r"[a-f0-9]{64}", r["id"]) and re.fullmatch(r"[a-f0-9]{32}", r["hostname"])
            ],
            key=lambda r: r["time"],
            reverse=True,
        )

    def upload(self, stage, password, host):
        output = self.run(password, "backup", "--host", host, "--tag", TAG, ".", cwd=stage)
        result = json.loads(output.splitlines()[-1])
        if result.get("message_type") != "summary" or not re.fullmatch(
            r"[0-9a-f]{8,64}", result.get("snapshot_id", "")
        ):
            raise DriveError("無法驗證雲端備份編號，請重新整理歷史紀錄。")
        return result["snapshot_id"]

    def retain(self, password, host, daily, monthly):
        self.run(
            password,
            "forget",
            "--host",
            host,
            "--tag",
            TAG,
            "--group-by",
            "host",
            "--keep-last",
            "1",
            "--keep-hourly",
            "24",
            "--keep-daily",
            str(daily),
            "--keep-monthly",
            str(monthly),
            "--prune",
        )

    def fetch(self, password, sid, stage):
        if not re.fullmatch(r"[a-f0-9]{64}", sid) or not any(r["id"] == sid for r in self.history(password)):
            raise DriveError("備份庫內找不到指定版本。")
        self.run(password, "restore", sid, "--target", str(stage), "--verify")
