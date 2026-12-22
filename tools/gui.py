"""Native installer. Credentials and host verification stay with OpenSSH."""
import subprocess
import sys
from datetime import datetime
from pathlib import Path
from threading import Event

from PySide6.QtCore import QLibraryInfo, Qt, QThread, QThreadPool, QTranslator, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QIcon
from PySide6.QtSvgWidgets import QSvgWidget
from PySide6.QtWidgets import (
    QApplication, QCheckBox, QDialog, QFileDialog, QFrame, QHBoxLayout, QInputDialog, QLabel, QLineEdit, QMessageBox,
    QProgressBar, QPushButton, QStackedWidget, QVBoxLayout, QWidget,
)

from . import install, maintenance

HERE = Path(__file__).resolve().parent
ART = HERE / "art"


def open_workbench():
    return QDesktopServices.openUrl(QUrl(install.URL))


class Cancelled(Exception):
    pass


class Worker(QThread):
    progress = Signal(str)
    approval = Signal(str)
    ready = Signal()

    def __init__(self, target, existing=False):
        super().__init__()
        self.target = target
        self.existing = existing
        self.stop = Event()
        self.answered = Event()
        self.approved = False
        self.process = None
        self.error = ""

    def cancel(self):
        self.stop.set()
        self.answered.set()
        process = self.process
        if process and process.poll() is None:
            try:
                process.terminate()
            except ProcessLookupError:
                pass

    def ask(self, text):
        if self.stop.is_set():
            return False
        self.approval.emit(text)
        self.answered.wait()
        return self.approved and not self.stop.is_set()

    def execute(self, command, *, input=None, check=False, **kwargs):
        if self.stop.is_set():
            raise Cancelled
        with subprocess.Popen(command, stdin=subprocess.PIPE if input is not None else None, **kwargs) as proc:
            self.process = proc
            try:
                if self.stop.is_set():
                    proc.terminate()
                proc.communicate(input)
            finally:
                self.process = None
        if self.stop.is_set():
            raise Cancelled
        result = subprocess.CompletedProcess(command, proc.returncode)
        if check:
            result.check_returncode()
        return result

    def run(self):
        try:
            options = dict(status=self.progress.emit, run=self.execute)
            if self.existing:
                self.progress.emit("正在連接既有工作台…")
                command = install.connect_existing(self.target)
            elif self.target:
                command = install.prepare_vm(self.target, self.ask, **options)
            else:
                command = install.prepare_local(**options)
            if command and not self.stop.is_set():
                install.launch(command, remote=bool(self.target), on_ready=self.ready.emit, stop=self.stop)
        except Cancelled:
            pass
        except subprocess.CalledProcessError:
            self.error = ("VM 常駐設定未完成。請核對帳號權限及啟動視窗的提示。" if self.target
                          else "相依套件安裝失敗。請檢查網路、磁碟空間與安裝資料夾的寫入權限。")
        except (OSError, ValueError, RuntimeError) as exc:
            self.error = str(exc)


def label(text, style, *, wrap=False):
    w = QLabel(text)
    w.setTextFormat(Qt.PlainText)
    w.setObjectName(style)
    w.setWordWrap(wrap)
    return w


def button(text, slot, style=""):
    w = QPushButton(text)
    w.setObjectName(style)
    w.setCursor(Qt.PointingHandCursor)
    w.clicked.connect(slot)
    return w


def row():
    layout = QHBoxLayout()
    layout.setSpacing(10)
    return layout


def art(name, width, height):
    svg = QSvgWidget(str(ART / (name + ".svg")))
    svg.setFixedSize(width, height)
    return svg


