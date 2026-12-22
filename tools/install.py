"""Interactive launcher shared by the Windows and POSIX entry points."""
import http.client
import io
import os
from pathlib import Path
import re
import shlex
import shutil
import socket
import subprocess
import sys
import tarfile
import time
import webbrowser

from .package import FILES

ROOT = Path(__file__).resolve().parents[1]
VM_FILES = tuple(name for name in FILES if name.startswith("app/")) + (
    "pyproject.toml", "uv.lock", "deploy/doremi.service", "deploy/uv.sh",
)
ADDRESS = ("127.0.0.1", 8751)
URL = "http://127.0.0.1:8751/"


def valid_target(value):
    return bool(re.fullmatch(r"(?:[a-zA-Z_][\w.-]*@)?[a-zA-Z0-9_][\w.-]*", value, re.ASCII)
                and not value.startswith("root@"))


def vm_archive():
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w:gz") as archive:
        for name in VM_FILES:
            path = ROOT / name
            if path.resolve(strict=True) != path or not path.is_file():
                raise ValueError(f"預期是一般檔案，請重新解壓安裝包。{name}")
            entry = tarfile.TarInfo(name)
            data = path.read_bytes()
            entry.size = len(data)
            entry.mode = 0o600
            archive.addfile(entry, io.BytesIO(data))
    return buf.getvalue()


def check_port():
    with socket.socket() as sock:
        if os.name != "nt":
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        try:
            sock.bind(ADDRESS)
        except OSError as exc:
            raise RuntimeError("本機 8751 已被占用。請先停止另一個工作台或 SSH 通道，再重新執行。") from exc


def ready():
    conn = http.client.HTTPConnection(*ADDRESS, timeout=2)
    try:
        conn.request("GET", "/")
        response = conn.getresponse()
        return response.status == 200 and "Doremi ｜ Bot 工作台".encode() in response.read(65536)
    except (OSError, http.client.HTTPException):
        return False
    finally:
        conn.close()


def launch(command, *, remote, on_ready=None, stop=None):
    process = subprocess.Popen(command, cwd=ROOT)
    try:
        deadline = time.monotonic() + (120 if remote else 40)
        while process.poll() is None:
            if stop is not None and stop.is_set():
                return
            if ready() and process.poll() is None:
                break
            if time.monotonic() >= deadline:
                raise RuntimeError("連線逾時。請查看上方訊息和安裝指南，再重新執行。")
            time.sleep(0.4)
        else:
            raise RuntimeError("SSH 通道建立失敗或已關閉。" if remote else "工作台未啟動，請查看上方訊息。")
        if on_ready is not None:
            on_ready()
            while process.poll() is None:
                if stop.wait(0.3):
                    return
            raise RuntimeError("SSH 通道已中斷，請重新連線。" if remote else "本機服務已結束，請重新啟動。")
        action = "關閉 SSH 通道，VM 服務會保留" if remote else "停止本機服務"
        print(f"\n工作台已就緒  {URL}\n請保留視窗。按 Ctrl+C 可{action}。", flush=True)
        try:
            webbrowser.open(URL)
        except (OSError, webbrowser.Error):
            print("請手動開啟上方網址。")
        if process.wait() != 0:
            raise RuntimeError("連線中斷，請重新開啟安裝程式。")
    finally:
        if process.poll() is None:
            process.terminate()
            try:
                process.wait(timeout=10)
            except subprocess.TimeoutExpired:
                process.kill()
                process.wait()


def prepare_local(*, run=None, status=print):
    check_port()
    status("正在準備本機環境與相依套件…")
    (run or subprocess.run)(["uv", "sync", "--quiet", "--locked", "--no-dev", "--inexact", "--python", "3.13"],
                            cwd=ROOT, check=True)
    python = ROOT / ".venv" / ("Scripts/python.exe" if os.name == "nt" else "bin/python")
    status("正在啟動工作台並檢查連線…")
    return [str(python), "-m", "app.main"]


def connect_existing(target):
    """Forward only the workbench port. Never run a command on the central host."""
    if not valid_target(target):
        raise ValueError("請使用一般帳號與主機名稱或 SSH 別名。")
    if not shutil.which("ssh"):
        raise RuntimeError("找不到 OpenSSH 用戶端。")
    check_port()
    return ["ssh","-NT","-o","ForwardAgent=no","-o","ServerAliveInterval=30",
            "-o","ExitOnForwardFailure=yes","-L","127.0.0.1:8751:127.0.0.1:8751",target]


def prepare_vm(target, ask, *, run=None, status=print):
    run = run or subprocess.run
    check_port()
    if not shutil.which("ssh"):
        raise RuntimeError("找不到 OpenSSH 用戶端，請先安裝系統的 OpenSSH。")
    if not valid_target(target):
        raise ValueError("請使用一般帳號與主機名稱，特殊連接埠或金鑰請用 SSH 設定檔的別名。")
    payload = vm_archive()
    script = (ROOT / "deploy/vm.sh").read_text(encoding="utf-8")
    setup = ["ssh", "-T", "-o", "ClearAllForwardings=yes", target, "sh -c " + shlex.quote(script)]
    status("正在連線並準備 VM 工作台…")
    result = run(setup, input=payload)
    if result.returncode == 42:
        if not ask("VM 尚未啟用 linger。這會讓該帳號的所有使用者服務在開機後及登出後繼續執行。"
                   f"\n\n允許在 {target} 透過 sudo 啟用這項設定嗎？"):
            return None
        status("正在啟用常駐設定，請留意系統驗證提示…")
        run(["ssh", "-t", target, 'sudo loginctl enable-linger "$(id -un)"'], check=True)
        status("正在設定 VM 服務並檢查工作台…")
        result = run(setup, input=payload)
    if result.returncode == 255:
        raise RuntimeError("無法登入 VM。請確認 SSH 目的地、網路及登入權限。")
    if result.returncode:
        raise RuntimeError("VM 部署未完成。請檢查啟動視窗的 SSH 或 systemd 訊息，再依 VM 指南排查。")
    check_port()
    status("正在建立私人 SSH 通道…")
    return ["ssh", "-NT", "-o", "ExitOnForwardFailure=yes", "-L",
            "127.0.0.1:8751:127.0.0.1:8751", target]


def local():
    launch(prepare_local(), remote=False)


def confirm(question):
    return input(f"{question} [y/N]  ").strip().lower() in ("y", "yes")


def cloud():
    target = input("請輸入 SSH 目的地，例如 alice@vm.example.com 或 SSH 別名  ").strip()
    print(f"目標  {target}  →  ~/chatgpt-bot。將傳送程式及鎖定檔並啟用個人 systemd 服務。")
    if confirm("確認部署或連線？"):
        command = prepare_vm(target, confirm)
        if command:
            launch(command, remote=True)


def main():
    print("\n  1   本機安裝或啟動    資料保存在這個資料夾"
          "\n  2   雲端 VM 部署或連線    使用你已有的 Linux VM"
          "\n  0   離開\n")
    while True:
        choice = input("選擇安裝位置 [1/2/0]  ").strip()
        if choice == "0":
            return
        if choice == "1":
            return local()
        if choice == "2":
            return cloud()
        print("請輸入 1、2 或 0。")


if __name__ == "__main__":
    try:
        main()
    except (KeyboardInterrupt, EOFError):
        print("\n已結束安裝程式。")
    except (OSError, ValueError, RuntimeError, subprocess.CalledProcessError) as exc:
        sys.exit(f"\n未完成。{exc}")
