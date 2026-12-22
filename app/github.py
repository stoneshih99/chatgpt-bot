"""One encrypted document per Git commit, written with GitHub's blob SHA precondition."""

import asyncio
import base64
import json
import os
import re

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM
from cryptography.hazmat.primitives.kdf.scrypt import Scrypt
from fastapi import HTTPException

from . import gitdata

FILE = "doremi-v1.bin"
LIMIT = 1_000_000
MAGIC = b"DoremiGit\x01"
SHA = r"[a-f0-9]{40}"
STALE = "GitHub 版本已變更，請重新同步後再確認。"


def require(condition, message):
    if not condition:
        raise HTTPException(409, message)


def sha(value):
    require(re.fullmatch(SHA, value), "GitHub 版本編號無效。")
    return value


def derive(password, salt):
    return AESGCM(Scrypt(salt=salt, length=32, n=2**15, r=8, p=3).derive(password.encode()))


def canonical(data):
    return json.dumps(data, sort_keys=True, ensure_ascii=False, separators=(",", ":")).encode()


class Repository:
    def __init__(self, http, token):
        self.http = http
        self.token = token
        self.identity = None
        self.key = None

    async def api(self, path, method="GET", *, missing=False, **kwargs):
        headers = {
            "Accept": "application/vnd.github+json",
            "Authorization": "Bearer " + self.token,
            "User-Agent": "Doremi-sync",
            "Cache-Control": "no-cache",
        }
        async with self.http.stream(
            method, "https://api.github.com" + path, headers=headers, follow_redirects=False, **kwargs
        ) as resp:
            if missing and resp.status_code == 404:
                return None
            if resp.status_code in (401, 403, 404, 429):
                raise HTTPException(409, "請確認 GitHub 權杖、私人儲存庫名稱、Contents 讀寫權限與 API 額度。")
            if resp.status_code in (409, 422):
                raise HTTPException(
                    409, STALE if method == "PUT" else "GitHub 拒絕操作，請確認名稱、分支與建立權限。"
                )
            require(resp.status_code in (200, 201), "GitHub 回應異常或要求重新導向，已停止同步。")
            raw = bytearray()
            async for chunk in resp.aiter_bytes():
                raw.extend(chunk)
                require(len(raw) <= 2_500_000, "GitHub 回應過大，請使用專用的同步儲存庫。")
            return json.loads(raw)

    async def connect(self, name, mode):
        user = await self.api("/user")
        login = user["login"]
        require(
            re.fullmatch(r"[a-zA-Z0-9-]+", login)
            and name not in (".", "..")
            and not name.lower().endswith(".git"),
            "請輸入個人儲存庫的名稱，不含網址、帳號或 .git。",
        )
        self.owner_id = user["id"]
        self.full = f"{login}/{name}"
        self.path = "/repos/" + self.full
        if mode == "create":
            await self.api("/user/repos", "POST", json={"name": name, "private": True, "auto_init": True})
        await self.check()
        if mode != "join":
            files = await self.api(self.path + "/contents/", missing=True)
            if files is None:
                # A 404 by itself does not establish that a repository is empty.
                require(
                    await self.api(self.path + "/branches", params={"per_page": 1}) == [],
                    "無法確認儲存庫為空白，請先建立 README。",
                )
            else:
                require(
                    isinstance(files, list)
                    and all(row["path"] == "README.md" and row["type"] == "file" for row in files),
                    "初始化只接受空白或僅有 README.md 的私人儲存庫。已有同步檔請選「加入」。",
                )

    async def check(self):
        info = await self.api(self.path)
        require(
            info["private"] is True
            and info["visibility"] == "private"
            and info["owner"]["id"] == self.owner_id
            and info["owner"]["type"] == "User"
            and info["full_name"].lower() == self.full.lower()
            and not info["fork"]
            and not info["archived"]
            and not info["disabled"],
            "僅允許本人擁有、可使用、未封存且非 Fork 的私人儲存庫。",
        )
        identity = {"repo": info["id"], "branch": info["default_branch"]}
        require(self.identity is None or self.identity == identity, "儲存庫身分或預設分支改變，已停止同步。")
        self.identity = identity

    async def check_history(self, previous, head):
        if previous and previous != head:
            result = await self.api(
                self.path + "/compare/" + sha(previous) + "..." + sha(head), params={"per_page": 1}
            )
            require(
                result["merge_base_commit"]["sha"] == previous,
                "GitHub 歷史已改寫或尚未更新。請先確認遠端分支，已停止同步。",
            )

    async def history(self, limit=30):
        rows = await self.api(
            self.path + "/commits", params={"sha": self.identity["branch"], "path": FILE, "per_page": limit}
        )
        require(isinstance(rows, list) and rows, "沒有找到 Doremi 同步版本，請確認儲存庫或先初始化。")
        return [{"id": sha(r["sha"]), "time": r["commit"]["committer"]["date"]} for r in rows]

    async def unlock(self, password, salt=None):
        self.salt = salt if salt is not None else os.urandom(16)
        self.key = await asyncio.to_thread(derive, password, self.salt)

    def seal(self, scope, data):
        gitdata.validate(data, scope)
        raw = canonical({"scope": scope.model_dump(), "data": data})
        nonce = os.urandom(12)
        blob = MAGIC + self.salt + nonce + self.key.encrypt(nonce, raw, MAGIC + canonical(self.identity))
        require(len(blob) <= LIMIT, f"加密同步檔超過 {LIMIT:,} 位元組上限，請縮小同步範圍。")
        return base64.b64encode(blob).decode()

    async def fetch(self, commit, password=None):
        result = await self.api(self.path + "/contents/" + FILE, params={"ref": sha(commit)})
        require(
            result["type"] == "file" and 0 < result["size"] <= LIMIT and result["encoding"] == "base64",
            "GitHub 同步檔格式或大小不符。",
        )
        blob = base64.b64decode(result["content"].replace("\n", ""), validate=True)
        require(
            len(blob) == result["size"] and blob.startswith(MAGIC) and len(blob) >= len(MAGIC) + 44,
            "GitHub 同步檔已損毀或版本不相容。",
        )
        start = len(MAGIC)
        salt = blob[start : start + 16]
        if password is not None:
            await self.unlock(password, salt)
        require(salt == self.salt, "同步檔識別已改變，請檢查 GitHub 歷史版本。")
        try:
            raw = self.key.decrypt(
                blob[start + 16 : start + 28], blob[start + 28 :], MAGIC + canonical(self.identity)
            )
        except InvalidTag:
            raise HTTPException(409, "同步密碼不符，或 GitHub 同步檔驗證失敗。") from None
        payload = json.loads(raw)
        scope = gitdata.Scope.model_validate(payload["scope"])
        data = payload["data"]
        gitdata.validate(data, scope)
        return sha(result["sha"]), scope, data

    async def push(self, content, previous, restore):
        await self.check()
        body = {
            "message": "Doremi: " + ("restore " + restore[:8] if restore else "sync"),
            "content": content,
            "branch": self.identity["branch"],
        }
        if previous:
            body["sha"] = sha(previous)
        result = await self.api(self.path + "/contents/" + FILE, "PUT", json=body)
        return sha(result["commit"]["sha"]), sha(result["content"]["sha"])
