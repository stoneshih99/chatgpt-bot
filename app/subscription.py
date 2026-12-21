"""Independent ChatGPT and optional Gemini sessions. No API key provider."""
import base64
import hashlib
import json
import os
import secrets
import time
import uuid
from contextvars import ContextVar
from datetime import datetime, timezone
from pathlib import Path
from urllib.parse import urlencode

import httpx
import jwt

ISSUER = "https://auth.openai.com"
RESOURCE = "https://api.openai.com/v1"
SCOPE = "openid profile email offline_access resource.invoke chatgpt.tokens.use.direct"
DYNAMIC = "dynamic_agent_client"
GEMINI_PREFIX = "agy:"


def is_gemini(model):
    return model.startswith(GEMINI_PREFIX)


class Blocked(Exception):
    def __init__(self, status, reason):
        self.status = status
        self.reason = reason
        super().__init__(status)


def check_response(response):
    status = response.status_code
    if status == 200:
        return
    if status == 429:
        raise Blocked("BLOCKED_QUOTA", "額度或應用上限已到，請查看官方用量頁。")
    if status in (401, 403) or (status == 400 and response.url.host == "auth.openai.com"):
        raise Blocked("BLOCKED_AUTH", f"官方未接受授權或資格（HTTP {status}）。")
    raise Blocked("BLOCKED_ENVIRONMENT", f"服務未完成請求（HTTP {status}）。")


def save_json(path: Path, data):
    tmp = path.with_suffix(".tmp")
    with os.fdopen(os.open(tmp, os.O_CREAT | os.O_TRUNC | os.O_WRONLY, 0o600), "w") as f:
        json.dump(data, f, ensure_ascii=False, indent=2)
    tmp.replace(path)


step_trace = ContextVar("step_trace", default=None)


