"""Fake SIWC, fake CLI, and an optional native CLI against the same local-only transport."""
import asyncio
import json
from pathlib import Path
import shutil
import sys
import tomllib
from types import SimpleNamespace

import httpx
import pytest

from app import codex_review as cr
from app.subscription import Blocked

MODEL = "gpt-5.4"
SOURCE = "def add(a, b):\n    return a + b"
RESULT = "建議加入整數及空值測試。"

# A separate process exercises stdio, environment, one-use HTTP, cancellation and cleanup.
STUB = r"""
import http.client,json,os,sys,tomllib
from pathlib import Path
from urllib.parse import urlsplit
mode=sys.argv[1]
config=tomllib.loads((Path(os.environ["CODEX_HOME"])/"config.toml").read_text())
url=urlsplit(config["model_providers"]["doremi_review"]["base_url"])
assert url.hostname=="127.0.0.1"
assert os.environ["HOME"]==os.environ["CODEX_HOME"]==os.environ["TMPDIR"]
assert os.getcwd()==os.path.join(os.environ["HOME"],"empty") and not os.listdir()
assert not any(name in os.environ for name in ("OPENAI_API_KEY","CODEX_API_KEY","ACCESS_TOKEN"))
assert "only-workbench" not in str(os.environ)
def send(**obj): print(json.dumps(obj),flush=True)
for line in sys.stdin:
    msg=json.loads(line)
    p=msg["params"]
    method=msg["method"]
    if method=="initialize":
        assert p["clientInfo"]["name"]=="Doremi"
        result={}
    elif method=="initialized":
        continue
    elif method=="config/read":
        if mode=="bad_config":config["features"]["shell_tool"]=True
        result={"config":config}
    elif method=="thread/start":
        assert p["ephemeral"] and p["environments"]==[] and p["dynamicTools"]==[]
        assert p["allowProviderModelFallback"] is False and p["sandbox"]=="read-only"
        model=p["model"]
        result={"model":model,"modelProvider":p["modelProvider"],"cwd":os.getcwd(),
                "approvalPolicy":"never","sandbox":{"type":"readOnly","networkAccess":False},
                "thread":{"id":"tid","environments":[]},"instructionSources":[]}
    else:
        assert method=="turn/start"
        if mode=="action":
            send(id=123,method="requestApproval",params={})
            continue
        send(id=msg["id"],result={"turn":{"id":"turn"}})
        if mode=="illegal_item":
            send(method="item/started",params={"item":{"type":"commandExecution"}})
            continue
        if mode=="hang":
            import time
            time.sleep(20)
        text=p["input"][0]["text"] if mode!="alter" else "different"
        body={"model":model,"stream":True,"input":[{"role":"developer","content":"local only"},
            {"role":"user","content":[{"type":"input_text","text":text}]}]}
        question={"type":"function","name":"request_user_input"}
        namespace={"type":"namespace","name":"message_user","tools":[question]}
        extra={"type":"function","name":"shell"}
        if mode=="question":body["tools"]=[question]
        if mode=="namespace":body["tools"]=[namespace]
        if mode=="other_tool":body["tools"]=[namespace,extra]
        if mode=="nested_tool":body["tools"]=[dict(namespace,tools=[question,extra])]
        if mode=="wrong_namespace":body["tools"]=[dict(namespace,name="other")]
        if mode=="wrong_type":body["tools"]=[dict(question,type="custom")]
        http=http.client.HTTPConnection("127.0.0.1",url.port)
        auth="invalid" if mode=="unauthorized" else os.environ["DOREMI_ONCE"]
        http.request("POST","/v1/responses",json.dumps(body),{"Authorization":"Bearer "+auth})
        payload=http.getresponse().read().decode()
        if mode=="twice":
            try:
                http.request("POST","/v1/responses",json.dumps(body),{"Authorization":"Bearer "+auth})
            except OSError:pass
            else:raise AssertionError("second connection accepted")
        for chunk in payload.splitlines():
            if not chunk.startswith("data:"):continue
            event=json.loads(chunk[5:])
            if event["type"]=="response.output_text.delta":
                send(method="item/agentMessage/delta",params={"delta":event["delta"] if mode!="mismatch" else "other"})
        send(method="turn/completed",params={"turn":{"id":"turn","status":"completed","items":[]}})
        continue
    send(id=msg["id"],result=result)
"""


def events(answer=RESULT):
    msg = {"type": "message", "role": "assistant", "id": "msg_mock",
           "content": [{"type": "output_text", "text": answer}]}
    return [{"type": "response.created", "response": {"id": "resp_mock"}},
            {"type": "response.output_item.added", "item": {**msg, "content": []}},
            {"type": "response.output_text.delta", "delta": answer},
            {"type": "response.output_item.done", "item": msg},
            {"type": "response.completed", "response": {"id": "resp_mock", "status": "completed", "output": [msg]}}]


