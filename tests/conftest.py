import base64
import hashlib
import json
import time
from urllib.parse import parse_qs, urlparse

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from fastapi.testclient import TestClient

from app.main import ORIGIN, create_app
from app.subscription import ISSUER, RESOURCE, SCOPE


@pytest.fixture(scope="module")
def signing_key():
    return rsa.generate_private_key(public_exponent=65537, key_size=2048)


class Provider:
    """Local OAuth and SSE fixtures only. Never contacts the real endpoints."""
    def __init__(self, key):
        self.key = key
        self.requests = []
        self.replies = []
        self.scope = SCOPE
        self.claims = {}
        self.status = 200
        self.event = "response.completed"
        self.subject = "demo-user"
        self.request_id = "req_demo"

    def __call__(self, req):
        self.requests.append(req)
        if req.url.path == "/api/accounts/oauth/token":
            form = parse_qs(req.content.decode())
            assert form["client_id"] == ["oaiapp_demo"]
            assert form["redirect_uri"] == [ORIGIN + "/auth/callback"]
            assert form["resource"] == [RESOURCE]
            digest = hashlib.sha256(form["code_verifier"][0].encode()).digest()
            assert base64.urlsafe_b64encode(digest).decode().rstrip("=") == self.params["code_challenge"]
            token = jwt.encode(dict({"iss": ISSUER, "aud": "oaiapp_demo", "sub": self.subject,
                                     "exp": int(time.time()) + 600, "nonce": self.params["nonce"],
                                     "email": "demo@example.test"}, **self.claims),
                               self.key, algorithm="RS256", headers={"kid": "k"})
            return httpx.Response(200, json={"scope": self.scope, "id_token": token,
                "access_token": "access-fixture", "refresh_token": "refresh-fixture",
                "token_type": "Bearer", "expires_in": 600})
        if req.url.path == "/.well-known/jwks.json":
            key = json.loads(jwt.algorithms.RSAAlgorithm.to_jwk(self.key.public_key()))
            return httpx.Response(200, json={"keys": [dict(key, kid="k", alg="RS256")]})
        if req.url.path == "/api/accounts/oauth/revoke":
            return httpx.Response(200)
        assert req.headers["Authorization"] == "Bearer access-fixture"
        if req.url.path == "/v1/models":
            return httpx.Response(200, json={"models": [
                {"visibility": "list", "slug": "example", "display_name": "Example"},
                {"visibility": "hidden", "slug": "hidden", "display_name": "Hidden"}]})
        assert str(req.url) == RESOURCE + "/responses"
        if self.status != 200:
            return httpx.Response(self.status, json={"error": {"message": "access-fixture"}})
        body = json.loads(req.content)
        assert body["stream"] is True and body["store"] is False
        assert body["model"] == "example"
        text = self.replies.pop(0) if self.replies else body["input"][-1]["content"].split()[-1]
        if isinstance(text, int):
            return httpx.Response(text, json={"error":"fixture"})
        events = [{"type": "response.output_text.delta", "delta": text},
                  {"type": self.event, "response": {"status": "completed", "id": "resp_demo", "usage": {"total_tokens": 8}}}]
        headers = {"content-type": "text/event-stream"}
        if self.request_id:
            headers["x-request-id"] = self.request_id
        return httpx.Response(200, headers=headers,
                              text="".join(f"data: {json.dumps(e)}\n\n" for e in events))

    @property
    def calls(self):
        return [r for r in self.requests if r.url.path == "/v1/responses"]


@pytest.fixture
def web(tmp_path, signing_key, monkeypatch):
    monkeypatch.setenv("OPENAI_API_KEY", "unusable-test-key")
    p = Provider(signing_key)
    app = create_app(tmp_path, httpx.MockTransport(p))
    with TestClient(app, base_url=ORIGIN, follow_redirects=False) as c:
        def post(path, **data):
            return c.post(path, headers={"Origin": ORIGIN}, data={"csrf": app.state.check.csrf, **data})
        def start():
            url = urlparse(post("/login").headers["location"])
            assert url.netloc == "auth.openai.com"
            p.params = {k: v[0] for k, v in parse_qs(url.query).items()}
            return dict(code="demo-code", state=p.params["state"], client_id="oaiapp_demo")
        def login():
            c.get("/auth/callback", params=start())
        yield c, p, post, start, login
