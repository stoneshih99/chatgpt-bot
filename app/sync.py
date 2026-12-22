"""One workbench, multiple clients. Drive stores versioned backups, never a live database."""

import asyncio
import json
import secrets
import tempfile
import time
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal
from uuid import uuid4

from fastapi import HTTPException, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, ConfigDict, Field, SecretStr, StrictBool, StrictInt

from . import drive, gitsync, snapshots


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Google(Input):
    client_id: str = Field(max_length=240)
    client_secret: SecretStr = Field(min_length=1, max_length=512)


class Open(Input):
    password: SecretStr = Field(min_length=12, max_length=256)
    create: StrictBool = False
    repeat: SecretStr | None = Field(default=None, max_length=256)


class Restore(Input):
    snapshot: str = Field(pattern=r"^[0-9a-f]{64}$")
    confirm: str = Field(max_length=8)
    password: SecretStr = Field(max_length=256)


class Schedule(Input):
    hours: Literal[0, 1, 6, 12, 24]
    prune: StrictBool
    daily: StrictInt = Field(ge=1, le=365)
    monthly: StrictInt = Field(ge=1, le=60)


class Device(Input):
    device: str = Field(pattern=r"^[a-f0-9]{32}$")


async def complete(coro):
    # A cancelled HTTP request cannot release the operation lock under a live worker.
    task = asyncio.create_task(coro)
    try:
        return await asyncio.shield(task)
    except asyncio.CancelledError:
        await task
        raise


async def worker(fn, *args):
    return await complete(asyncio.to_thread(fn, *args))


