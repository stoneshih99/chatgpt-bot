import io
import tarfile
from subprocess import CompletedProcess

import pytest

from tools import install


@pytest.mark.parametrize("host", ["-oProxyCommand=x", "user@host -p 22", "a@host;echo", "bad\nhost", "root@vm", "@vm", "", "a@-vm"])
def test_reject_invalid_ssh_target(host):
    assert not install.valid_target(host)


def test_vm_archive_excludes_local_state(tmp_path, monkeypatch):
    # Build from a used installation, even if the checkout is currently clean.
    for name in install.VM_FILES:
        file = tmp_path / name
        file.parent.mkdir(exist_ok=True, parents=True)
        file.write_bytes(b"public")
    for name in ("runtime/state.sqlite3", "runtime/registration.json", ".env", "app/extra.py"):
        file = tmp_path / name
        file.parent.mkdir(exist_ok=True, parents=True)
        file.write_bytes(b"private")
    monkeypatch.setattr(install, "ROOT", tmp_path)
    with tarfile.open(fileobj=io.BytesIO(install.vm_archive())) as files:
        assert set(files.getnames()) == set(install.VM_FILES)
        assert all(files.extractfile(name).read() == b"public" for name in files.getnames())


def test_vm_rejects_symlink(tmp_path, monkeypatch):
    (tmp_path / "real").write_text("private")
    try:
        (tmp_path / "linked").symlink_to(tmp_path / "real")
    except OSError as exc:
        pytest.skip(f"Symlinks unavailable: {exc}")
    monkeypatch.setattr(install, "ROOT", tmp_path)
    monkeypatch.setattr(install, "VM_FILES", ("linked",))
    with pytest.raises(ValueError):
        install.vm_archive()


def test_cancel_before_install(monkeypatch):
    monkeypatch.setattr("builtins.input", lambda _: "0")
    monkeypatch.setattr(install.subprocess, "run", lambda *_a, **_k: pytest.fail("launched"))
    install.main()


def test_no_upload_without_confirmation(monkeypatch):
    answers = iter(["2", "alice@my-vm", "n"])
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    monkeypatch.setattr(install, "check_port", lambda: None)
    monkeypatch.setattr(install.shutil, "which", lambda _: "/usr/bin/ssh")
    monkeypatch.setattr(install.subprocess, "run", lambda *_a, **_k: pytest.fail("connected"))
    install.main()


def test_linger_requires_separate_consent(monkeypatch):
    calls = []
    answers = iter(["2", "alice@my-vm", "y", "n"])
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    monkeypatch.setattr(install, "check_port", lambda: None)
    monkeypatch.setattr(install.shutil, "which", lambda _: "/usr/bin/ssh")
    def run(args, **kwargs):
        calls.append(args)
        return CompletedProcess(args, 42)
    monkeypatch.setattr(install.subprocess, "run", run)
    install.main()
    assert len(calls) == 1
    assert "sudo" not in calls[0][-1]


def test_occupied_port_prevents_install(monkeypatch):
    answers = iter(["1"])
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    def busy():
        raise RuntimeError("busy")
    monkeypatch.setattr(install, "check_port", busy)
    monkeypatch.setattr(install.subprocess, "run", lambda *_a, **_k: pytest.fail("changed install"))
    with pytest.raises(RuntimeError, match="busy"):
        install.main()


def test_failed_preflight_does_not_open_tunnel(monkeypatch):
    answers = iter(["alice@my-vm", "y"])
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    monkeypatch.setattr(install, "check_port", lambda: None)
    monkeypatch.setattr(install.shutil, "which", lambda _: "/usr/bin/ssh")
    monkeypatch.setattr(install.subprocess, "run", lambda args, **kw: CompletedProcess(args, 1))
    monkeypatch.setattr(install, "launch", lambda *_a, **_k: pytest.fail("opened tunnel"))
    with pytest.raises(RuntimeError, match="VM 部署未完成"):
        install.cloud()


def test_linger_consent_rechecks_setup_and_forwards_only_loopback(monkeypatch):
    results = iter([42, 0, 0])
    calls = []
    answers = iter(["alice@my-vm", "y", "y"])
    monkeypatch.setattr("builtins.input", lambda _: next(answers))
    monkeypatch.setattr(install, "check_port", lambda: None)
    monkeypatch.setattr(install.shutil, "which", lambda _: "/usr/bin/ssh")

    def run(args, **kwargs):
        calls.append(args)
        return CompletedProcess(args, next(results))

    monkeypatch.setattr(install.subprocess, "run", run)
    monkeypatch.setattr(install, "launch", lambda args, remote: calls.append(args) if remote else pytest.fail())
    install.cloud()
    assert calls[0] == calls[2]
    assert calls[1][-1] == 'sudo loginctl enable-linger "$(id -un)"'
    assert calls[3][-3:] == ["-L", "127.0.0.1:8751:127.0.0.1:8751", "alice@my-vm"]


def test_connect_existing_never_deploys(monkeypatch):
    monkeypatch.setattr(install,"check_port",lambda:None)
    monkeypatch.setattr(install.shutil,"which",lambda _:"ssh")
    monkeypatch.setattr(install,"vm_archive",lambda:pytest.fail("must not upload"))
    command=install.connect_existing("alice@central")
    assert command[:2]==["ssh","-NT"]
    assert command[-3:]==["-L","127.0.0.1:8751:127.0.0.1:8751","alice@central"]
    with pytest.raises(ValueError):
        install.connect_existing("alice@central -L other")
