"""Native installer. Credentials and host verification stay with OpenSSH."""
import subprocess
import sys
from pathlib import Path
from threading import Event

from PySide6.QtCore import QLibraryInfo, Qt, QThread, QTranslator, QUrl, Signal
from PySide6.QtGui import QDesktopServices, QIcon
from PySide6.QtSvgWidgets import QSvgWidget
from PySide6.QtWidgets import (
    QApplication, QFrame, QHBoxLayout, QLabel, QLineEdit, QMessageBox,
    QProgressBar, QPushButton, QStackedWidget, QVBoxLayout, QWidget,
)

from . import install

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

    def __init__(self, target):
        super().__init__()
        self.target = target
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
            if self.target:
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


class Installer(QWidget):
    def __init__(self):
        super().__init__()
        self.worker = None
        self.closing = False
        self.setWindowTitle("Doremi 安裝程式")
        self.setWindowIcon(QIcon(str(ART / "brand.svg")))
        self.setObjectName("installer")
        self.setStyleSheet((HERE / "gui.qss").read_text(encoding="utf-8"))
        self.setMinimumWidth(680)
        self.resize(736, 574)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(36, 26, 36, 25)
        layout.setSpacing(0)
        top = row()
        top.addWidget(art("brand", 32, 32))
        top.addWidget(label("Doremi", "brand"))
        top.addStretch()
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
        choices.addWidget(self.local, 1)
        choices.addWidget(self.vm, 1)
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
        vm = self.vm.isChecked()
        self.field.setText("SSH 目的地" if vm else "安裝資料夾")
        self.target.setVisible(vm)
        self.path.setVisible(not vm)
        self.error.hide()
        installed = (install.ROOT / "runtime/state.sqlite3").exists()
        self.action.setText("部署或連線" if vm else ("啟動工作台" if installed else "安裝並啟動"))
        if vm:
            self.target.setFocus()

    def help(self):
        QMessageBox.information(self, "安裝說明",
            "本機電腦\n程式和資料會保留在解壓縮的資料夾中。請勿刪除或與他人共用。\n\n"
            "雲端 VM\n請先準備支援 systemd 的個人 Linux VM，以及可登入的一般 SSH 帳號。"
            "主機費用由雲端供應商收取。登入、主機指紋與權限驗證由 OpenSSH 或系統處理。\n\n"
            "工作台啟動後，請保留安裝視窗。使用模型前需自行登入 ChatGPT。")

    def start(self):
        if self.worker:
            return
        self.error.hide()
        target = ""
        if self.vm.isChecked():
            target = self.target.text().strip()
            if not install.valid_target(target):
                self.fail("請填寫一般帳號與主機名稱或 SSH 別名，例如 alice@my-vm。")
                self.target.setFocus()
                return
            if QMessageBox.question(self, "確認雲端部署",
                    f"要連線至 {target} 嗎？\n\n將傳送程式檔，在 ~/chatgpt-bot 安裝並啟用個人服務。"
                    "既有安裝會沿用原版本。\n\n不會上傳本機對話或登入資料。VM 使用費由供應商收取。",
                    QMessageBox.Yes | QMessageBox.No, QMessageBox.No) != QMessageBox.Yes:
                return
        self.picture.load(str(ART / ("vm.svg" if target else "local.svg")))
        self.headline.setText("正在準備工作台…")
        self.bar.show()
        self.detail.setText("如需核對主機或輸入密碼，請依啟動視窗的 SSH 提示操作。" if target
                            else "首次安裝需要下載相依套件，請保持網路連線。")
        self.pages.setCurrentIndex(1)
        self.action.hide()
        self.cancel_button.hide()
        self.stop_button.setText("取消安裝")
        self.stop_button.setEnabled(True)
        self.stop_button.show()
        self.worker = Worker(target)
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
        self.detail.setText(("已連上雲端 VM。中斷連線後，雲端服務仍會執行。" if remote
                             else "請保留這個視窗。停止服務後，本機資料仍會保留。") + "\n" + install.URL)
        self.stop_button.setText("中斷連線" if remote else "停止服務")
        self.open_button.show()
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
    sys.exit(app.exec())