class Center:
    def __init__(self, root, check, running, lock):
        self.root, self.check, self.running, self.lock = root, check, running, lock
        self.active = 0
        self.capturing = False
        self.restoring = False
        self.devices = {}
        self.busy = ""
        self.pending = self.repo = self.password = None
        self.email = self.error = ""
        self.policy = Schedule(hours=0, prune=False, daily=30, monthly=12)
        self.due = None
        self.rows = []
        self.github = gitsync.GitSync(self)
        self.path = root / "sync.json"
        if self.path.exists():
            snapshots.safe(self.path)
            self.info = json.loads(self.path.read_text(encoding="utf-8"))
        else:
            self.info = {"host": uuid4().hex, "last": None, "recovery": None}
            self.save()

    def save(self):
        with tempfile.NamedTemporaryFile(
            dir=self.root, mode="w", encoding="utf-8", delete_on_close=False
        ) as f:
            json.dump(self.info, f)
            f.close()
            Path(f.name).replace(self.path)

    def disconnect(self):
        self.pending = self.repo = self.password = self.due = None
        self.rows = []
        self.email = self.error = ""
        self.policy = Schedule(hours=0, prune=False, daily=30, monthly=12)

    def pulse(self, device):
        now = time.monotonic()
        self.devices = {k: v for k, v in self.devices.items() if v > now - 45}
        self.devices[device] = now
        info = (self.root / "state.sqlite3").stat()
        return {"online": len(self.devices), "change": str(info.st_mtime_ns), "busy": self.busy}

    def status(self):
        return {
            **self.info,
            "github": self.github.status(),
            "email": self.email,
            "unlocked": self.password is not None,
            "error": self.error,
            "busy": self.busy,
            "history": self.rows,
            "schedule": self.policy.model_dump(),
            "due": self.due,
            "online": sum(t > time.monotonic() - 45 for t in self.devices.values()),
        }

    @asynccontextmanager
    async def operation(self, title, *, github=False):
        if self.busy:
            raise HTTPException(409, "另一項同步操作正在進行。")
        self.busy = title
        if not github:
            self.error = ""
        try:
            yield
        except HTTPException:
            raise
        except Exception as exc:  # noqa: BLE001  Never expose provider payloads, secrets or local paths.
            self.error = (
                str(exc)
                if isinstance(exc, drive.DriveError)
                else "同步未完成，請檢查檔案完整性、工具、磁碟空間與連線。"
            )
            raise HTTPException(409, self.error) from None
        finally:
            self.busy = ""

    def require_open(self):
        if not self.repo or not self.password:
            raise HTTPException(409, "請先連接 Google Drive 並解鎖備份庫。")

    async def callback(self, request):
        params, pending = request.query_params, self.pending
        if (
            not pending
            or self.busy
            or time.monotonic() >= pending[1]
            or len(params) != len(params.multi_items())
            or params.get("state") != pending[0]
            or request.cookies.get("doremi_drive") != pending[0]
        ):
            raise HTTPException(400, "Google Drive 授權無效或已逾時。")
        self.pending = None
        response = RedirectResponse("/#sync", 303)
        response.delete_cookie("doremi_drive")
        if params.get("error") or not params.get("code"):
            self.error = "Google Drive 授權已取消或未完成。"
            return response
        try:
            async with self.operation("正在連接 Google Drive"):
                mail, remote = await drive.exchange(self.check.http, pending, params["code"])
                self.repo = drive.Repository(self.binaries, remote)
                self.email = mail
        except HTTPException:
            self.error = "Google Drive 授權未完成，請檢查桌面用戶端、Drive API 和帳號權限。"
        return response

    async def backup(self):
        self.require_open()
        if self.running or self.lock.locked() or self.active > 1:
            raise HTTPException(409, "請等候工作及其他操作結束後再備份。")
        async with self.operation("正在建立加密備份"):
            with tempfile.TemporaryDirectory(dir=self.root) as temp:
                stage = Path(temp) / "snapshot"
                self.capturing = True
                try:
                    await worker(snapshots.capture, self.root, stage)
                finally:
                    self.capturing = False
                sid = await worker(self.repo.upload, stage, self.password, self.info["host"])
            rows = await worker(self.repo.history, self.password)
            if not any(r["id"].startswith(sid) for r in rows):
                raise drive.DriveError("雲端尚未確認新版本，請重新整理。")
            self.rows = rows
            self.info["last"] = int(time.time())
            self.save()
            if self.policy.prune:
                self.busy = "正在整理本主機的舊版本"
                try:
                    await worker(
                        self.repo.retain,
                        self.password,
                        self.info["host"],
                        self.policy.daily,
                        self.policy.monthly,
                    )
                    self.rows = await worker(self.repo.history, self.password)
                except Exception:  # noqa: BLE001  Preserve success of the new snapshot.
                    raise drive.DriveError("新備份已完成，但整理舊版失敗。請重新整理歷史紀錄。") from None

    async def tick(self, now):
        if self.pending and time.monotonic() >= self.pending[1]:
            self.pending = None
        if (
            self.due
            and now >= self.due
            and not self.busy
            and not self.active
            and not self.running
            and not self.lock.locked()
        ):
            self.due = now + self.policy.hours * 3600
            try:
                await self.backup()
            except HTTPException:
                # No repeated unattended uploads when credentials or storage have failed.
                self.due = None
                self.policy.hours = 0
        await self.github.tick(now)

    async def monitor(self):
        while True:
            await asyncio.sleep(15)
            await self.tick(int(time.time()))

    async def activate(self, stage):
        # Once the swap starts, finish invalidating sessions even if the client disconnects.
        old = await asyncio.to_thread(snapshots.restore, self.root, stage)
        self.github.disconnect()
        self.check.stopped = True
        self.check.disconnect_gemini()
        self.check.scheduled_grants.clear()
        self.disconnect()
        self.info.update(recovery=old.relative_to(self.root).as_posix(), last=None)
        await self.check.sign_out()
        try:
            self.save()
        except OSError:
            self.error = "還原已完成，但無法儲存復原位置。請記下本頁的路徑。"

    async def restore(self, data):
        self.require_open()
        if (
            data.confirm != data.snapshot[:8]
            or not any(r["id"] == data.snapshot for r in self.rows)
            or not secrets.compare_digest(data.password.get_secret_value().encode(), self.password.encode())
        ):
            raise HTTPException(403, "備份版本或確認密碼不符。")
        if self.running or self.lock.locked() or self.active > 1:
            raise HTTPException(409, "請先等候所有工作及其他操作結束。")
        async with self.operation("正在驗證及還原工作台"):
            self.restoring = True
            try:
                with tempfile.TemporaryDirectory(dir=self.root) as tmp:
                    stage = Path(tmp) / "restored"
                    await worker(self.repo.fetch, self.password, data.snapshot, stage)
                    await complete(self.activate(stage))
            finally:
                self.restoring = False
        return {"recovery": self.info["recovery"]}

    def routes(self, router):
        self.github.routes(router)

        @router.get("/sync")
        async def status():
            return self.status()

        @router.post("/sync/pulse")
        async def pulse(data: Device):
            return self.pulse(data.device)

        @router.post("/sync/connect")
        async def connect(data: Google, response: Response):
            if self.repo:
                raise HTTPException(409, "請先中斷現有 Google Drive 連線。")
            async with self.operation("正在準備及驗證備份工具"):
                url, pending = drive.begin(data.client_id, data.client_secret.get_secret_value())
                self.binaries = await worker(drive.install_tools, self.root)
                self.pending = pending
                response.set_cookie("doremi_drive", pending[0], httponly=True, samesite="lax", max_age=600)
                return {"url": url}

        @router.post("/sync/disconnect")
        async def disconnect():
            async with self.operation("正在中斷"):
                self.disconnect()
            return self.status()

        @router.post("/sync/open")
        async def unlock(data: Open):
            if not self.repo or self.password:
                raise HTTPException(409, "請確認 Google Drive 連線與備份庫狀態。")
            password = data.password.get_secret_value()
            if (
                not password.strip()
                or password != password.strip()
                or any(ch in password for ch in "\r\n\0")
                or data.create
                and data.repeat != data.password
            ):
                raise HTTPException(422, "請確認兩次密碼相同，開頭和結尾不可留白。")
            async with self.operation("正在開啟加密備份庫"):
                if data.create:
                    await worker(self.repo.run, password, "init")
                self.rows = await worker(self.repo.history, password)
                self.password = password
            return self.status()

        @router.post("/sync/history")
        async def history():
            self.require_open()
            async with self.operation("正在讀取歷史版本"):
                self.rows = await worker(self.repo.history, self.password)
            return self.status()

        @router.post("/sync/backup")
        async def backup():
            await self.backup()
            return self.status()

        @router.post("/sync/schedule")
        async def schedule(data: Schedule):
            self.require_open()
            async with self.operation("正在設定排程"):
                self.policy = data
                self.due = int(time.time()) + data.hours * 3600 if data.hours else None
            return self.status()

        @router.post("/sync/restore")
        async def restore(data: Restore):
            return await self.restore(data)
