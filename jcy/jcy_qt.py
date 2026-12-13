"""PySide6 界面辅助。控制器和各个页面共用对话框、加载页和回到主线程的方法。"""

import sys
import threading

from PySide6.QtCore import QObject, QThread, Qt, Signal
from PySide6.QtGui import QColor, QFont, QIcon, QMovie, QPalette
from PySide6.QtWidgets import (
    QApplication,
    QDialog,
    QFileDialog,
    QHBoxLayout,
    QLabel,
    QMainWindow,
    QMessageBox,
    QStyleFactory,
    QVBoxLayout,
    QWidget,
)

from jcy_constants import APP_FULL_NAME, APP_SIZE


class MainWindow(QMainWindow):
    def __init__(self):
        super().__init__()
        self._on_close = None

    def closeEvent(self, event):
        # 对话框结束时 Qt 会再给主窗口一个非用户触发的关闭。那种情况不能退出。
        if not event.spontaneous():
            event.ignore()
            return
        if self._on_close is not None:
            self._on_close()
        event.accept()


class UiBridge(QObject):
    invoke = Signal(object)

    def __init__(self):
        super().__init__()
        self.invoke.connect(self._run, Qt.ConnectionType.QueuedConnection)

    def _run(self, fn):
        fn()


_bridge = None
_bridge_lock = threading.Lock()


def install_app():
    app = QApplication.instance()
    if app is None:
        app = QApplication(sys.argv)
    app.setFont(QFont("微软雅黑", 10))
    for name in QStyleFactory.keys():
        if name.lower() == "windows11":
            app.setStyle(name)
            break
    app.setQuitOnLastWindowClosed(False)
    _ensure_bridge(app)
    return app


def process_events():
    app = QApplication.instance()
    if app is not None:
        app.processEvents()


def _ensure_bridge(app):
    """回调对象必须在界面线程上。建在工作线程上时，排队的函数没有事件循环可跑。"""
    global _bridge
    with _bridge_lock:
        if _bridge is None:
            bridge = UiBridge()
            gui = app.thread()
            if QThread.currentThread() is not gui:
                bridge.moveToThread(gui)
            _bridge = bridge
        return _bridge


def post_to_ui(fn):
    """从工作线程把函数排回界面线程。"""
    _ensure_bridge(install_app()).invoke.emit(fn)


def hwnd_of(widget) -> int:
    if widget is None:
        return 0
    try:
        return int(widget.winId())
    except Exception:
        return 0


def _as_parent(parent):
    return parent if isinstance(parent, QWidget) else None


class _CenteredMessageBox(QMessageBox):
    def showEvent(self, event):
        super().showEvent(event)
        parent = self.parentWidget()
        if parent is None:
            return
        center = parent.frameGeometry().center()
        geo = self.frameGeometry()
        geo.moveCenter(center)
        self.move(geo.topLeft())


class _MessageBox:
    WARNING = "warning"

    def askyesno(self, title, message, parent=None, icon=None, **_kwargs) -> bool:
        icon = QMessageBox.Icon.Warning if icon == self.WARNING else QMessageBox.Icon.Question
        box = self._box(parent, title, message, icon)
        box.setStandardButtons(QMessageBox.StandardButton.Yes | QMessageBox.StandardButton.No)
        box.setDefaultButton(QMessageBox.StandardButton.No)
        return box.exec() == QMessageBox.StandardButton.Yes

    def showinfo(self, title, message, parent=None, **_kwargs):
        box = self._box(parent, title, message, QMessageBox.Icon.Information)
        box.setStandardButtons(QMessageBox.StandardButton.Ok)
        box.exec()

    def showerror(self, title, message, parent=None, **_kwargs):
        box = self._box(parent, title, message, QMessageBox.Icon.Critical)
        box.setStandardButtons(QMessageBox.StandardButton.Ok)
        box.exec()

    def showwarning(self, title, message, parent=None, **_kwargs):
        box = self._box(parent, title, message, QMessageBox.Icon.Warning)
        box.setStandardButtons(QMessageBox.StandardButton.Ok)
        box.exec()

    def _box(self, parent, title, message, icon):
        box = _CenteredMessageBox(_as_parent(parent))
        box.setWindowTitle(title)
        box.setText(str(message))
        box.setIcon(icon)
        box.setWindowModality(Qt.WindowModality.ApplicationModal)
        return box