class SubscriptionCheck:
    def __init__(self, root, http, redirect):
        root.mkdir(mode=0o700, parents=True, exist_ok=True)
        self.registration = root / "registration.json"
        if not self.registration.exists():
            save_json(self.registration, {"host": uuid.uuid4().urn})
        self.profile = json.loads(self.registration.read_text())
        # SIWC requires a UUID URI. Keep the original host when upgrading.
        host = uuid.UUID(self.profile["host"])
        if host.version != 4:
            raise ValueError("本機註冊資料必須使用 UUIDv4。")
        if self.profile["host"] != host.urn:
            self.profile["host"] = host.urn
            save_json(self.registration, self.profile)
        self.report = root / "checks.jsonl"
        self.http = http
        self.redirect = redirect
        self.csrf = secrets.token_urlsafe()
        self.pending = None
        self.access = self.refresh = None
        self.email = ""
        self.expires = 0
        self.models = {}
        self.results = []
        self.status = "WAITING_APPROVAL"
        self.detail = "等待你在 OpenAI 官方頁面授權。"
        self.enabled = False
        self.scheduled_grants = {}
        self.gemini = None
        self.gemini_error = ""
        self.welcome = False
        self.trace = {}

    def chatgpt_authorized(self):
        return bool(self.access and time.monotonic() < self.expires
                    and self.status in ("READY", "CHECKED") and self.models)

    def catalog(self, *, ready=False):
        models = dict(self.models) if self.chatgpt_authorized() and (self.enabled or not ready) else {}
        if self.gemini:
            models.update(self.gemini.models)
        return models

    def grant_schedule(self, sid, model, bot_models):
        self.scheduled_grants[sid] = {
            "gemini" if is_gemini(m) else "chatgpt" for m in (model, *bot_models.values())}

    def revoke_schedules(self, provider):
        for sid, providers in list(self.scheduled_grants.items()):
            if provider in providers:
                del self.scheduled_grants[sid]

    def disconnect_gemini(self, error=""):
        self.gemini = None
        self.gemini_error = error
        self.revoke_schedules("gemini")

    def begin(self):
        self.trace = {}
        verifier = secrets.token_urlsafe(48)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).decode().rstrip("=")
        state, nonce = secrets.token_urlsafe(), secrets.token_urlsafe()
        self.pending = (state, nonce, verifier, time.monotonic() + 600)
        params = dict(client_id=self.profile.get("client", DYNAMIC), response_type="code",
                      redirect_uri=self.redirect, resource=RESOURCE, scope=SCOPE, state=state,
                      nonce=nonce, code_challenge=challenge, code_challenge_method="S256",
                      ext_agent_host_id=self.profile["host"])
        if "client" not in self.profile:
            params["agent_name_hint"] = "Doremi"
        self.status = "WAITING_APPROVAL"
        self.detail = "請在 OpenAI 完成授權。若已關閉視窗，可重新登入。"
        return ISSUER + "/api/accounts/authorize?" + urlencode(params)

    async def authorize(self, query):
        if not self.pending or not secrets.compare_digest(query.get("state", "").encode(), self.pending[0].encode()):
            return False
        _, nonce, verifier, deadline = self.pending
        self.pending = None
        client = query.get("client_id", self.profile.get("client"))
        if "error" in query or time.monotonic() >= deadline or not query.get("code"):
            raise Blocked("BLOCKED_AUTH", "授權已取消、逾時或未完成。")
        if not client or client == DYNAMIC or client != self.profile.get("client", client):
            raise Blocked("BLOCKED_AUTH", "應用程式註冊資料不符。")
        response = await self.http.post(ISSUER + "/api/accounts/oauth/token", data=dict(
            grant_type="authorization_code", client_id=client, code=query["code"],
            code_verifier=verifier, redirect_uri=self.redirect, resource=RESOURCE))
        check_response(response)
        tokens = response.json()
        self.refresh = tokens.get("refresh_token")
        self.session_client = client
        keys = await self.http.get(ISSUER + "/.well-known/jwks.json")
        check_response(keys)
        try:
            kid = jwt.get_unverified_header(tokens["id_token"])["kid"]
            key = jwt.PyJWKSet.from_dict(keys.json())[kid].key
            claims = jwt.decode(tokens["id_token"], key, algorithms=["RS256"],
                                audience=client, issuer=ISSUER,
                                options={"require": ["sub", "exp", "nonce", "aud", "iss"]})
            if claims["nonce"] != nonce or not claims["sub"]:
                raise ValueError
            identity = hashlib.sha256(claims["sub"].encode()).hexdigest()
            if self.profile.get("identity", identity) != identity:
                raise ValueError
        except (jwt.PyJWTError, ValueError, KeyError, TypeError, AttributeError):
            raise Blocked("BLOCKED_AUTH", "登入身分驗證失敗，未啟用推論。") from None

        self.profile.update(client=client, identity=identity)
        save_json(self.registration, self.profile)
        if ("chatgpt.tokens.use.direct" not in tokens.get("scope", "").split()
                or tokens.get("token_type", "").lower() != "bearer" or not tokens.get("access_token")):
            raise Blocked("BLOCKED_AUTH", "未取得 ChatGPT 訂閱推論權限。")
        self.expires = time.monotonic() + int(tokens["expires_in"]) - 15
        self.access = tokens["access_token"]
        self.email = claims.get("email", "") or "已驗證的帳號"
        models = await self.http.get(RESOURCE + "/models", headers=self.headers())
        check_response(models)
        self.models = {m["slug"]: m["display_name"] for m in models.json()["models"]
                       if m.get("visibility") == "list" and m.get("slug") and not is_gemini(m["slug"])}
        if not self.models:
            raise Blocked("BLOCKED_AUTH", "此帳號沒有列出可測試的模型。")
        self.welcome = not self.profile.get("welcomed", False)
        self.status = "READY"
        self.detail = "已取得訂閱授權。尚未送出推論，請先核對費用設定。"
        self.results = []
        return True

    def headers(self):
        if not self.access or time.monotonic() >= self.expires:
            raise Blocked("BLOCKED_AUTH", "短期授權已到期，請登出後重新登入。")
        return {"Authorization": "Bearer " + self.access}

    async def sign_out(self):
        self.access = self.pending = None
        self.models = {}
        self.email = ""
        self.enabled = False
        self.revoke_schedules("chatgpt")
        self.welcome = False
        self.results = []
        self.csrf = secrets.token_urlsafe()
        self.status = "WAITING_APPROVAL"
        self.detail = "已清除本機工作階段。"
        refresh, self.refresh = self.refresh, None
        if refresh:
            try:
                result = await self.http.post(ISSUER + "/api/accounts/oauth/revoke", data={
                    "token": refresh, "token_type_hint": "refresh_token", "client_id": self.session_client})
                if result.status_code == 200:
                    self.detail += "官方已回覆撤銷成功。"
                    return
            except httpx.HTTPError:
                pass
            self.detail += "遠端撤銷未確認，請到 ChatGPT 設定檢查登入連線。"

    def record(self, **fields):
        event = dict(at=datetime.now(timezone.utc).isoformat(), status=self.status,
                     route="SIWC", **fields)
        with os.fdopen(os.open(self.report, os.O_APPEND | os.O_CREAT | os.O_WRONLY, 0o600), "a") as f:
            f.write(json.dumps(event, ensure_ascii=False) + "\n")

    async def probe(self, model):
        bot = ("Research", "Engineer")[len(self.results)]
        marker = bot.upper() + "-" + secrets.token_hex(4)
        body = {"model": model, "store": False, "stream": True,
                "input": [{"role": "user", "content": "Reply with exactly this code and nothing else: " + marker}]}
        text = ""
        usage = None
        async for event in self.stream(body):
            if "delta" in event:
                text += event["delta"]
            else:
                usage = event["tokens"]
        if text.strip() != marker:
            raise Blocked("BLOCKED_ENVIRONMENT", "已收到回覆，但內容不符合這次測試。")
        result = dict(bot=bot, model=model, output=marker, tokens=usage, **self.trace)
        self.results.append(result)
        self.status = "CHECKED" if len(self.results) == 2 else "READY"
        self.detail = "回覆符合測試內容。請在官方用量頁核對實際扣抵。"
        self.record(event="response.completed", controls="user_confirmed", **result)
        return usage

    async def stream(self, body):
        trace = step_trace.get()
        if trace is None:
            self.trace = trace = {}
        if is_gemini(body["model"]):
            if not self.gemini:
                raise Blocked("BLOCKED_AUTH", "請重新連接 Gemini。")
            try:
                text, tokens = await self.gemini.run(body)
            except Blocked as exc:
                self.disconnect_gemini(exc.reason)
                raise
            yield {"delta": text}
            yield {"tokens": tokens}
            return
        headers = self.headers()
        trace["client_request_id"] = str(uuid.uuid4())
        headers["X-Client-Request-Id"] = trace["client_request_id"]
        async with self.http.stream("POST", RESOURCE + "/responses", json=body,
                                    headers=headers) as response:
            trace["request_id"] = response.headers.get("x-request-id")
            check_response(response)
            async for event in read_stream(response):
                if "response_id" in event:
                    trace["response_id"] = event["response_id"]
                yield event


