import json

import httpx
import pytest
from fastapi.testclient import TestClient

from app.main import ORIGIN, create_app
from app.subscription import RESOURCE, SCOPE


def test_no_authorization_or_cross_origin(web):
    c, p, post, *_ = web
    assert c.get("/", headers={"host": "untrusted.test"}).status_code == 403
    assert c.post("/login", data={"csrf": "bad"}).status_code == 403
    assert post("/probe", model="example", credits="off", purchase="off").status_code == 403
    assert p.requests == []


def test_denial_and_bad_state(web):
    c, p, _, start, _ = web
    params = start()
    assert c.get("/auth/callback", params=dict(params, state="wrong")).status_code == 400
    c.get("/auth/callback", params={"state": params["state"], "error": "access_denied"})
    assert c.get("/auth/callback", params=params).status_code == 400
    assert not p.requests


@pytest.mark.parametrize("failure", ["scope", "nonce", "aud", "exp", "iss"])
def test_auth_failures(web, failure):
    c, p, post, _, login = web
    if failure == "scope":
        p.scope = "openid profile"
    else:
        p.claims[failure] = 0 if failure == "exp" else "wrong"
    login()
    assert "BLOCKED_AUTH" in c.get("/subscription").text
    assert post("/probe", model="example", credits="off", purchase="off").status_code == 403
    assert not p.calls


def test_guard_and_isolation(web, tmp_path):
    c, p, post, _, login = web
    login()
    assert "Example" in c.get("/subscription").text and "Hidden" not in c.get("/subscription").text
    assert post("/probe", model="example", purchase="off").status_code == 403
    assert post("/probe", model="example", credits="off").status_code == 403
    assert post("/probe", model="hidden", credits="off", purchase="off").status_code == 403
    assert not p.calls
    assert post("/probe", model="example", credits="off", purchase="off").status_code == 303
    assert len(p.calls) == 1
    assert post("/probe", model="example", credits="off", purchase="off").status_code == 403
    assert post("/probe", model="example", credits="off", purchase="off", step="2").status_code == 303
    assert len(p.calls) == 2
    first = json.loads(p.calls[0].content)["input"][0]["content"].split()[-1]
    assert first not in p.calls[1].content.decode()
    assert "req_demo" in c.get("/subscription").text
    assert post("/probe", model="example", credits="off", purchase="off", step="2").status_code == 403
    post("/logout")
    assert p.requests[-1].url.path.endswith("/revoke")
    saved = b"".join(f.read_bytes() for f in tmp_path.rglob("*") if f.is_file())
    assert b"req_demo" in saved
    for secret in ("access-fixture", "refresh-fixture", "demo-code", "demo@example.test", "unusable-test-key"):
        assert secret.encode() not in saved and secret not in c.get("/subscription").text


@pytest.mark.parametrize("status,expected", [(401,"BLOCKED_AUTH"), (403,"BLOCKED_AUTH"),
                                            (429,"BLOCKED_QUOTA"), (503,"BLOCKED_ENVIRONMENT")])
def test_no_retry_or_fallback(web, status, expected):
    c, p, post, _, login = web
    login()
    p.status = status
    for _ in range(2):
        post("/probe", model="example", credits="off", purchase="off")
    assert expected in c.get("/subscription").text and len(p.calls) == 1
    assert "access-fixture" not in c.get("/subscription").text


def test_no_success_if_stream_interrupted(web):
    c, p, post, _, login = web
    login()
    p.event = "response.in_progress"
    post("/probe", model="example", credits="off", purchase="off")
    assert "BLOCKED_ENVIRONMENT" in c.get("/subscription").text


def test_registration_reused_and_subject_checked(web):
    c, p, post, start, login = web
    login()
    initial = p.params
    post("/logout")
    p.subject = "different-user"
    params = start()
    assert p.params["client_id"] == "oaiapp_demo"
    assert "agent_name_hint" not in p.params
    assert p.params["ext_agent_host_id"] == initial["ext_agent_host_id"]
    assert p.params["state"] != initial["state"]
    c.get("/auth/callback", params=params)
    assert "BLOCKED_AUTH" in c.get("/subscription").text


