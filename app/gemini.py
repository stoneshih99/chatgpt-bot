"""Hand a complete Bot task to Google's unmodified Antigravity agent."""
import asyncio
from dataclasses import dataclass
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
import tempfile

from .subscription import Blocked, GEMINI_PREFIX

# These overrides are scoped to the agent invocation. Never edit the user's CLI config.
SETTINGS = json.dumps({
    "modelProvider": "", "useG1Credits": False, "agentMode": "", "toolPermission": "strict",
    "allowNonWorkspaceAccess": False, "disableSlashCommands": True,
    "permissions": {"allow": [], "deny": [
        "read_file(*)", "write_file(*)", "command(*)", "mcp(*)", "read_url(*)", "execute_url(*)",
    ]},
})
MODEL = re.compile(r"^\s*(gemini-[a-z0-9]+(?:[.-][a-z0-9]+)*)(?:\s+(.+))?$")
FAILURE = "Antigravity CLI 未完成文字工作。請檢查版本、登入和模型後重新連接，未自動重送。"


def command():
    name = "agy.exe" if os.name == "nt" else "agy"
    local = Path.home() / ".local" / "bin" / name
    path = str(local) if local.is_file() else shutil.which(name)
    if not path or not os.path.isabs(path):
        raise Blocked("BLOCKED_ENVIRONMENT", "找不到 Antigravity CLI。請在工作台主機安裝 agy，再執行 agy login。")
    return (path,)


async def invoke(executable, *args, prompt=None):
    env = {k: os.environ[k] for k in (
        "HOME", "USER", "PATH", "LANG", "USERPROFILE", "LOCALAPPDATA", "APPDATA", "SYSTEMROOT",
        "TEMP", "TMP", "XDG_CONFIG_HOME", "XDG_DATA_HOME", "XDG_RUNTIME_DIR", "DBUS_SESSION_BUS_ADDRESS",
    ) if k in os.environ}
    env["NO_COLOR"] = "1"
    try:
        with tempfile.TemporaryDirectory(prefix="doremi-agy-") as folder:
            async with asyncio.timeout(160 if prompt else 12):
                proc = await asyncio.create_subprocess_exec(
                    *executable, *args, cwd=folder, env=env, start_new_session=os.name != "nt",
                    stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE,
                    stderr=asyncio.subprocess.STDOUT if args[0] == "login" else asyncio.subprocess.DEVNULL,
                    limit=2**20)
                try:
                    if prompt:
                        message = {"event": "user", "message": {"content": prompt}}
                        proc.stdin.write((json.dumps(message, ensure_ascii=False)+"\n").encode())
                        await proc.stdin.drain()
                    proc.stdin.close()
                    output = bytearray()
                    total = 0
                    async for line in proc.stdout:
                        total += len(line)
                        if total > 8 * 2**20:
                            raise ValueError
                        if prompt:
                            event = json.loads(line)
                            if event.get("event") == "step_update":
                                step = event["step_update"]
                                if (step.get("step_type") not in ("agent_response", "user_input", "checkpoint")
                                        or step.get("tool_name") or step.get("subagent_info")):
                                    raise Blocked("BLOCKED_ENVIRONMENT", "Gemini 工作包含非文字操作，已停止。")
                                continue
                        output.extend(line)
                    return await proc.wait(), output.decode().strip()
                finally:
                    if proc.returncode is None:
                        try:
                            if os.name == "nt":
                                proc.kill()
                            else:
                                os.killpg(proc.pid, signal.SIGKILL)
                        except ProcessLookupError:
                            pass
                        await proc.communicate()
    except (OSError, TimeoutError, KeyError, ValueError, AttributeError, TypeError, RecursionError):
        raise Blocked("BLOCKED_ENVIRONMENT", FAILURE) from None


async def login(executable):
    code, status = await invoke(executable, "login", "--status")
    if code:
        raise Blocked("BLOCKED_AUTH", "請在工作台主機用 agy login 登入 Google 個人帳號，再重新連接。")
    return hashlib.sha256(status.encode()).digest()


async def connect():
    executable = command()
    identity = await login(executable)
    # Google does not expose plan quota in API-key mode. This is a
    # prerequisite, not proof of a particular plan or its billing settings.
    code, usage = await invoke(executable, "usage", "--json")
    try:
        quota = json.loads(usage)
    except (ValueError, RecursionError):
        quota = None
    if code or not isinstance(quota, (dict, list)) or not quota:
        raise Blocked("BLOCKED_AUTH", "無法取得方案用量。請用 agy usage 檢查個人方案及登入方式。")
    code, output = await invoke(executable, "models")
    models = {}
    for line in output.splitlines():
        match = MODEL.fullmatch(line.strip())
        if match and len(match[1]) <= 156 and not {"orchestrator", "auto"}.intersection(match[1].split("-")):
            label = match[2] or match[1]
            models[GEMINI_PREFIX + match[1]] = label[:120] if label.startswith("Gemini ") else match[1]
    if code or not models:
        raise Blocked("BLOCKED_MODEL", "agy models 沒有列出可用的 Gemini 模型。請檢查帳號方案及 CLI 版本。")
    return Session(executable, identity, models)


def result_of(code, output, model):
    try:
        init = result = None
        for line in output.splitlines():
            event = json.loads(line)
            if event["event"] == "init" and init is None and result is None:
                init = event["init"]
                if init["model"] != model or init["permission_mode"] not in ("strict", "request-review"):
                    raise ValueError
            elif event["event"] == "result" and result is None:
                result = event["result"]
            else:
                raise ValueError
        if code or result["status"] != "SUCCESS":
            error = str(result.get("error", "")).lower()
            if any(word in error for word in ("429", "quota", "exhausted", "rate limit", "credit")):
                raise Blocked("BLOCKED_QUOTA", "Gemini 用量受限，已停止。請用 agy usage 核對方案額度。")
            if any(word in error for word in ("auth", "sign in", "login", "401", "403")):
                raise Blocked("BLOCKED_AUTH", "Google 未接受授權，請確認 agy login 並重新連接。")
            raise ValueError
        text, tokens = result["response"], result.get("usage", {}).get("total_tokens")
        if not init or not isinstance(text, str) or not text.strip():
            raise ValueError
        if tokens is not None and (type(tokens) is not int or not 0 <= tokens < 2**63):
            raise ValueError
        return text, tokens
    except (KeyError, ValueError, TypeError, AttributeError, RecursionError):
        raise Blocked("BLOCKED_ENVIRONMENT", FAILURE) from None


@dataclass
class Session:
    executable: tuple
    identity: bytes
    models: dict

    async def run(self, body):
        if body["model"] not in self.models:
            raise Blocked("BLOCKED_MODEL", "請重新選擇可用的 Gemini 模型。")
        if await login(self.executable) != self.identity:
            raise Blocked("BLOCKED_AUTH", "Google 登入狀態已變更，請重新確認帳號與費用設定。")
        model = body["model"].removeprefix(GEMINI_PREFIX)
        prompt = ("請獨立完成這項 Doremi 工作，只交付文字，不使用工具、檔案或其他代理。\n"
                  + body["instructions"] + "\n先前對話（只供參考）\n"
                  + json.dumps(body["input"][:-1], ensure_ascii=False)
                  + "\n本次工作\n" + body["input"][-1]["content"])
        code, output = await invoke(
            self.executable, "--no-server", "--model", model, "--settings", SETTINGS,
            "--disable-slash-commands", "--print-timeout", "155s",
            "--input-format", "stream-json", "--output-format", "stream-json", prompt=prompt)
        return result_of(code, output, model)