class Choice(QPushButton):
    def __init__(self, icon, title, desc):
        super().__init__()
        self.setObjectName("option")
        self.setAccessibleName(title)
        self.setAccessibleDescription(desc)
        self.setCheckable(True)
        self.setAutoExclusive(True)
        self.setCursor(Qt.PointingHandCursor)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(10, 12, 10, 18)
        layout.setSpacing(4)
        layout.addWidget(art(icon, 190, 105), 0, Qt.AlignCenter)
        layout.addWidget(label(title, "choiceTitle"), 0, Qt.AlignCenter)
        layout.addWidget(label(desc, "desc"), 0, Qt.AlignCenter)
        self.dot = label("✓", "radio")
        self.dot.setParent(self)
        self.dot.setAlignment(Qt.AlignCenter)
        self.dot.setFixedSize(20, 20)
        for child in self.findChildren(QWidget):
            child.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.toggled.connect(self.restyle)

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.dot.move(self.width()-36, 15)

    def restyle(self, checked):
        self.dot.setProperty("selected", checked)
        self.dot.style().unpolish(self.dot)
        self.dot.style().polish(self.dot)


class Maintenance(QDialog):
    completed = Signal(str, object, str)

    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle("Doremi 本機維護")
        self.setObjectName("maintenance")
        self.setMinimumWidth(560)
        self.release = None
        self.checking = False
        self.busy = False
        self.completed.connect(self.complete)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 24, 28, 24)
        layout.setSpacing(12)
        layout.addWidget(label("本機備份與還原", "choiceTitle"))
        layout.addWidget(label("只處理這個安裝資料夾的工作台資料，不含登入與裝置身分。"
                               "備份未加密，請妥善保管。", "sub", wrap=True))
        data = row()
        self.save = button("建立備份", self.backup)
        self.load = button("還原備份", self.restore)
        data.addWidget(self.save)
        data.addWidget(self.load)
        data.addStretch()
        layout.addLayout(data)
        layout.addSpacing(12)
        layout.addWidget(label("本機程式更新", "choiceTitle"))
        self.current = label("", "field")
        layout.addWidget(self.current)
        self.notice = label("可從 GitHub 檢查最新正式版本，或選擇本機安裝包。", "sub", wrap=True)
        self.notice.setMinimumHeight(42)
        layout.addWidget(self.notice)
        actions = row()
        self.retry = button("檢查版本", self.check)
        self.choose = button("選擇本機安裝包", self.from_file)
        self.apply = button("一鍵更新", self.from_github, "primary")
        for b in (self.retry, self.choose, self.apply):
            actions.addWidget(b)
        layout.addLayout(actions)
        self.auto = QCheckBox("下次開啟安裝程式時，自動安裝較新的 GitHub 正式版")
        self.auto_file = install.ROOT / "runtime/auto-update"
        self.auto_check = False
        try:
            self.auto.setChecked(self.auto_file.resolve() == self.auto_file and
                                 self.auto_file.read_bytes() == b"enabled")
        except OSError:
            self.auto.setChecked(False)
        self.auto.clicked.connect(self.set_auto_update)
        layout.addWidget(self.auto)
        self.message = label("", "field", wrap=True)
        self.message.setTextInteractionFlags(Qt.TextSelectableByMouse)
        layout.addWidget(self.message)
        footer = row()
        footer.addStretch()
        self.back = button("返回安裝程式", self.reject)
        footer.addWidget(self.back)
        layout.addLayout(footer)
        self.refresh()

    def set_auto_update(self, enabled):
        if enabled and QMessageBox.question(self, "啟用自動更新",
                "之後開啟此安裝程式時，將自動下載並安裝 GitHub 正式版，"
                "不再逐次詢問。更新會驗證 SHA-256 並保留原程式及資料。要繼續嗎？",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
            self.auto.setChecked(False)
            return
        try:
            if self.auto_file.resolve() != self.auto_file:
                raise ValueError("更新設定不可使用連結。")
            if enabled:
                self.auto_file.parent.mkdir(mode=0o700, exist_ok=True)
                with self.auto_file.open("xb") as f:
                    f.write(b"enabled")
            else:
                self.auto_file.unlink(missing_ok=True)
        except (ValueError, OSError) as exc:
            self.auto.setChecked(not enabled)
            self.message.setText(f"無法儲存更新設定。{exc}")

    def check_on_launch(self):
        self.auto_check = self.auto.isChecked() and self.auto.isEnabled()
        self.check()

    def refresh(self):
        self.auto.setEnabled(not self.busy and not (install.ROOT / ".git").exists())
        self.retry.setEnabled(not self.busy and not self.checking)
        self.apply.setEnabled(not self.busy and not self.checking and self.release is not None)
        for item in (self.save, self.load, self.choose, self.back):
            item.setEnabled(not self.busy)
        self.save.setEnabled(not self.busy and (install.ROOT / "runtime/state.sqlite3").is_file())
        try:
            self.current.setText("目前版本  " + maintenance.current_version())
        except (OSError, ValueError):
            self.current.setText("無法讀取本機版本，請確認安裝包是否完整。")

    def reject(self):
        if not self.busy:
            super().reject()

    def check(self):
        if not self.checking:
            self.checking = True
            self.notice.setText("正在向 GitHub 查詢公開版本…")
            self.run_job("check", maintenance.check_release)

    def run_job(self, kind, action):
        if kind != "check":
            self.busy = True
            self.message.setText("正在處理，請保留這個視窗…")
        self.refresh()

        def run():
            try:
                result = action()
            except Exception as exc:
                self.completed.emit(kind, None, str(exc) if isinstance(exc, (OSError, ValueError, RuntimeError))
                                    else "無法完成操作，請確認選擇的是完整檔案。")
            else:
                self.completed.emit(kind, result, "")

        QThreadPool.globalInstance().start(run)

    def complete(self, kind, result, error):
        if kind == "check":
            auto, self.auto_check = self.auto_check, False
            self.checking = False
            self.release = result
            self.notice.setText(error or (f"可更新至 {result.version}。更新前會先保留舊程式和資料。"
                                        if result else "目前沒有較新的正式版本。"))
            self.parent().maintenance_button.setText("本機維護 · 有更新" if result else "本機維護")
            if (auto and result and self.auto.isChecked() and not self.busy and not self.parent().worker
                    and self.parent().isVisible() and not QApplication.activeModalWidget()):
                self.open()
                self.run_job("update", lambda: maintenance.install_release(result))
                return
        else:
            self.busy = False
            if error:
                self.message.setText("未完成。" + error)
            elif kind == "backup":
                self.message.setText(f"已建立備份，請妥善保管。\n{result}")
            elif kind == "restore":
                self.message.setText("已還原本機資料。排程已停用，原有核准不會沿用。"
                                     + (f"\n還原前的資料保留於 {result}" if result else ""))
                self.parent().select()
            else:
                QMessageBox.information(self, "已更新本機程式",
                    f"舊版已保留於 {result}\n\n請重新開啟安裝程式，再啟動工作台。")
                self.accept()
                self.parent().close()
                return
        self.refresh()

    def backup(self):
        name = datetime.now().strftime("Doremi-%Y%m%d-%H%M%S.sqlite3")
        path, _ = QFileDialog.getSaveFileName(self, "將未加密備份存至私人位置", str(Path.home() / name),
                                               "SQLite (*.sqlite3)")
        if path:
            output = Path(path)
            if output.suffix.lower() != ".sqlite3":
                output = Path(path + ".sqlite3")
            self.run_job("backup", lambda: maintenance.backup(output))

    def confirm(self, title, detail):
        return QMessageBox.question(self, title, detail, QMessageBox.Yes | QMessageBox.No,
                                    QMessageBox.No) == QMessageBox.Yes

    def restore(self):
        path, _ = QFileDialog.getOpenFileName(self, "選擇自己的備份", "", "SQLite (*.sqlite3)")
        if path and self.confirm("確認還原本機資料",
                "將以所選備份取代目前的 Bot、記憶、對話與任務等資料，並停用排程及作廢舊核准。"
                "本機與備份的請求紀錄會合併計算，上限採用較嚴格的設定。"
                "現有資料會先另存於 runtime/backups。\n\n只還原自己信任的備份。確定繼續嗎？"):
            self.run_job("restore", lambda: maintenance.restore(Path(path)))

    def from_file(self):
        path, _ = QFileDialog.getOpenFileName(self, "選擇 Doremi 安裝包", "", "ZIP (*.zip)")
        if not path:
            return
        sha, accepted = QInputDialog.getText(self, "確認本機更新",
            "請貼上從可信發布者另行取得的 SHA-256。按下確定後將驗證並安裝新版。")
        if accepted:
            self.run_job("update", lambda: maintenance.install_zip(Path(path), sha))

    def from_github(self):
        release = self.release
        if release and self.confirm("確認更新本機程式",
                f"下載並驗證 GitHub 正式版 {release.version}，再更新這個安裝資料夾？\n"
                "舊程式與資料會保留於 runtime/backups，請勿同時啟動其他安裝視窗。"):
            self.run_job("update", lambda: maintenance.install_release(release))


class Installer(QWidget):
    def __init__(self):
        super().__init__()
        self.worker = None
        self.closing = False
        self.setWindowTitle("Doremi 安裝程式")
        self.setWindowIcon(QIcon(str(ART / "brand.svg")))
        self.setObjectName("installer")
        self.setStyleSheet((HERE / "gui.qss").read_text(encoding="utf-8"))
        self.setMinimumWidth(740)
        self.resize(794, 574)
        self.recovering = False
        layout = QVBoxLayout(self)
        layout.setContentsMargins(36, 26, 36, 25)
        layout.setSpacing(0)
        top = row()
        top.addWidget(art("brand", 32, 32))
        top.addWidget(label("Doremi", "brand"))
        top.addStretch()
        self.maintenance = Maintenance(self)
        self.maintenance_button = button("本機維護", self.maintenance.open, "help")
        self.restore_cloud = button("從雲端還原", self.cloud_recovery, "help")
        top.addWidget(self.restore_cloud)
        top.addWidget(self.maintenance_button)
        top.addWidget(button("安裝說明", self.help, "help"))
        layout.addLayout(top)
        layout.addSpacing(24)
        self.pages = QStackedWidget()
        self.pages.addWidget(self.form())
        self.pages.addWidget(self.status_page())
        layout.addWidget(self.pages, 1)
        divider = QFrame()
        divider.setObjectName("divider")
        divider.setFixedHeight(1)
        layout.addWidget(divider)
        layout.addSpacing(18)
        actions = row()
        self.cancel_button = button("取消", self.close)
        self.action = button("", self.start, "primary")
        self.open_button = button("開啟工作台", open_workbench, "primary")
        self.stop_button = button("取消安裝", self.stop)
        actions.addStretch()
        for b in (self.cancel_button, self.stop_button, self.action, self.open_button):
            actions.addWidget(b)
        layout.addLayout(actions)
        self.local.setChecked(True)
        self.action.setFocus()
        self.vm.toggled.connect(self.select)
        self.existing.toggled.connect(self.select)
        self.select()
        self.show_form()

    def form(self):
        page = QWidget()
        layout = QVBoxLayout(page)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.setSpacing(0)
        layout.addWidget(label("選擇安裝位置", "title"))
        layout.addSpacing(6)
        layout.addWidget(label("Bot、對話和記憶會儲存在你選擇的主機上。", "sub"))
        layout.addSpacing(20)
        choices = row()
        choices.setSpacing(16)
        self.local = Choice("local", "本機電腦", "在這台電腦上安裝與使用")
        self.vm = Choice("vm", "雲端 VM", "部署到自己的 Linux 虛擬機")
        self.existing = Choice("connect", "連接既有工作台", "只連線，不安裝或上傳")
        choices.addWidget(self.local, 1)
        choices.addWidget(self.vm, 1)
        choices.addWidget(self.existing, 1)
        layout.addLayout(choices)
        layout.addSpacing(18)
        self.field = label("", "field")
        layout.addWidget(self.field)
        layout.addSpacing(7)
        self.path = label("", "path")
        self.path.setFixedHeight(40)
        self.path.setToolTip(str(install.ROOT))
        self.path.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.target = QLineEdit()
        self.target.setFixedHeight(40)
        self.target.setAccessibleName("SSH 目的地")
        self.target.setPlaceholderText("例如 alice@vm.example.com 或 SSH 主機別名")
        self.target.setMaxLength(255)
        self.target.returnPressed.connect(self.start)
        self.target.textEdited.connect(lambda: self.error.hide())
        layout.addWidget(self.path)
        layout.addWidget(self.target)
        layout.addSpacing(6)
        self.error = label("", "error", wrap=True)
        layout.addWidget(self.error)
        layout.addStretch()
        return page

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.path.setText(self.path.fontMetrics().elidedText(str(install.ROOT), Qt.ElideMiddle, self.width()-112))

    def status_page(self):
        page = QWidget()
        box = QVBoxLayout(page)
        box.setSpacing(14)
        box.addStretch()
        self.picture = art("local", 240, 132)
        self.headline = label("", "title")
        self.detail = label("", "sub", wrap=True)
        self.detail.setAlignment(Qt.AlignCenter)
        self.detail.setFixedWidth(520)
        self.detail.setMinimumHeight(54)
        self.bar = QProgressBar()
        self.bar.setFixedSize(360, 7)
        self.bar.setRange(0, 0)
        self.bar.setTextVisible(False)
        for item in (self.picture, self.headline, self.bar, self.detail):
            box.addWidget(item, 0, Qt.AlignCenter)
        box.addStretch()
        return page

    def select(self):
        vm = self.vm.isChecked() or self.existing.isChecked()
        self.field.setText("SSH 目的地" if vm else "安裝資料夾")
        self.target.setVisible(vm)
        self.path.setVisible(not vm)
        self.error.hide()
        installed = (install.ROOT / "runtime/state.sqlite3").exists()
        self.action.setText("部署或連線" if vm else ("啟動工作台" if installed else "安裝並啟動"))
        if self.existing.isChecked():
            self.action.setText("連接工作台")
        if vm:
            self.target.setFocus()

    def cloud_recovery(self):
        if self.worker or QMessageBox.question(self,"從雲端還原",
                "將啟動這個資料夾的本機工作台並開啟同步中心。請在同步中心登入 Google Drive、解鎖並選擇備份。"
                "此步驟不會取代現有資料。若要還原到 VM，請先連接該 VM。是否繼續？",
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No)!=QMessageBox.Yes:
            return
        self.local.setChecked(True)
        self.recovering = True
        self.start()

    def help(self):
        QMessageBox.information(self, "安裝說明",
            "本機電腦\n程式和資料會保留在解壓縮的資料夾中。請勿刪除或與他人共用。\n\n"
            "雲端 VM\n請先準備支援 systemd 的個人 Linux VM，以及可登入的一般 SSH 帳號。"
            "主機費用由雲端供應商收取。登入、主機指紋與權限驗證由 OpenSSH 或系統處理。\n\n"
            "連接既有工作台\n用 SSH 連到已啟動工作台的個人電腦或 VM。換機復原請先連到目標主機，再開啟同步中心。\n\n"
            "工作台啟動後，請保留安裝視窗。使用模型前需自行登入 ChatGPT。")

    def start(self):
        if self.worker:
            return
        self.error.hide()
        target = ""
        if self.vm.isChecked() or self.existing.isChecked():
            target = self.target.text().strip()
            if not install.valid_target(target):
                self.fail("請填寫一般帳號與主機名稱或 SSH 別名，例如 alice@my-vm。")
                self.target.setFocus()
                return
            if self.vm.isChecked() and QMessageBox.question(self, "確認雲端部署",
                    f"要連線至 {target} 嗎？\n\n將傳送程式檔，在 ~/chatgpt-bot 安裝並啟用個人服務。"
                    "既有安裝會沿用原版本。\n\n不會上傳本機對話或登入資料。VM 使用費由供應商收取。",
                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
                return
        self.picture.load(str(ART / ("connect.svg" if self.existing.isChecked() else "vm.svg" if target else "local.svg")))
        self.headline.setText("正在準備工作台…")
        self.bar.show()
        self.detail.setText("如需核對主機或輸入密碼，請依啟動視窗的 SSH 提示操作。" if target
                            else "首次安裝需要下載相依套件，請保持網路連線。")
        self.restore_cloud.setEnabled(False)
        self.maintenance_button.setEnabled(False)
        self.pages.setCurrentIndex(1)
        self.action.hide()
        self.cancel_button.hide()
        self.stop_button.setText("取消安裝")
        self.stop_button.setEnabled(True)
        self.stop_button.show()
        self.worker = Worker(target,self.existing.isChecked())
        self.worker.progress.connect(self.headline.setText)
        self.worker.approval.connect(self.ask)
        self.worker.ready.connect(self.ready)
        self.worker.finished.connect(self.finished)
        self.worker.start()

    def ask(self, text):
        worker = self.worker
        if not worker or worker.stop.is_set():
            return
        worker.approved = QMessageBox.question(self, "允許登出後繼續執行", text,
                QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes
        worker.answered.set()

    def ready(self):
        if not self.worker or self.worker.stop.is_set():
            return
        remote = bool(self.worker.target)
        self.headline.setText("工作台已就緒")
        self.bar.hide()
        self.detail.setText(("已連上遠端工作台。中斷連線不會停止遠端服務。" if remote
                             else "請保留這個視窗。停止服務後，本機資料仍會保留。") + "\n" + install.URL)
        self.stop_button.setText("中斷連線" if remote else "停止服務")
        self.open_button.show()
        if self.recovering:
            QDesktopServices.openUrl(QUrl(install.URL+"#sync"))
        else:
            open_workbench()

    def stop(self):
        if self.worker:
            self.worker.cancel()
            self.stop_button.setEnabled(False)
            self.open_button.hide()
            self.headline.setText("正在結束…")

    def finished(self):
        worker = self.worker
        self.worker = None
        worker.deleteLater()
        if self.closing:
            self.close()
            return
        self.show_form()
        if worker.error and not worker.stop.is_set():
            self.fail(worker.error)

    def show_form(self):
        self.maintenance.refresh()
        self.restore_cloud.setEnabled(True)
        self.recovering = False
        self.maintenance_button.setEnabled(True)
        self.pages.setCurrentIndex(0)
        self.stop_button.hide()
        self.open_button.hide()
        self.cancel_button.show()
        self.action.show()
        self.select()

    def fail(self, message):
        self.error.setText(message)
        self.error.show()

    def closeEvent(self, event):
        if self.maintenance.busy:
            event.ignore()
            return
        if self.worker:
            event.ignore()
            text = "關閉視窗將中斷 SSH 通道，已啟用的 VM 服務會保留。" if self.worker.target else "關閉視窗將結束本機安裝或服務，已儲存的資料會保留。"
            if QMessageBox.question(self, "關閉 Doremi", text + "\n確定要關閉嗎？",
                                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No) == QMessageBox.Yes:
                self.closing = True
                self.stop()
        else:
            event.accept()


if __name__ == "__main__":
    app = QApplication(sys.argv)
    app.setApplicationName("Doremi")
    translator = QTranslator(app)
    if translator.load("qtbase_zh_TW", QLibraryInfo.path(QLibraryInfo.TranslationsPath)):
        app.installTranslator(translator)
    window = Installer()
    window.show()
    window.maintenance.check_on_launch()
    sys.exit(app.exec())
