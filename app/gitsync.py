"""GitHub session, merge checkpoints and the synchronization center endpoints."""

import hashlib
import json
import re
import time
from contextlib import asynccontextmanager
from typing import Literal

from fastapi import HTTPException
from pydantic import BaseModel, ConfigDict, Field, SecretStr, StrictBool

from . import gitdata, profiles, snapshots
from . import workspace as ws
from .github import SHA, Repository, canonical, require, sha


class Input(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Connect(Input):
    name: str = Field(pattern=r"^[A-Za-z0-9_][A-Za-z0-9._-]{0,99}$")
    mode: Literal["create", "initialize", "join"]
    token: SecretStr = Field(min_length=10, max_length=512)
    password: SecretStr = Field(min_length=12, max_length=256)
    repeat: SecretStr | None = None
    auto: StrictBool = True
    scope: gitdata.Scope | None = None


class Run(Input):
    review: str = Field(default="", pattern=r"^[0-9a-f]{64}$")
    choices: dict[str, Literal["local", "remote"]] = Field(default_factory=dict)


class Revert(Input):
    version: str = Field(pattern=rf"^{SHA}$")
    head: str = Field(pattern=rf"^{SHA}$")
    confirm: str = Field(max_length=8)


class Toggle(Input):
    enabled: StrictBool


class GitSync:
    def __init__(self, center):
        self.center = center
        self.http = center.check.http
        self.path = center.root / "state.sqlite3"
        self.cache = center.root / "github-sync.json"
        self.disconnect()

    def disconnect(self):
        self.repo = self.base = self.scope = self.links = None
        self.last = self.due = self.mtime = None
        self.auto = self.joining = False
        self.head = self.blob = self.error = self.note = self.review = ""
        self.preview = {}
        self.conflicts = []
        self.rows = []

    def status(self):
        return {
            "repo": self.repo.full if self.repo and self.scope else "",
            "head": self.head,
            "auto": self.auto,
            "last": self.last,
            "due": self.due,
            "error": self.error,
            "note": self.note,
            "review": self.review,
            "joining": self.joining,
            "conflicts": len(self.conflicts),
            "history": self.rows,
            "scope": self.scope.model_dump() if self.scope else None,
        }

    def idle(self):
        return not self.center.running and not self.center.lock.locked() and not self.center.restoring

    @asynccontextmanager
    async def operation(self, title, *, connecting=False):
        async with self.center.operation("GitHub · " + title, github=True):
            require(connecting or self.repo, "請先連接 GitHub。")
            self.error = ""
            try:
                yield
            except Exception as exc:  # noqa: BLE001  Never expose provider payloads or secrets.
                if connecting:
                    self.disconnect()
                self.due = None
                self.error = (
                    exc.detail
                    if isinstance(exc, HTTPException)
                    else "GitHub 同步中止。請確認網路、資料格式及本機檔案權限，然後重新同步。"
                )
                raise HTTPException(409, self.error) from None

    def local(self):
        with ws.connect(self.path) as db:
            db.execute("BEGIN")
            return gitdata.read(db, self.scope, self.links)

    def checkpoint(self, commit, blob, target, links):
        data = {"identity": self.repo.identity, "head": commit, "links": links}
        profiles.replace(self.cache, canonical(data))
        self.head, self.blob, self.base, self.links = commit, blob, target, links
        self.conflicts, self.review, self.joining = [], "", False
        self.preview = {}
        self.last = int(time.time())
        self.mtime = self.path.stat().st_mtime_ns
        self.due = self.last + 60 if self.auto else None
        if self.rows and self.rows[0]["id"] != commit:
            self.rows = []

    async def connect(self, data):
        token = data.token.get_secret_value()
        password = data.password.get_secret_value()
        require(
            re.fullmatch("[a-zA-Z0-9_]+", token) and password == password.strip() and "\0" not in password,
            "請輸入有效的 GitHub 權杖和不含頭尾空白的同步密碼。",
        )
        require(self.idle(), "請等候目前工作結束再連接。")
        if data.mode != "join":
            require(data.repeat == data.password and data.scope is not None, "請確認兩次密碼和初始化範圍。")
            self.scope = data.scope
            with ws.connect(self.path) as db:
                self.links = gitdata.bindings(db, gitdata.empty())
            local = self.local()
            if self.scope.bots is not None:
                require(self.scope.bots and set(self.scope.bots) == set(local["bots"]), "請選取有效的 Bot。")
            gitdata.validate(local, self.scope)
        repo = Repository(self.http, token)
        await repo.connect(data.name, data.mode)
        self.repo = repo
        self.auto = data.auto
        if data.mode != "join":
            await repo.unlock(password)
            await self.finish(local, local, "", None, gitdata.empty(), initial=True)
            return
        head = (await repo.history(1))[0]["id"]
        blob, self.scope, remote = await repo.fetch(head, password)
        saved = {}
        if self.cache.exists():
            snapshots.safe(self.cache)
            saved = json.loads(self.cache.read_bytes())
        if saved.get("identity") == repo.identity:
            self.head, self.links = sha(saved["head"]), saved["links"]
            if self.head == head:
                self.base, self.blob = remote, blob
            else:
                await repo.check_history(self.head, head)
                self.blob, scope, self.base = await repo.fetch(self.head)
                require(scope == self.scope, "同步範圍已改變，請重新檢查儲存庫。")
        else:
            self.joining = True
            self.base = gitdata.empty()

        await self.plan(head, blob, remote, Run())

    async def run(self, data, revert=None):
        require(self.idle(), "請等候目前工作結束再同步。")
        await self.repo.check()
        rows = await self.repo.history(30 if revert else 1)
        head = rows[0]["id"]
        if self.head == head:
            blob, remote = self.blob, self.base
        else:
            await self.repo.check_history(self.head, head)
            blob, scope, remote = await self.repo.fetch(head)
            require(scope == self.scope, "同步範圍已改變，已停止同步。")
        if revert:
            require(
                not self.joining
                and not self.conflicts
                and head == self.head == revert.head
                and revert.confirm == revert.version[:8]
                and revert.version in {r["id"] for r in rows[1:]},
                "請重新同步、選擇舊版本並輸入正確的八碼確認。",
            )
            _, scope, target = await self.repo.fetch(revert.version)
            require(
                scope == self.scope and self.local() == remote, "還有未同步的變更或版本範圍不同，已取消回復。"
            )
            await self.finish(remote, target, head, blob, remote, restore=revert.version)
        else:
            await self.plan(head, blob, remote, data)

    async def plan(self, head, blob, remote, data):
        if self.head != head:
            with ws.connect(self.path) as db:
                self.links = gitdata.bindings(db, remote, self.base, self.links)
        local = self.local()
        review = hashlib.sha256(canonical([self.repo.identity, head, local, self.base])).hexdigest()
        target, conflicts = gitdata.merge(self.base, local, remote, data.choices)
        if self.joining or conflicts or data.review or data.choices:
            self.preview = {
                k: [bot["settings"]["name"] for bot in d["bots"].values()]
                for k, d in (("local", local), ("remote", remote))
            }
            fresh = data.review and data.review == self.review == review
            self.conflicts, self.review, self.due = conflicts, review, None
            self.note = "首次加入，請確認同步範圍。" if self.joining else "請確認衝突後再同步。"
            if (data.review or data.choices) and not fresh:
                raise HTTPException(409, "資料已變更，請重新檢查差異。")
            if not fresh:
                return
            require(set(data.choices) == {str(i) for i in range(len(conflicts))}, "請逐項選擇要保留的版本。")
        await self.finish(local, target, head, blob, remote)

    async def finish(self, local, target, head, blob, remote, *, initial=False, restore=""):
        gitdata.validate(target, self.scope)
        change = target != local
        push = initial or target != remote or bool(restore)
        require(self.idle() and self.local() == local, "本機狀態已變更，請重新同步。")
        if change and push:
            # Verify SQLite constraints before publishing a merge. Never hold a DB
            # transaction over a network await.
            with ws.connect(self.path) as db:
                db.execute("BEGIN IMMEDIATE")
                gitdata.apply(db, self.scope, self.links, local, target)
                db.rollback()
        if push:
            content = self.repo.seal(self.scope, target)
            head, blob = await self.repo.push(content, blob, restore)
        require(
            self.idle() and self.local() == local,
            "同步期間本機狀態已變更。請重新同步，已提交的版本會一併比對。",
        )
        links = self.links
        if change:
            with profiles.edit(self.path) as db:
                links = gitdata.apply(db, self.scope, links, local, target)
        self.checkpoint(head, blob, target, links)
        if restore:
            self.note = "已將 " + restore[:8] + " 回復為新版本。"
        elif push:
            self.note = "已合併、提交並推送。" if change else "已提交並推送。"
        else:
            self.note = "已拉取並套用。" if change else "本機與 GitHub 一致。"

    async def tick(self, now):
        if (
            not (self.repo and self.auto and self.due and self.idle())
            or self.center.active
            or self.center.busy
        ):
            return
        try:
            async with self.operation("自動同步"):
                if now < self.due:
                    mtime = self.path.stat().st_mtime_ns
                    if mtime == self.mtime or self.local() == self.base:
                        self.mtime = mtime
                        return
                await self.run(Run())
        except HTTPException:
            # Credentials, rate limits and remote races require explicit retry.
            self.due = None

    def routes(self, router):
        @router.post("/sync/github/connect")
        async def connect(data: Connect):
            require(not self.repo, "請先中斷 GitHub。")
            async with self.operation("連接儲存庫", connecting=True):
                await self.connect(data)
            return self.center.status()

        @router.post("/sync/github/disconnect")
        async def disconnect():
            async with self.operation("中斷連接"):
                self.disconnect()
            return self.center.status()

        @router.post("/sync/github/run")
        async def run(data: Run):
            async with self.operation("雙向同步"):
                await self.run(data)
            return self.center.status()

        @router.post("/sync/github/history")
        async def history():
            async with self.operation("讀取歷史版本"):
                await self.repo.check()
                self.rows = await self.repo.history()
            return self.center.status()

        @router.post("/sync/github/revert")
        async def revert(data: Revert):
            async with self.operation("回復版本"):
                await self.run(Run(), data)
            return self.center.status()

        @router.post("/sync/github/auto")
        async def auto(data: Toggle):
            async with self.operation("設定自動同步"):
                if data.enabled:
                    require(self.due or (self.base and not self.review and self.last), "請先完成一次同步。")
                self.auto = data.enabled
                self.due = int(time.time()) if self.auto else None
            return self.center.status()

        @router.get("/sync/github/review")
        async def review():
            require(self.review and not self.center.busy, "請重新同步後再查看差異。")
            return {"review": self.review, "conflicts": self.conflicts, **self.preview}
