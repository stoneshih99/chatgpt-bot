"""Run with PySide6-Essentials available. No display, VM or real login needed."""
import os
import time
from unittest.mock import Mock

import pytest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
pytest.importorskip("PySide6")
from PySide6.QtCore import Qt
from PySide6.QtTest import QTest
from PySide6.QtWidgets import QApplication, QMessageBox

from tools import gui, install


@pytest.fixture
def window(monkeypatch):
    app = QApplication.instance() or QApplication([])
    monkeypatch.setattr(gui, "open_workbench", Mock())
    w = gui.Installer()
    w.show()
    app.processEvents()
    yield w
    if w.worker:
        w.worker.cancel()
        w.worker.wait(3000)
    app.processEvents()
    w.close()


def click(button):
    QTest.mouseClick(button, Qt.LeftButton)
    QApplication.processEvents()


def wait_for(condition):
    limit = time.monotonic() + 4
    while not condition() and time.monotonic() < limit:
        QApplication.processEvents()
        time.sleep(0.01)
    assert condition()


def test_choose_locations_and_invalid_target(window, monkeypatch):
    monkeypatch.setattr(install, "prepare_vm", Mock(side_effect=AssertionError("connected")))
    for option in (window.local, window.vm):
        assert option.height() >= 198
        for child in option.findChildren(gui.QLabel):
            assert option.rect().contains(child.geometry())
    assert not window.target.isVisible()
    click(window.vm)
    assert window.target.isVisible()
    window.target.setText("-o invalid")
    click(window.action)
    assert window.error.isVisible()
    assert not install.prepare_vm.called
    click(window.local)
    assert not window.target.isVisible() and not window.error.isVisible()


def test_decline_upload_and_linger(window, monkeypatch):
    monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.No)
    click(window.vm)
    window.target.setText("alice@my-vm")
    prepare = Mock()
    monkeypatch.setattr(install, "prepare_vm", prepare)
    click(window.action)
    assert not prepare.called
    choices = iter([QMessageBox.Yes, QMessageBox.No])
    monkeypatch.setattr(QMessageBox, "question", lambda *_: next(choices))

    def remote(target, ask, **kwargs):
        assert target == "alice@my-vm"
        assert not ask("啟用 linger？")
        return None

    prepare.side_effect = remote
    click(window.action)
    wait_for(lambda: window.worker is None)
    assert prepare.call_count == 1 and window.target.isVisible()


@pytest.mark.parametrize("vm", [False, True])
def test_launch_open_and_stop(window, monkeypatch, vm):
    def launch(cmd, *, remote, on_ready, stop):
        assert remote == vm
        on_ready()
        stop.wait(3)

    monkeypatch.setattr(install, "prepare_local", lambda **kw: ["local"])
    monkeypatch.setattr(install, "prepare_vm", lambda *args, **kw: ["vm"])
    monkeypatch.setattr(install, "launch", launch)
    monkeypatch.setattr(QMessageBox, "question", lambda *_: QMessageBox.Yes)
    if vm:
        click(window.vm)
        window.target.setText("alice@vm")
    click(window.action)
    wait_for(lambda: window.open_button.isVisible())
    assert window.detail.height() >= window.detail.heightForWidth(window.detail.width())
    gui.open_workbench.assert_called_once()
    click(window.open_button)
    assert gui.open_workbench.call_count == 2
    click(window.stop_button)
    wait_for(lambda: window.worker is None)
    assert window.action.isVisible()


def test_failure_returns_to_form(window, monkeypatch):
    monkeypatch.setattr(install, "check_port", Mock(side_effect=RuntimeError("8751 已被占用")))
    click(window.action)
    wait_for(lambda: window.worker is None)
    assert window.action.isEnabled() and "8751" in window.error.text()
    gui.open_workbench.assert_not_called()


def test_existing_workbench_only_opens_tunnel(window,monkeypatch):
    monkeypatch.setattr(install,"prepare_vm",Mock(side_effect=AssertionError("deployed")))
    monkeypatch.setattr(install,"connect_existing",Mock(return_value=["ssh"]))
    def launch(cmd,*,remote,on_ready,stop):
        assert remote and cmd==["ssh"]
        on_ready()
        stop.wait(3)
    monkeypatch.setattr(install,"launch",launch)
    click(window.existing)
    assert window.target.isVisible() and window.action.text()=="連接工作台"
    window.target.setText("alice@central")
    click(window.action)
    wait_for(lambda:window.open_button.isVisible())
    install.connect_existing.assert_called_once_with("alice@central")
    assert not install.prepare_vm.called
    click(window.stop_button)
    wait_for(lambda:window.worker is None)


def test_recover_shortcut_opens_local_sync_center(window,monkeypatch):
    def launch(cmd,*,remote,on_ready,stop):
        assert not remote
        on_ready()
        stop.wait(3)
    opener=Mock()
    monkeypatch.setattr(gui,"QDesktopServices",opener)
    monkeypatch.setattr(QMessageBox,"question",lambda *_:QMessageBox.Yes)
    monkeypatch.setattr(install,"prepare_local",lambda **kw:["local"])
    monkeypatch.setattr(install,"launch",launch)
    click(window.vm)
    click(window.restore_cloud)
    wait_for(lambda:window.open_button.isVisible())
    assert opener.openUrl.call_args.args[0].toString()==install.URL+"#sync"
    click(window.stop_button)
    wait_for(lambda:window.worker is None)
    assert not window.recovering