def test_invalid_or_expired_registration(web):
    c, p, _, start, _ = web
    for client in ("", "dynamic_agent_client"):
        params = start()
        c.get("/auth/callback", params=dict(params, client_id=client))
        assert "BLOCKED_AUTH" in c.get("/subscription").text
    params = start()
    s = c.app.state.check
    s.pending = (*s.pending[:3], 0)
    c.get("/auth/callback", params=params)
    assert not p.requests
    assert "BLOCKED_AUTH" in c.get("/subscription").text


def test_official_origin_and_secret_free_redirect(web):
    c, p, post, start, _ = web
    start()
    assert p.params["agent_name_hint"] == "Doremi"
    assert p.params["client_id"] == "dynamic_agent_client"
    assert p.params["code_challenge_method"] == "S256"
    assert p.params["scope"] == SCOPE
    assert "code_verifier" not in p.params
    assert p.params["resource"] == RESOURCE
    r = c.post("/login", headers={"Origin": ORIGIN}, data={"csrf": "invalid"})
    assert r.status_code == 403
    assert c.get("/subscription").headers["cache-control"] == "no-store"
    assert post("/logout").status_code == 303
    assert c.get("/auth/callback", params={"code": "fake", "state": p.params["state"]}).status_code == 400


def test_expired_access_stops_before_inference(web):
    c, p, post, _, login = web
    login()
    c.app.state.check.expires = 0
    post("/probe", model="example", credits="off", purchase="off")
    assert "BLOCKED_AUTH" in c.get("/subscription").text and not p.calls


def test_persistent_registration_without_tokens(web, tmp_path):
    c, p, post, _, login = web
    login()
    assert "已連接 ChatGPT" in c.get("/subscription").text
    post("/welcome")
    post("/logout")
    with TestClient(create_app(tmp_path, httpx.MockTransport(p)), base_url=ORIGIN,
                    follow_redirects=False) as fresh:
        s = fresh.app.state.check
        assert s.profile["host"] == p.params["ext_agent_host_id"]
        assert s.profile["client"] == "oaiapp_demo"
        assert s.profile["welcomed"] is True
        assert not s.access and not s.refresh and s.status == "WAITING_APPROVAL"
        assert (tmp_path / "registration.json").stat().st_mode & 0o077 == 0


def test_host_id_is_uuid4_urn_on_first_login(web):
    from uuid import UUID
    _, p, _, start, _ = web
    start()
    sent = p.params["ext_agent_host_id"]
    assert UUID(sent).version == 4
    assert sent == UUID(sent).urn


def test_migrate_bare_uuid_without_changing_host(tmp_path):
    from uuid import uuid4
    host = uuid4()
    registration = tmp_path / "registration.json"
    registration.write_text(json.dumps({"host": str(host), "client": "oaiapp_demo"}))
    for _ in range(2):
        with TestClient(create_app(tmp_path), base_url=ORIGIN) as c:
            assert c.app.state.check.profile["host"] == host.urn
            assert json.loads(registration.read_text()) == {"host": host.urn, "client": "oaiapp_demo"}


def test_distinct_ids_when_server_omits_request_header(web, tmp_path):
    from uuid import UUID
    c, p, post, _, login = web
    p.request_id = None
    login()
    for step in ("1", "2"):
        post("/probe", model="example", credits="off", purchase="off", step=step)
    records = [json.loads(line) for line in (tmp_path / "checks.jsonl").read_text().splitlines()]
    assert len(records) == len(p.calls) == 2
    assert len({r["client_request_id"] for r in records}) == 2
    for record, call in zip(records, p.calls):
        assert record["request_id"] is None
        assert record["response_id"] == "resp_demo"
        assert record["client_request_id"] == call.headers["x-client-request-id"]
        assert UUID(record["client_request_id"]).version == 4
        assert record["client_request_id"] in c.get("/subscription").text
    assert "resp_demo" in c.get("/subscription").text


def test_failed_request_trace_not_attached_to_new_login(web, tmp_path):
    c, p, post, start, login = web
    login()
    p.status = 429
    post("/probe", model="example", credits="off", purchase="off")
    post("/logout")
    params = start()
    c.get("/auth/callback", params={"state": params["state"], "error": "access_denied"})
    failure, denied = [json.loads(line) for line in (tmp_path / "checks.jsonl").read_text().splitlines()]
    assert failure["client_request_id"] == p.calls[0].headers["x-client-request-id"]
    assert not denied.get("client_request_id") and not denied.get("request_id")