class _FileDialog:
    def askopenfilename(self, parent=None, title="", filetypes=None, initialdir="", initialfile=""):
        filters = ";;".join(f"{name} ({pattern})" for name, pattern in (filetypes or []))
        start = initialdir or ""
        if initialfile and start:
            start = start.rstrip("\\/") + "\\" + initialfile
        path, _selected = QFileDialog.getOpenFileName(_as_parent(parent), title, start, filters or "所有文件 (*.*)")
        return path or ""

    def askdirectory(self, parent=None, title=""):
        path = QFileDialog.getExistingDirectory(_as_parent(parent), title)
        return path or ""


messagebox = _MessageBox()
filedialog = _FileDialog()


class StartupSplash(QDialog):
    """盖住主窗口的启动页。准备好之前不让用户对着空白窗口。"""

    def __init__(self, window, gif_path):
        super().__init__(window)
        self._running = True
        self.setWindowTitle(APP_FULL_NAME)
        self.setModal(False)
        self.setWindowFlags(Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        width, height = APP_SIZE["width"], APP_SIZE["height"]
        self.resize(width, height)
        # 样式表会装上 QStyleSheetStyle。它和 Windows 11 样式一起停动画时会堆损坏。
        self._fill(QColor("white"), QColor("#444444"))

        layout = QVBoxLayout(self)
        layout.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.image_label = QLabel()
        self.image_label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.movie = QMovie(str(gif_path))
        if self.movie.isValid():
            self.image_label.setMovie(self.movie)
            self.movie.start()
        layout.addWidget(self.image_label)
        self.status = QLabel("正在启动…")
        self.status.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.status.setFont(QFont("微软雅黑", 12))
        self._fill(QColor("white"), QColor("#444444"), self.status)
        layout.addWidget(self.status)

        window.setWindowTitle(APP_FULL_NAME)
        window.resize(width, height)
        screen = QApplication.primaryScreen()
        if screen is not None:
            area = screen.availableGeometry()
            window.move(max(0, area.x() + (area.width() - width) // 2), max(0, area.y() + (area.height() - height) // 2))
        self._follow(window)

    def _follow(self, window):
        frame = window.frameGeometry()
        self.move(frame.x(), frame.y())

    def set_status(self, text):
        if not self._running:
            return
        self.status.setText(text)
        process_events()

    def lift(self):
        if self._running:
            self.raise_()
            self.activateWindow()

    def _fill(self, background, text, widget=None):
        target = self if widget is None else widget
        palette = target.palette()
        palette.setColor(QPalette.ColorRole.Window, background)
        palette.setColor(QPalette.ColorRole.WindowText, text)
        target.setPalette(palette)
        target.setAutoFillBackground(True)

    def close(self):
        self._running = False
        self.movie.stop()
        self.image_label.setMovie(None)
        super().close()


class LoadingDialog(QWidget):
    """盖在主窗口上的加载提示。

    不用模态对话框，也不用样式表。Windows 11 样式会在主窗口被禁用时调用
    QAbstractAnimation.stop，动画对象已经释放，进程以堆损坏退出。
    """

    def __init__(self, parent, gif_path):
        host = parent.centralWidget() if parent is not None and parent.centralWidget() is not None else parent
        super().__init__(host)
        self.setFixedSize(120, 120)
        self.setAttribute(Qt.WidgetAttribute.WA_AlwaysStackOnTop, True)
        palette = self.palette()
        palette.setColor(QPalette.ColorRole.Window, QColor("black"))
        self.setPalette(palette)
        self.setAutoFillBackground(True)
        self.label = QLabel()
        self.label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.movie = QMovie(str(gif_path))
        if self.movie.isValid():
            self.label.setMovie(self.movie)
            self.movie.start()
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.label)
        self._center()
        self.show()
        self.raise_()
        process_events()

    def _center(self):
        host = self.parentWidget()
        if host is None:
            return
        self.move(max(0, (host.width() - self.width()) // 2), max(0, (host.height() - self.height()) // 2))

    def setModal(self, _modal):
        return

    def update_idletasks(self):
        process_events()

    def update(self):
        process_events()

    def hide(self):
        self._stop_movie()
        super().hide()

    def close(self):
        self._stop_movie()
        super().close()

    def _stop_movie(self):
        movie = self.movie
        if movie is None:
            return
        self.movie = None
        movie.stop()
        self.label.setMovie(None)
        movie.deleteLater()


def window_icon(path):
    return QIcon(str(path))