async def read_stream(response):
    async for line in response.aiter_lines():
        if not line.startswith("data:"):
            continue
        payload = line[5:].strip()
        if payload == "[DONE]":
            break
        event = json.loads(payload)
        kind = event["type"]
        if kind == "response.output_text.delta":
            yield {"delta": event["delta"]}
        elif kind == "response.completed" and event["response"]["status"] == "completed":
            result = event["response"]
            yield {"tokens": (result.get("usage") or {}).get("total_tokens"), "response_id": result.get("id")}
            return
        elif kind in ("error", "response.failed", "response.incomplete"):
            code = (event.get("response", {}).get("error") or event.get("error") or event).get("code")
            if code in ("subscription_sharing_usage_limit_exceeded", "rate_limit_exceeded", "usage_limit_reached"):
                raise Blocked("BLOCKED_QUOTA", "額度受限，請查看官方用量頁。")
            if code == "subscription_sharing_usage_unavailable":
                raise Blocked("BLOCKED_ENVIRONMENT", "暫時無法確認訂閱用量，已停止，未自動重送。")
            if code in ("subscription_sharing_user_not_eligible", "subscription_sharing_invalid_user"):
                raise Blocked("BLOCKED_AUTH", "目前帳號無法使用訂閱推論。")
            break
    raise Blocked("BLOCKED_ENVIRONMENT", "沒有收到完整的成功回覆，已停止測試。")