async def run(mode="ok", status=200, frames=None, check_attrs=None, text=SOURCE, started=None):
    requests = []

    async def endpoint(request):
        requests.append(request)
        if started:
            started.set()
            await asyncio.Event().wait()
        stream = frames if frames is not None else events()
        return httpx.Response(status, text="".join("data: " + json.dumps(e) + "\n\n" for e in stream),
                              headers={"content-type": "text/event-stream"})

    async with httpx.AsyncClient(transport=httpx.MockTransport(endpoint)) as http:
        check = SimpleNamespace(stopped=False, enabled=True, status="CHECKED", models={MODEL}, http=http,
                                headers=lambda: {"Authorization": "Bearer only-workbench"})
        vars(check).update(check_attrs or {})
        try:
            return await cr.review(check, MODEL, text)
        finally:
            assert len(requests) <= 1
            for request in requests:
                assert request.method == "POST" and str(request.url) == "https://api.openai.com/v1/responses"
                assert request.headers["Authorization"] == "Bearer only-workbench"
                assert json.loads(request.content) == {"model": MODEL, "stream": True, "store": False,
                    "instructions": cr.INSTRUCTIONS, "input": [{"role": "user", "content": text}]}
            if mode == "no_call":
                assert not requests


@pytest.fixture
def fake(monkeypatch):
    launch = asyncio.create_subprocess_exec
    state = SimpleNamespace(mode="ok", proc=None, root=None)
    monkeypatch.setattr(cr, "_binary", lambda: Path(sys.executable))
    monkeypatch.setenv("OPENAI_API_KEY", "not-sent")
    monkeypatch.setenv("ACCESS_TOKEN", "not-sent")

    async def spawn(binary, *args, **kwargs):
        assert args == ("app-server", "--listen", "stdio://", "--strict-config")
        state.root = Path(kwargs["env"]["HOME"])
        assert not (state.root / "auth.json").exists()
        state.proc = await launch(binary, "-I", "-c", STUB, state.mode, **kwargs)
        return state.proc

    monkeypatch.setattr(asyncio, "create_subprocess_exec", spawn)
    yield state
    if state.proc is not None:
        assert state.proc.returncode is not None and not state.root.exists()


@pytest.mark.parametrize("mode", ["ok", "twice", "question", "namespace"])
def test_one_approved_request(fake, mode):
    fake.mode = mode
    assert asyncio.run(run()) == RESULT


@pytest.mark.parametrize("mode", ["bad_config", "alter", "action", "unauthorized", "illegal_item",
                                  "other_tool", "nested_tool", "wrong_namespace", "wrong_type"])
def test_refuses_unapproved_actions_and_changed_input(fake, mode):
    fake.mode = mode
    with pytest.raises(ValueError, match="未完成"):
        asyncio.run(run("no_call"))


@pytest.mark.parametrize("code,kind", [(401, "BLOCKED_AUTH"), (403, "BLOCKED_AUTH"), (429, "BLOCKED_QUOTA")])
def test_account_errors(fake, code, kind):
    with pytest.raises(Blocked) as error:
        asyncio.run(run(status=code))
    assert error.value.status == kind


@pytest.mark.parametrize("attrs", [{"enabled": False}, {"models": {}}, {"stopped": True}, {"status": "BLOCKED_AUTH"}])
def test_preconditions(fake, attrs):
    with pytest.raises(ValueError):
        asyncio.run(run("no_call", check_attrs=attrs))
    assert fake.proc is None


@pytest.mark.parametrize("text", [" ", "/private/code.py", "a/b.py", "src/main", "file:///file", "x"*64001], ids=range(6))
def test_reject_files_and_invalid_input(fake, text):
    with pytest.raises(ValueError):
        asyncio.run(run("no_call", text=text))
    assert fake.proc is None


def test_malformed_replies_never_return_partial_or_tool_output(fake):
    for frames in (events()[:-1], events("x" * 64001), [{"type": "response.output_item.added",
                                                          "item": {"type": "function_call"}}]):
        with pytest.raises(ValueError):
            asyncio.run(run(frames=frames))
    fake.mode = "mismatch"
    with pytest.raises(ValueError):
        asyncio.run(run())


def test_timeout(fake, monkeypatch):
    fake.mode = "hang"
    monkeypatch.setattr(cr, "TIMEOUT", 0.25)
    with pytest.raises(ValueError, match="逾時"):
        asyncio.run(run("no_call"))


def test_cancel_stops_stream_and_child(fake):
    async def cancel():
        started = asyncio.Event()
        job = asyncio.create_task(run(started=started))
        await asyncio.wait_for(started.wait(), 3)
        job.cancel()
        with pytest.raises(asyncio.CancelledError):
            await job

    asyncio.run(cancel())


def test_no_cli_has_no_fallback(monkeypatch):
    monkeypatch.setattr(shutil, "which", lambda _: None)
    assert not cr.available()
    with pytest.raises(ValueError, match="原生"):
        asyncio.run(run("no_call"))


def test_native_mac_cli_offline(monkeypatch):
    if not cr.available() or not shutil.which("sandbox-exec"):
        pytest.skip("Requires native Codex and macOS sandbox-exec for offline integration")
    launch = asyncio.create_subprocess_exec

    async def restricted(binary, *args, **options):
        path = Path(options["env"]["HOME"]) / "config.toml"
        provider = tomllib.loads(path.read_text())["model_providers"][cr.PROVIDER]
        port = int(provider["base_url"].split(":")[-1].split("/")[0])
        policy = ('(version 1)(allow default)(deny network-outbound)'
                  f'(allow network-outbound (remote tcp "localhost:{port}"))')
        return await launch("/usr/bin/sandbox-exec", "-p", policy, binary, *args, **options)

    monkeypatch.setattr(asyncio, "create_subprocess_exec", restricted)
    monkeypatch.setattr(cr, "TIMEOUT", 10)
    assert asyncio.run(run()) == RESULT
