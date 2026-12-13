import base64
import hashlib
import json
import os
import subprocess
import sys
import threading
import time
import uuid
import webbrowser

import pystray
import requests
import win32gui
import win32process
from cryptography.fernet import Fernet, InvalidToken
from PIL import Image
from PySide6.QtCore import Qt, Signal, QObject
from PySide6.QtGui import QColor, QFont, QPalette, QPixmap
from PySide6.QtWidgets import (
    QButtonGroup,
    QCheckBox,
    QComboBox,
    QDialog,
    QFrame,
    QGridLayout,
    QGroupBox,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QProgressBar,
    QPushButton,
    QRadioButton,
    QScrollArea,
    QSpinBox,
    QTabWidget,
    QTableWidget,
    QTableWidgetItem,
    QTextEdit,
    QVBoxLayout,
    QWidget,
    QHeaderView,
    QSizePolicy,
    QApplication,
)

import jcy_config
from jcy_assets import *
from jcy_constants import *
from jcy_paths import *
from jcy_qt import filedialog, messagebox, post_to_ui
from jcy_utils import *


def play_flac(path):
    if os.path.exists(path):
        subprocess.Popen(["start", "", path], shell=True)
    else:
        print("文件不存在:", path)


def translate(text: str) -> str:
    """如果首位是 @ 则按字典翻译，否则原样返回。"""
    if isinstance(text, str) and text.startswith("@"):
        key = text[1:]
        _dict = jcy_config.LOCAL_ORIGINAL_DICT.get(key, {})
        return _dict.get(Language.ZHTW.value, f"未知翻译({key})")
    return text


def open_browser(url):
    webbrowser.open(url)


def readme(notebook):
    default = "https://bbs.d.163.com/forum.php?mod=viewthread&tid=175119207&fromuid=994977"
    read_map = {
        0: "https://bbs.d.163.com/forum.php?mod=viewthread&tid=175119207&page=1#pid218020821",
        1: "https://bbs.d.163.com/forum.php?mod=viewthread&tid=175119207&page=2#pid218048713",
        2: "https://bbs.d.163.com/forum.php?mod=viewthread&tid=175119207&page=2#pid218048938",
        3: "https://bbs.d.163.com/forum.php?mod=viewthread&tid=175119207&page=2#pid218052645",
        4: "https://bbs.d.163.com/forum.php?mod=viewthread&tid=175119207&page=2#pid218058724",
        5: "https://bbs.d.163.com/forum.php?mod=viewthread&tid=175119207&page=3#pid218078002",
        6: "https://bbs.d.163.com/forum.php?mod=viewthread&tid=175119207&page=2#pid218060554",
        7: "https://bbs.d.163.com/forum.php?mod=viewthread&tid=175119207&page=2#pid218062137",
        8: "https://bbs.d.163.com/forum.php?mod=viewthread&tid=175119207&page=5#pid218155737",
    }
    url = read_map.get(notebook.currentIndex(), default)
    open_browser(url)


def as_bool(value) -> bool:
    if isinstance(value, str):
        return value.strip().lower() not in ("", "0", "false", "no")
    return bool(value)


def clear_layout(layout):
    while layout.count():
        item = layout.takeAt(0)
        widget = item.widget()
        if widget is not None:
            widget.setParent(None)
            widget.deleteLater()


def scroll_of(inner: QWidget) -> QScrollArea:
    area = QScrollArea()
    area.setWidgetResizable(True)
    area.setFrameShape(QFrame.Shape.NoFrame)
    area.setWidget(inner)
    return area


class ClickLabel(QLabel):
    def __init__(self, url, parent=None):
        super().__init__(parent)
        self._url = url
        self.setCursor(Qt.CursorShape.PointingHandCursor)

    def mousePressEvent(self, event):
        open_browser(self._url)


class FeatureView:
    """UI 控制。"""

    def __init__(self, master, all_features_config, controller):
        self.master = master
        self.all_features_config = all_features_config
        self.controller = controller
        self.tab_map = {}
        self.is_quitting = False
        self.tray_icon_running = threading.Event()
        self.feature_vars = {}
        self.notebook = None
        self.tray_icon = None
        self._tray_cleanup_lock = threading.Lock()
        self._tray_cleanup_done = False
        self._apply_ready = False

        master.setWindowTitle(APP_FULL_NAME)
        self._create_ui()
        self._create_tray_icon()
        master._on_close = self._quit_app

    def _create_ui(self):
        central = QWidget()
        self.master.setCentralWidget(central)
        root = QVBoxLayout(central)

        self.notebook = QTabWidget()
        root.addWidget(self.notebook, 1)

        button_row = QHBoxLayout()
        root.addLayout(button_row)
        specs = [
            ("配置路径", self.controller.open_appdata),
            ("创建MOD链接", self.controller.run_mklink_process),
            ("游戏路径", self.controller.choose_game_path),
            ("全局重置", lambda: self.controller.upgrade_setting(manual=True)),
            ("说明文档", lambda: readme(self.notebook)),
        ]
        for text, command in specs:
            button = QPushButton(text)
            button.clicked.connect(command)
            button_row.addWidget(button)
        self.apply_button = QPushButton("应用设置")
        self.apply_button.setEnabled(False)
        self.apply_button.clicked.connect(self.controller.apply_settings_with_loading)
        button_row.addWidget(self.apply_button)

        for config in self.controller.feature_config.all_features_config.get("tabs"):
            self._create_tab(config)

        rune_tab = ItemNotificationTable(config_dict=jcy_config.SETTINGS, config_key=Function.ITEM_NOTIFICATION.value)
        self.add_tab(rune_tab, "道具提醒")
        self.feature_vars[Function.ITEM_NOTIFICATION.value] = rune_tab
        self._watch(rune_tab)

        asset_tab = AssetManagerUI(self.controller)
        self.add_tab(asset_tab, "素材管理")

        launcher_tab = D2RLauncherApp()
        self.add_tab(launcher_tab, "D2R多开器")

        donate_tab = QWidget()
        donate_layout = QVBoxLayout(donate_tab)
        try:
            pixmap = QPixmap(str(DONATE_WECHAT_PATH))
            if pixmap.isNull():
                raise OSError(DONATE_WECHAT_PATH)
            pixmap = pixmap.scaled(330, 440, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation)
            label_img = QLabel()
            label_img.setPixmap(pixmap)
            label_img.setAlignment(Qt.AlignmentFlag.AlignCenter)
            donate_layout.addWidget(label_img)
        except Exception:
            donate_layout.addWidget(QLabel("无法加载二维码图片"))

        disclaimer_text = """
            本Mod为Diablo爱好者制作，请您酌情考虑使用。如果您使用后导致账号被Ban，本人概不负责！

本Mod完全免费使用。添加收款码仅为接受用户自愿打赏，所有功能对所有用户公开且无条件。

如果您是相关权利方并认为本项目中的内容侵犯了您的权益，请联系我们，我们将在第一时间内进行删除或调整。

感谢支持!

QQ群: 808507013
凯恩之角: https://bbs.d.163.com/forum.php?mod=viewthread&tid=175119207
巴哈姆特: https://forum.gamer.com.tw/C.php?bsn=742&snA=510120
Github: https://github.com/jcymeow/jcy
Email: CMCC_1020@163.com
""".strip()
        text_box = QTextEdit()
        text_box.setPlainText(disclaimer_text)
        text_box.setReadOnly(True)
        donate_layout.addWidget(text_box, 1)
        self.add_tab(donate_tab, "免责声明")
        self.notebook.currentChanged.connect(self.on_tab_changed)

    def _create_tab(self, config):
        page = QWidget()
        if config.get("text") == "开关设置":
            content = QWidget()
            layout = QVBoxLayout(content)
            for child in config.get("children", []):
                fid = child.get("fid")
                feature = FlatSwitchRow(fid, child)
                layout.addWidget(feature)
                self.feature_vars[fid] = feature
                self._watch(feature)
            layout.addStretch(1)
            self.add_tab(scroll_of(content), config.get("text"))
            return

        grid_host = QWidget()
        grid = QGridLayout(grid_host)
        total_columns = 100
        current_row = 0
        current_col = 0
        for child in config.get("children", []):
            fid = child.get("fid")
            kind = child.get("type")
            colspan = child.get("colspan", total_columns)
            feature = None
            if kind == RADIO:
                feature = LabeledRadioGroup(fid, child)
            elif kind == CHECK:
                feature = LabeledCheckGroup(fid, child)
            elif kind == SPIN:
                params = child.get("params") or {}
                feature = LabeledSpinBox(fid, child.get("text"), params.get("form", 0), params.get("to", 9))
            elif kind == TEXT:
                feature = LabeledEntry(fid, child.get("text"))
            elif kind == ARRAY:
                feature = LabeledNumericArray(
                    fid,
                    child.get("text"),
                    child.get("length"),
                    child.get("labels"),
                    child.get("values"),
                    child.get("min"),
                    child.get("max"),
                    child.get("cols"),
                )
            elif kind == SELECT:
                feature = LabeledSelect(fid, child)
            elif kind == LOCATION:
                feature = LabeledCoordinate(fid, child)
            elif kind == WINDOWS:
                feature = LabeledWindowButton(fid, child, self.controller)
            elif kind == SEPARATOR:
                current_row += 1
                line = QFrame()
                line.setFrameShape(QFrame.Shape.HLine)
                grid.addWidget(line, current_row, 0, 1, total_columns)
                current_row += 1
                current_col = 0
                continue
            if feature is None:
                continue
            if current_col + colspan > total_columns:
                current_row += 1
                current_col = 0
            grid.addWidget(feature, current_row, current_col, 1, colspan)
            current_col += colspan
            if fid and kind != WINDOWS:
                self.feature_vars[fid] = feature
                self._watch(feature)
        for index in range(total_columns):
            grid.setColumnStretch(index, 1)
        self.add_tab(scroll_of(grid_host), config.get("text"))

    def _create_tray_icon(self):
        try:
            image = Image.open(LOGO_PATH)
            menu_items = [
                pystray.MenuItem("显示主界面", self.restore_from_tray),
                pystray.MenuItem("退出", self._quit_app),
            ]
            self.tray_icon = pystray.Icon(APP_FULL_NAME, icon=image, menu=pystray.Menu(*menu_items))
            if sys.platform == "win32":
                self.tray_icon._menu = pystray.Menu(
                    pystray.MenuItem("__DOUBLE_CLICK__", lambda icon, item: self.restore_from_tray(), default=True, visible=False),
                    *menu_items,
                )
            self.tray_icon_running.set()
            self.tray_thread = threading.Thread(target=self._run_tray_icon, daemon=True)
            self.tray_thread.start()
        except ImportError:
            print("警告：pystray 未安装，系统托盘功能不可用")
        except Exception as exc:
            print(f"创建托盘图标失败: {exc}")

    def _run_tray_icon(self):
        try:
            while self.tray_icon_running.is_set():
                try:
                    self.tray_icon.run()
                    break
                except Exception as exc:
                    print(f"托盘图标运行错误: {exc}")
                    time.sleep(1)
        finally:
            with self._tray_cleanup_lock:
                self._tray_cleanup_done = True

    def _cleanup_tray_icon(self):
        with self._tray_cleanup_lock:
            if self._tray_cleanup_done:
                return
            self.is_quitting = True
            self.tray_icon_running.clear()
            if self.tray_icon:
                try:
                    self.tray_icon.stop()
                except Exception:
                    pass
            self._tray_cleanup_done = True

    def _quit_app(self, icon=None, item=None):
        self._cleanup_tray_icon()
        post_to_ui(self._save_and_exit)

    def _save_and_exit(self):
        try:
            self.save_window_geometry()
        except Exception:
            pass
        os._exit(0)

    def restore_from_tray(self, icon=None, item=None):
        if not self.is_quitting:
            post_to_ui(self._do_restore_window)

    def _do_restore_window(self):
        self.master.showNormal()
        self.master.raise_()
        self.master.activateWindow()

    def on_tab_changed(self, index):
        if self.is_quitting:
            return
        self.refresh_apply_button()

    def _watch(self, feature):
        changed = getattr(feature, "changed", None)
        if changed is not None:
            changed.connect(self.refresh_apply_button)

    def refresh_apply_button(self, *_args):
        if not self._apply_ready or self.is_quitting:
            return
        selected = ""
        if self.notebook is not None and self.notebook.currentIndex() >= 0:
            selected = self.notebook.tabText(self.notebook.currentIndex())
        blocked = selected in ("素材管理", "D2R多开器", "免责声明")
        dirty = False if blocked else self.controller.settings_dirty()
        self.apply_button.setEnabled(not blocked and dirty)
        self.apply_button.setToolTip("" if blocked or dirty else "当前没有需要应用的修改")

    def update_ui_state(self):
        tab_fids = [
            child["fid"]
            for tab in self.all_features_config.get("tabs", [])
            for child in tab.get("children", [])
            if "fid" in child
        ]
        for fid, var in self.feature_vars.items():
            if fid in self.all_features_config["checktable"]:
                var.set(jcy_config.SETTINGS.get(fid, {}))
            elif fid in tab_fids:
                var.set(jcy_config.SETTINGS.get(fid))
        self._apply_ready = True
        self.refresh_apply_button()

    def save_window_geometry(self):
        frame = self.master.frameGeometry()
        data = {"x": int(frame.x()), "y": int(frame.y()), "width": int(self.master.width()), "height": int(self.master.height())}
        self.controller.file_operations.save_win_config(data)

    def load_window_geometry(self):
        data = self.controller.file_operations.load_win_config()
        if data is not None:
            self.master.resize(APP_SIZE["width"], APP_SIZE["height"])
            self.master.move(int(data["x"]), int(data["y"]))

    def add_tab(self, tab, tab_name: str):
        self.notebook.addTab(tab, tab_name)
        self.tab_map[tab_name] = tab

    def hide_tab(self, tab_name: str):
        tab = self.tab_map.get(tab_name)
        if tab is not None:
            index = self.notebook.indexOf(tab)
            if index >= 0:
                self.notebook.setTabVisible(index, False)

    def show_tab(self, tab_name: str):
        tab = self.tab_map.get(tab_name)
        if tab is not None:
            index = self.notebook.indexOf(tab)
            if index >= 0:
                self.notebook.setTabVisible(index, True)

    def visible(self):
        self.load_window_geometry()


class LabeledRadioGroup(QGroupBox):
    changed = Signal()

    def __init__(self, feature_id, data):
        super().__init__(data["text"])
        self.feature_id = feature_id
        self._title = data["text"]
        self.group = QButtonGroup(self)
        params = data.get("params", {})
        if isinstance(params, list):
            merged = {}
            for item in params:
                merged.update(item)
            params = merged
        row = QHBoxLayout(self)
        for key, label in params.items():
            button = QRadioButton(str(label))
            button.setProperty("key", key)
            self.group.addButton(button)
            row.addWidget(button)
        self.group.buttonClicked.connect(lambda *_: self.changed.emit())

    def get(self):
        button = self.group.checkedButton()
        return None if button is None else button.property("key")

    def set(self, key):
        for button in self.group.buttons():
            button.setChecked(button.property("key") == key)

    @property
    def text(self):
        return self._title


class LabeledCheckGroup(QGroupBox):
    changed = Signal()

    def __init__(self, feature_id, data, default_selected=None):
        super().__init__(data["text"])
        self.feature_id = feature_id
        self._title = data["text"]
        self.boxes = {}
        if default_selected is None:
            default_selected = []
        params = data.get("params", {})
        columns = data.get("columns", 8)
        is_flac = data.get("flac", False)
        grid = QGridLayout(self)
        for idx, (key, param) in enumerate(params.items()):
            label = param["text"] if isinstance(param, dict) else str(param)
            box = QCheckBox(translate(label))
            box.setChecked(key in default_selected)
            box.toggled.connect(lambda *_: self.changed.emit())
            self.boxes[key] = box
            row = idx // columns
            col = (idx % columns) * 2
            grid.addWidget(box, row, col)
            if is_flac:
                sound = CUSTOM_SOUNDS.get(key) or {}
                flac_path = os.path.join(str(MOD_PATH), sound.get("path", ""))
                play = QPushButton("▶")
                play.setFixedWidth(32)
                play.clicked.connect(lambda _checked=False, path=flac_path: play_flac(path))
                grid.addWidget(play, row, col + 1)

    def get(self):
        return [key for key, box in self.boxes.items() if box.isChecked()]

    def set(self, selected_keys):
        if selected_keys is None:
            selected_keys = []
        for key, box in self.boxes.items():
            box.setChecked(key in selected_keys)

    @property
    def text(self):
        return self._title


class LabeledSpinBox(QGroupBox):
    changed = Signal()

    def __init__(self, feature_id, text, from_=0, to=9, increment=1, default_value=0):
        super().__init__(text)
        self.feature_id = feature_id
        self.spin = QSpinBox()
        self.spin.setRange(int(from_), int(to))
        self.spin.setSingleStep(int(increment))
        self.spin.setValue(int(default_value))
        self.spin.setReadOnly(True)
        self.spin.valueChanged.connect(lambda *_: self.changed.emit())
        layout = QHBoxLayout(self)
        layout.addWidget(self.spin)
        layout.addStretch(1)

    def get(self):
        return self.spin.value()

    def set(self, value):
        try:
            self.spin.setValue(int(value))
        except (TypeError, ValueError):
            pass


class LabeledEntry(QGroupBox):
    changed = Signal()

    def __init__(self, feature_id, text, default_value="", readonly=False):
        super().__init__(text)
        self.feature_id = feature_id
        self.entry = QLineEdit(str(default_value))
        self.entry.setReadOnly(readonly)
        self.entry.textChanged.connect(lambda *_: self.changed.emit())
        layout = QHBoxLayout(self)
        layout.addWidget(self.entry)

    def get(self):
        return self.entry.text()

    def set(self, value):
        self.entry.setText("" if value is None else str(value))


class LabeledNumericArray(QGroupBox):
    changed = Signal()

    def __init__(self, feature_id, text, length=1, labels=None, default_values=None, min_value=None, max_value=None, max_per_row=3):
        title = f"{text}: {min_value}-{max_value}" if min_value is not None and max_value is not None else f"{text}"
        super().__init__(title)
        self.feature_id = feature_id
        self.length = length or 1
        self.entries = []
        if labels is None:
            labels = [f"[{i}]" for i in range(self.length)]
        else:
            labels = list(labels)
        if default_values is None:
            default_values = [0] * self.length
        else:
            default_values = list(default_values)
        labels = labels[: self.length]
        default_values = default_values[: self.length]
        if len(labels) < self.length:
            labels += [f"[{i}]" for i in range(len(labels), self.length)]
        if len(default_values) < self.length:
            default_values += [0] * (self.length - len(default_values))
        per_row = max_per_row if max_per_row else 3
        grid = QGridLayout(self)
        for i in range(self.length):
            entry = QLineEdit(str(default_values[i]))
            entry.setFixedWidth(72)
            entry.textChanged.connect(lambda *_: self.changed.emit())
            self.entries.append(entry)
            grid.addWidget(QLabel(labels[i] + ":"), i // per_row, (i % per_row) * 2)
            grid.addWidget(entry, i // per_row, (i % per_row) * 2 + 1)

    def get(self):
        return [entry.text().strip() for entry in self.entries]

    def set(self, values):
        if values is None:
            return
        if not isinstance(values, (list, tuple)):
            values = [values]
        for i, entry in enumerate(self.entries):
            if i < len(values):
                entry.setText(str(values[i]).strip())


class LabeledCoordinate(QGroupBox):
    changed = Signal()

    def __init__(self, feature_id, data):
        super().__init__(data.get("text", ""))
        self.feature_id = feature_id
        params = data.get("params", {})
        self.entry_x = QLineEdit(str(params.get("x", 0)))
        self.entry_y = QLineEdit(str(params.get("y", 0)))
        self.entry_x.setFixedWidth(72)
        self.entry_y.setFixedWidth(72)
        self.entry_x.textChanged.connect(lambda *_: self.changed.emit())
        self.entry_y.textChanged.connect(lambda *_: self.changed.emit())
        row = QHBoxLayout(self)
        row.addWidget(QLabel("X:"))
        row.addWidget(self.entry_x)
        row.addWidget(QLabel("Y:"))
        row.addWidget(self.entry_y)
        row.addStretch(1)

    def get(self):
        try:
            x = int(self.entry_x.text())
        except ValueError:
            x = 0
        try:
            y = int(self.entry_y.text())
        except ValueError:
            y = 0
        return {"x": x, "y": y}

    def set(self, value):
        if isinstance(value, dict):
            self.entry_x.setText(str(int(value.get("x", 0))))
            self.entry_y.setText(str(int(value.get("y", 0))))


class LabeledSelect(QGroupBox):
    changed = Signal()

    def __init__(self, feature_id, data, default_selected=None):
        super().__init__(data["text"])
        self.feature_id = feature_id
        self._title = data["text"]
        self.combo = QComboBox()
        params = data.get("params", {})
        for key, label in params.items():
            self.combo.addItem(str(label), key)
        self.combo.currentIndexChanged.connect(lambda *_: self.changed.emit())
        if default_selected in params:
            index = self.combo.findData(default_selected)
            if index >= 0:
                self.combo.setCurrentIndex(index)
        layout = QHBoxLayout(self)
        layout.addWidget(self.combo)

    def get(self):
        return self.combo.currentData()

    def set(self, key):
        index = self.combo.findData(key)
        if index >= 0:
            self.combo.setCurrentIndex(index)

    @property
    def text(self):
        return self._title


class LabeledWindowButton(QGroupBox):
    def __init__(self, feature_id, data, controller=None):
        super().__init__(data["text"])
        self.feature_id = feature_id
        self.controller = controller
        self._title = data["text"]
        params = data.get("params", {})
        self.window_name = params["name"]
        self.view_class = params["view"]
        self.dialog = None
        button = QPushButton(self.window_name)
        button.clicked.connect(self.open_window)
        layout = QHBoxLayout(self)
        layout.addWidget(button)

    def open_window(self):
        if self.dialog is not None and self.dialog.isVisible():
            self.dialog.raise_()
            self.dialog.activateWindow()
            return
        self.dialog = QDialog(self.window())
        self.dialog.setWindowTitle(self.window_name)
        self.dialog.resize(APP_SIZE["width"], APP_SIZE["height"])
        layout = QVBoxLayout(self.dialog)
        try:
            self.view = self.view_class(controller=self.controller)
            layout.addWidget(self.view)
        except Exception:
            self.dialog.close()
            self.dialog = None
            self.view = None
            raise
        self.dialog.show()

    @property
    def text(self):
        return self._title


class ItemNotificationTable(QWidget):
    changed = Signal()
    COLUMNS = ["名稱", "語音提示", "光柱提示", "光圈提示", "掉落提示"]

    def __init__(self, config_dict=None, config_key=None):
        super().__init__()
        self.config_dict = config_dict or {}
        self.config_key = config_key
        self._silent = False
        self.boxes = []
        count = len(ITEM_NOTIFICATIONS)
        settings_values = self.config_dict.setdefault(self.config_key, [])
        while len(settings_values) < count:
            settings_values.append([False, False, False, False])
        for row in settings_values:
            while len(row) < 4:
                row.append(False)

        self.table = QTableWidget(count, 5)
        self.table.setHorizontalHeaderLabels(self.COLUMNS)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        lng = jcy_config.SETTINGS.get(Language.ZHCN.value, Language.ZHTW.value)
        for i, key in enumerate(ITEM_NOTIFICATIONS):
            text = jcy_config.LOCAL_EXT_DICT.get(key, {}).get(lng, key)
            self.table.setItem(i, 0, QTableWidgetItem(str(text)))
            row_boxes = []
            for j in range(4):
                box = QCheckBox()
                box.setChecked(as_bool(settings_values[i][j]))
                box.stateChanged.connect(lambda _state, row=i, col=j, widget=box: self._on_var_changed(row, col, widget))
                holder = QWidget()
                lay = QHBoxLayout(holder)
                lay.setContentsMargins(0, 0, 0, 0)
                lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
                lay.addWidget(box)
                self.table.setCellWidget(i, j + 1, holder)
                row_boxes.append(box)
            self.boxes.append(row_boxes)
        layout = QVBoxLayout(self)
        layout.setContentsMargins(0, 0, 0, 0)
        layout.addWidget(self.table)
        self.update_config()

    def get(self):
        return [[box.isChecked() for box in row] for row in self.boxes]

    def set(self, state_list):
        self._silent = True
        state_list = state_list or []
        for i, row in enumerate(self.boxes):
            for j, box in enumerate(row):
                value = False
                if i < len(state_list) and j < len(state_list[i]):
                    value = as_bool(state_list[i][j])
                box.setChecked(value)
        self._silent = False
        self.update_config()

    def update_config(self):
        if self.config_key:
            self.config_dict[self.config_key] = self.get()

    def _on_var_changed(self, i, j, box):
        if self._silent:
            return
        self.config_dict[self.config_key][i][j] = box.isChecked()
        self.changed.emit()


class MagicAffixUnifiedTable(QWidget):
    COLUMNS = ["名稱", "效果", "備註", "勾選"]

    def __init__(self, controller):
        super().__init__()
        self.controller = controller
        self.data_dict = MAGIC_AFFIXS
        self.boxes = {}
        settings = jcy_config.SETTINGS.get(Function.MAGIC_ITEM.value, {})
        self.table = QTableWidget(len(self.data_dict), 4)
        self.table.setHorizontalHeaderLabels(self.COLUMNS)
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeMode.Stretch)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        for i, (key, info) in enumerate(self.data_dict.items()):
            self.table.setItem(i, 0, QTableWidgetItem(str(info.get("NameStr", ""))))
            self.table.setItem(i, 1, QTableWidgetItem(str(info.get("effect", ""))))
            self.table.setItem(i, 2, QTableWidgetItem(str(info.get("remark", ""))))
            box = QCheckBox()
            box.setChecked(as_bool(settings.get(key, False)))
            holder = QWidget()
            lay = QHBoxLayout(holder)
            lay.setContentsMargins(0, 0, 0, 0)
            lay.setAlignment(Qt.AlignmentFlag.AlignCenter)
            lay.addWidget(box)
            self.table.setCellWidget(i, 3, holder)
            self.boxes[key] = box
        save = QPushButton("保存设置")
        save.clicked.connect(self.save_and_close)
        layout = QVBoxLayout(self)
        layout.addWidget(self.table, 1)
        row = QHBoxLayout()
        row.addStretch(1)
        row.addWidget(save)
        layout.addLayout(row)

    def get(self):
        return {key: box.isChecked() for key, box in self.boxes.items()}

    def set(self, cfg):
        for key, value in (cfg or {}).items():
            if key in self.boxes:
                self.boxes[key].setChecked(as_bool(value))

    def save_and_close(self):
        cfg = self.get()
        try:
            if not self._save_settings(cfg):
                return
        except Exception as exc:
            messagebox.showerror("保存失败", f"保存设置时发生错误：\n{exc}", parent=self.window())
            return
        messagebox.showinfo("保存成功", "设置已保存。", parent=self.window())
        self.window().close()

    def _save_settings(self, cfg):
        if not self.controller._mod_dir_writable():
            if not messagebox.askyesno(
                "需要管理员权限",
                "游戏目录不可写，保存这项设置需要管理员权限。\n是否以管理员身份重新打开并写回？",
                parent=self.window(),
            ):
                return False
            snapshot = dict(jcy_config.SETTINGS)
            snapshot[Function.MAGIC_ITEM.value] = cfg
            self.controller.feature_state_manager.save_settings(snapshot)
            self.controller._relaunch_elevated([])
            return False
        jcy_config.SETTINGS[Function.MAGIC_ITEM.value] = cfg
        self.controller.feature_state_manager.save_settings(jcy_config.SETTINGS)
        self.controller.feature_state_manager.load_settings()
        self.controller.file_operations.modify_magic_affixs(cfg)
        return True


class D2RLauncherApp(QWidget):
    def __init__(self):
        super().__init__()
        self.machine_key = self.get_machine_key()
        self.fernet = Fernet(self.machine_key)
        self.accounts = []
        self.account_vars = []
        self.load_config()
        self.build_ui()

    def load_config(self):
        if os.path.exists(ACCOUNTS_PATH):
            with open(ACCOUNTS_PATH, "r", encoding="utf-8") as handle:
                data = json.load(handle)
                self.global_config = data.get("global", {"d2r_path": "", "region": "kr.actual.battle.net", "launch_interval": 5})
                self.accounts = [self.decrypt_account_data(acc) for acc in data.get("accounts", [])]
        else:
            self.global_config = {"d2r_path": "", "region": "kr.actual.battle.net", "launch_interval": 5}
            self.accounts = []

    def save_config(self):
        self.sync_ui_to_config()
        self.global_config["region"] = self._region()
        data = {"global": self.global_config, "accounts": [self.encrypt_account_data(acc) for acc in self.accounts]}
        with open(ACCOUNTS_PATH, "w", encoding="utf-8") as handle:
            json.dump(data, handle, ensure_ascii=False, indent=2)

    def build_ui(self):
        root = QVBoxLayout(self)
        frame_global = QGroupBox("全局设置")
        grid = QGridLayout(frame_global)
        help_label = ClickLabel("https://bbs.d.163.com/forum.php?mod=viewthread&tid=175119207&page=5#pid218155737")
        pixmap = QPixmap(str(HELP_PATH))
        if not pixmap.isNull():
            help_label.setPixmap(pixmap.scaled(24, 24, Qt.AspectRatioMode.KeepAspectRatio, Qt.TransformationMode.SmoothTransformation))
        grid.addWidget(help_label, 0, 3)
        grid.addWidget(QLabel("游戏路径:"), 0, 0)
        self.entry_path = QLineEdit(self.global_config.get("d2r_path", ""))
        grid.addWidget(self.entry_path, 0, 1)
        browse = QPushButton("浏览")
        browse.clicked.connect(self.select_d2r_path)
        grid.addWidget(browse, 0, 2)
        grid.addWidget(QLabel("区服:"), 1, 0)
        region_row = QHBoxLayout()
        self.region_buttons = {}
        saved_region = self.global_config.get("region", "kr")
        for key, label in REGION_NAME_MAP.items():
            button = QRadioButton(label)
            button.setChecked(key == saved_region)
            self.region_buttons[key] = button
            region_row.addWidget(button)
        disabled = QRadioButton("国服不能用")
        disabled.setEnabled(False)
        region_row.addWidget(disabled)
        region_row.addStretch(1)
        grid.addLayout(region_row, 1, 1, 1, 3)
        grid.addWidget(QLabel("启动间隔(秒):"), 2, 0)
        self.entry_interval = QLineEdit(str(self.global_config.get("launch_interval", 5)))
        self.entry_interval.setFixedWidth(60)
        grid.addWidget(self.entry_interval, 2, 1)
        root.addWidget(frame_global)

        self.frame_accounts = QGroupBox("账号列表")
        self.account_grid = QGridLayout(self.frame_accounts)
        root.addWidget(self.frame_accounts, 1)
        self.draw_account_table()

        bottom = QHBoxLayout()
        for text, command in (
            ("添加账号", lambda: self.edit_account(None)),
            ("保存设置", self.on_save),
            ("一键多开", self.launch_all_accounts),
            ("杀进程", self.release_mutex),
            ("全部关闭", self.close_all),
        ):
            button = QPushButton(text)
            button.clicked.connect(command)
            bottom.addWidget(button)
        root.addLayout(bottom)

    def _region(self):
        for key, button in self.region_buttons.items():
            if button.isChecked():
                return key
        return self.global_config.get("region", "kr")

    def select_d2r_path(self):
        path = filedialog.askopenfilename(self, "选择 D2R.exe", [("D2R.exe", "D2R.exe")])
        if path:
            self.entry_path.setText(path)

    def draw_account_table(self):
        clear_layout(self.account_grid)
        self.account_vars.clear()
        headers = ["启用", "昵称", "用户名", "Mod", "窗口", "静音", "编辑", "启动", "上移", "下移", "删除"]
        for col, header in enumerate(headers):
            label = QLabel(header)
            label.setFont(QFont("微软雅黑", 10, QFont.Weight.Bold))
            label.setAlignment(Qt.AlignmentFlag.AlignCenter)
            self.account_grid.addWidget(label, 0, col)
        for idx, acc in enumerate(self.accounts):
            row = idx + 1
            enabled = QCheckBox()
            enabled.setChecked(bool(acc.get("enabled", False)))
            self.account_vars.append(enabled)
            self.account_grid.addWidget(enabled, row, 0, alignment=Qt.AlignmentFlag.AlignCenter)
            values = [
                acc.get("nickname", ""),
                acc.get("username", ""),
                acc.get("mod", ""),
                "✅" if acc.get("windowed") else "❌",
                "✅" if acc.get("mute") else "❌",
            ]
            for col, text in enumerate(values, start=1):
                label = QLabel(str(text))
                label.setAlignment(Qt.AlignmentFlag.AlignCenter)
                self.account_grid.addWidget(label, row, col)
            actions = (
                ("编辑", lambda _checked=False, i=idx: self.edit_account(i)),
                ("启动", lambda _checked=False, i=idx: self.launch_account(i)),
                ("↑", lambda _checked=False, i=idx: self.move_account(i, -1)),
                ("↓", lambda _checked=False, i=idx: self.move_account(i, 1)),
                ("删除", lambda _checked=False, i=idx: self.delete_account(i)),
            )
            for offset, (text, command) in enumerate(actions):
                button = QPushButton(text)
                button.clicked.connect(command)
                self.account_grid.addWidget(button, row, 6 + offset)

    def sync_ui_to_config(self):
        self.global_config["d2r_path"] = self.entry_path.text()
        self.global_config["region"] = self._region()
        try:
            self.global_config["launch_interval"] = int(self.entry_interval.text())
        except ValueError:
            self.global_config["launch_interval"] = 5
        for idx, box in enumerate(self.account_vars):
            self.accounts[idx]["enabled"] = box.isChecked()

    def on_save(self):
        self.sync_ui_to_config()
        self.save_config()
        messagebox.showinfo("提示", "配置已保存", parent=self)

    def edit_account(self, idx=None):
        account = {
            "enabled": False,
            "nickname": "",
            "username": "",
            "password": "",
            "windowed": False,
            "mute": False,
            "mod": "",
        } if idx is None else self.accounts[idx]
        dialog = QDialog(self)
        dialog.setWindowTitle("添加账号" if idx is None else "编辑账号")
        form = QGridLayout(dialog)
        enabled = QCheckBox()
        enabled.setChecked(bool(account.get("enabled", False)))
        nickname = QLineEdit(account.get("nickname", ""))
        username = QLineEdit(account.get("username", ""))
        password = QLineEdit(account.get("password", ""))
        password.setEchoMode(QLineEdit.EchoMode.Password)
        windowed = QCheckBox()
        windowed.setChecked(bool(account.get("windowed", False)))
        mute = QCheckBox()
        mute.setChecked(bool(account.get("mute", False)))
        mod = QLineEdit(account.get("mod", ""))
        fields = [
            ("启用", enabled),
            ("昵称", nickname),
            ("用户名", username),
            ("密码", password),
            ("窗口模式", windowed),
            ("静音", mute),
            ("Mod", mod),
        ]
        for row, (label, widget) in enumerate(fields):
            form.addWidget(QLabel(label), row, 0)
            form.addWidget(widget, row, 1)

        def save():
            data = {
                "enabled": enabled.isChecked(),
                "nickname": nickname.text(),
                "username": username.text(),
                "password": password.text(),
                "windowed": windowed.isChecked(),
                "mute": mute.isChecked(),
                "mod": mod.text(),
            }
            if idx is None:
                self.accounts.append(data)
            else:
                self.accounts[idx] = data
            self.save_config()
            self.draw_account_table()
            dialog.accept()

        save_button = QPushButton("保存")
        save_button.clicked.connect(save)
        form.addWidget(save_button, 7, 0, 1, 2)
        dialog.exec()

    def move_account(self, idx, direction):
        new_idx = idx + direction
        if 0 <= new_idx < len(self.accounts):
            self.accounts[idx], self.accounts[new_idx] = self.accounts[new_idx], self.accounts[idx]
            self.draw_account_table()

    def delete_account(self, idx):
        if messagebox.askyesno("确认", "确定删除该账号？", parent=self):
            if 0 <= idx < len(self.accounts):
                del self.accounts[idx]
                self.draw_account_table()
                self.save_config()

    def launch_account(self, idx):
        acc = self.accounts[idx]
        print(f"准备启动账号: {acc.get('nickname', f'账号{idx + 1}')} ({acc.get('username')})")
        threading.Thread(target=self._handle_and_launch, args=(acc,), daemon=True).start()

    def _handle_and_launch(self, acc):
        self.release_mutex()
        d2r_path = self.global_config.get("d2r_path", "")
        if not d2r_path or not os.path.exists(d2r_path):
            post_to_ui(lambda: messagebox.showerror("错误", f"游戏路径不存在：{d2r_path}", parent=self))
            return
        region_key = self.global_config.get("region", "kr")
        region_domain = REGION_DOMAIN_MAP.get(region_key, "kr.actual.battle.net")
        args = [d2r_path, "-username", acc.get("username", ""), "-password", acc.get("password", ""), "-address", region_domain]
        if acc.get("windowed"):
            args.append("-w")
        if acc.get("mute"):
            args.append("-ns")
        if acc.get("mod"):
            args += ["-mod", acc["mod"], "-txt"]
        try:
            proc = subprocess.Popen(args)
            print(f"启动成功: PID {proc.pid}")
            time.sleep(3)
            self.rename_d2r_window_by_pid(proc.pid, region_key, acc.get("nickname", ""), acc.get("mod", ""))
        except Exception as exc:
            print(f"启动失败: {exc}")

    def release_mutex(self):
        run_release_mutex()

    def launch_all_accounts(self):
        self.sync_ui_to_config()
        self.save_config()

        def launcher():
            for idx, acc in enumerate(self.accounts):
                if acc.get("enabled"):
                    self.launch_account(idx)
                    time.sleep(self.global_config.get("launch_interval", 5))

        threading.Thread(target=launcher, daemon=True).start()

    def close_all(self):
        if messagebox.askyesno("确认", "确定关闭所有D2R窗口?", parent=self):
            subprocess.run(["taskkill", "/IM", "D2R.exe", "/F"], shell=True)

    def rename_d2r_window_by_pid(self, pid, region_key, nickname, mod):
        region_name = REGION_NAME_MAP.get(region_key, region_key)
        title = f"{region_name}.{nickname}"
        if mod:
            title += f".{mod}"

        def callback(hwnd, lparam):
            try:
                _thread, window_pid = win32process.GetWindowThreadProcessId(hwnd)
                if window_pid == lparam:
                    win32gui.SetWindowText(hwnd, title)
                    return False
            except Exception as exc:
                print(f"窗口处理失败: {exc}")
            return True

        win32gui.EnumWindows(callback, pid)

    def encrypt_account_data(self, account: dict) -> dict:
        encrypted = account.copy()
        for key in ("username", "password"):
            val = encrypted.get(key, "")
            if val and not str(val).startswith("gAAAA"):
                encrypted[key] = self.encrypt(val)
        return encrypted

    def decrypt_account_data(self, account: dict) -> dict:
        decrypted = account.copy()
        for key in ("username", "password"):
            decrypted[key] = self.decrypt(decrypted.get(key, ""))
        return decrypted

    def get_machine_key(self) -> bytes:
        if os.path.exists(MACHINE_KEY_PATH):
            try:
                with open(MACHINE_KEY_PATH, "rb") as handle:
                    key = handle.read().strip()
                    if key:
                        return key
            except Exception as exc:
                print(f"读取 Key 文件失败: {exc}")
        node = uuid.getnode()
        sha = hashlib.sha256(str(node).encode()).digest()
        machine_key_bytes = base64.urlsafe_b64encode(sha[:32])
        try:
            with open(MACHINE_KEY_PATH, "wb") as handle:
                handle.write(machine_key_bytes)
        except Exception as exc:
            print(f"保存 Key 文件失败: {exc}")
        return machine_key_bytes

    def encrypt(self, text: str) -> str:
        return self.fernet.encrypt(text.encode()).decode()

    def decrypt(self, token: str) -> str:
        try:
            return Fernet(self.get_machine_key()).decrypt(token.encode()).decode()
        except InvalidToken:
            return token


class _DirVar:
    def __init__(self, edit: QLineEdit):
        self.edit = edit

    def get(self):
        return self.edit.text()

    def set(self, value):
        self.edit.setText("" if value is None else str(value))


class AssetManagerUI(QWidget):
    def __init__(self, controller=None, mod_root=None, assets=None, categories=None):
        super().__init__()
        self.controller = controller
        self.mod_root = mod_root or MOD_PATH
        self._external_assets = assets if assets is not None else ASSETS
        self._types = ASSET_TYPE
        self.dir_edit = QLineEdit(str(jcy_config.SETTINGS.get(ASSET_PATH, "") or ""))
        self.asset_dir = _DirVar(self.dir_edit)
        self._build_ui()

    def _build_ui(self):
        root = QVBoxLayout(self)
        top = QHBoxLayout()
        top.addWidget(QLabel("素材包目录："))
        top.addWidget(self.dir_edit, 1)
        choose = QPushButton("选择目录")
        choose.clicked.connect(self._choose_dir)
        reapply = QPushButton("一键应用已选素材")
        reapply.clicked.connect(self._reapply_selected)
        top.addWidget(choose)
        top.addWidget(reapply)
        root.addLayout(top)
        self.table = QTableWidget(0, 3)
        self.table.setHorizontalHeaderLabels(["素材类型", "已选素材", "操作"])
        self.table.verticalHeader().setVisible(False)
        self.table.horizontalHeader().setSectionResizeMode(0, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(1, QHeaderView.ResizeMode.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(2, QHeaderView.ResizeMode.ResizeToContents)
        self.table.setEditTriggers(QTableWidget.EditTrigger.NoEditTriggers)
        self.table.setSelectionMode(QTableWidget.SelectionMode.NoSelection)
        root.addWidget(self.table, 1)
        self.refresh_main_list()

    def refresh_main_list(self):
        self.table.setRowCount(0)
        for type_info in self._types:
            type_id = type_info.get("type")
            type_zh = type_info.get("zhCN")
            current_asset_id = jcy_config.ASSET_CONFIG.get(type_id, 0)
            full_name = ""
            if current_asset_id != 0:
                matched = ASSET_DICT.get(current_asset_id)
                if matched:
                    full_name = f"{current_asset_id}. {matched.get('name', '未知素材包')}"
                else:
                    full_name = f"{current_asset_id}. 未知素材包"
            row = self.table.rowCount()
            self.table.insertRow(row)
            self.table.setItem(row, 0, QTableWidgetItem(str(type_zh)))
            name_item = QTableWidgetItem(full_name)
            if not full_name:
                name_item.setForeground(Qt.GlobalColor.gray)
            self.table.setItem(row, 1, name_item)
            actions = QWidget()
            lay = QHBoxLayout(actions)
            lay.setContentsMargins(4, 2, 4, 2)
            remove = QPushButton("移除已选素材")
            remove.setEnabled(current_asset_id in ASSET_DICT)
            remove.clicked.connect(lambda _checked=False, target=type_id: self._remove_selected_asset(target))
            select = QPushButton("选择素材")
            select.clicked.connect(lambda _checked=False, target=type_id: self._open_selection_dialog(target))
            lay.addWidget(remove)
            lay.addWidget(select)
            self.table.setCellWidget(row, 2, actions)
        self.table.resizeRowsToContents()

    def _remove_selected_asset(self, target_type):
        asset_id = jcy_config.ASSET_CONFIG.get(target_type, 0)
        if not asset_id:
            return
        asset = ASSET_DICT.get(asset_id)
        if not asset:
            messagebox.showerror("错误", f"找不到素材包：{asset_id}", parent=self)
            return
        if not self.controller._mod_dir_writable():
            if messagebox.askyesno(
                "需要管理员权限",
                "游戏目录不可写，移除素材需要管理员权限。\n将重新打开控制器，请在新窗口中再次移除。是否继续？",
                parent=self,
            ):
                self.controller._relaunch_elevated([])
            return
        try:
            result = self.controller.file_operations.remove_asset(asset)
            if result.get("ok"):
                self.controller._write_applied_stamp()
                messagebox.showinfo("完成", result.get("message"), parent=self)
            else:
                messagebox.showerror("错误", result.get("message"), parent=self)
        except Exception as exc:
            print(exc)
            messagebox.showerror("错误", f"移除失败：{exc}", parent=self)
        finally:
            self.refresh_main_list()

    def _open_selection_dialog(self, target_type):
        AssetSelectionDialog(self.window(), target_type, self.controller, self.asset_dir, self)

    def _reapply_selected(self):
        selected = [asset_id for asset_id in jcy_config.ASSET_CONFIG.values() if asset_id]
        if not selected:
            messagebox.showinfo("完成", "没有已选素材。", parent=self)
            return
        QApplication.setOverrideCursor(Qt.CursorShape.WaitCursor)
        try:
            notes = self.controller.reapply_saved_assets()
            self.controller._write_applied_stamp(include_assets=not notes)
        finally:
            QApplication.restoreOverrideCursor()
        self.refresh_main_list()
        if notes:
            messagebox.showwarning("部分素材未应用", "\n".join(notes), parent=self)
        else:
            messagebox.showinfo("完成", f"已重新应用 {len(selected)} 个素材。", parent=self)

    def _choose_dir(self):
        path = filedialog.askdirectory(self, "选择素材存放目录")
        if path:
            self.asset_dir.set(path)
            jcy_config.SETTINGS[ASSET_PATH] = path
            self.controller.feature_state_manager.save_settings(jcy_config.SETTINGS)
            self.controller.file_operations.scan_asset_package()
            self.refresh_main_list()


class _DownloadBridge(QObject):
    progress = Signal(int)
    failed = Signal(str)
    finished = Signal()


class AssetSelectionDialog(QDialog):
    def __init__(self, master, target_type, controller, asset_dir_var, main_ui):
        super().__init__(master)
        self.setWindowTitle("选择素材")
        self.resize(650, 600)
        self.controller = controller
        self.target_type = target_type
        self.asset_dir = asset_dir_var
        self.main_ui = main_ui
        self._external_assets = main_ui._external_assets
        self._types = main_ui._types
        self.type_zh = "未知类型"
        for item in self._types:
            if item.get("type") == self.target_type:
                self.type_zh = item.get("zhCN")
                break
        self._build_ui()
        self.refresh_status()
        self.exec()

    def _build_ui(self):
        root = QVBoxLayout(self)
        header = QHBoxLayout()
        title = QLabel("素材类型：")
        title.setFont(QFont("微软雅黑", 10, QFont.Weight.Bold))
        header.addWidget(title)
        header.addWidget(QLabel(str(self.type_zh)))
        self.type_count_label = QLabel("数量：0")
        header.addWidget(self.type_count_label)
        header.addStretch(1)
        root.addLayout(header)
        host = QWidget()
        self.blocks = QVBoxLayout(host)
        scroll = scroll_of(host)
        root.addWidget(scroll, 1)
        matched = [asset for asset in self._external_assets if asset.get("type") == self.target_type]
        self.asset_blocks = []
        for asset in matched:
            frame = self._create_asset_block(asset)
            self.blocks.addWidget(frame)
            self.asset_blocks.append((asset, frame))
        self.blocks.addStretch(1)

    def _create_asset_block(self, asset):
        title = f"{asset.get('id')}. {asset.get('name') or '<unnamed>'}"
        frame = QGroupBox(f"  {title}  ")
        layout = QVBoxLayout(frame)
        size_text = human_size(asset.get("size", 0)) if asset.get("size") else "未知"
        for text in (
            f"描述：{asset.get('description', '')}",
            f"容量：{size_text}",
            f"出处：{asset.get('source', '未知')}",
            f"作者：{asset.get('author', '未知')}",
        ):
            layout.addWidget(QLabel(text))
        progress = QProgressBar()
        layout.addWidget(progress)
        frame.progress = progress
        buttons = QHBoxLayout()
        preview = QPushButton("预览")
        download = QPushButton("下载")
        apply = QPushButton("应用")
        delete = QPushButton("删除")
        preview.clicked.connect(lambda _checked=False, url=asset.get("image"): self._preview(url))
        download.clicked.connect(lambda _checked=False, item=asset, bar=progress: self._download_asset_thread(item, bar))
        apply.clicked.connect(lambda _checked=False, item=asset: self._apply_asset(item))
        delete.clicked.connect(lambda _checked=False, item=asset: self._delete_asset(item))
        for button in (preview, download, apply, delete):
            buttons.addWidget(button)
        buttons.addStretch(1)
        layout.addLayout(buttons)
        frame.buttons = {"preview": preview, "download": download, "apply": apply, "delete": delete}
        return frame

    def refresh_status(self, update_layout=True):
        count = sum(1 for asset in self._external_assets if asset.get("type") == self.target_type)
        self.type_count_label.setText(f"数量：{count}")
        for asset, frame in self.asset_blocks:
            exists = jcy_config.ASSET_PACKAGE.get(asset["id"], False)
            frame.buttons["apply"].setEnabled(bool(exists))
            frame.buttons["delete"].setEnabled(bool(exists))

    def _download_asset_thread(self, asset, progress):
        bridge = _DownloadBridge(self)
        bridge.progress.connect(progress.setValue)
        bridge.failed.connect(lambda text: messagebox.showerror("下载失败", text, parent=self))
        bridge.finished.connect(lambda: self._download_finished(progress))
        threading.Thread(target=self._download_asset, args=(asset, bridge), daemon=True).start()

    def _download_finished(self, progress):
        progress.setValue(0)
        self.refresh_status(update_layout=False)
        self.main_ui.refresh_main_list()

    def _download_asset(self, asset, bridge):
        asset_dir = self.asset_dir.get().strip()
        if not asset_dir:
            bridge.failed.emit("请先选择素材目录！")
            bridge.finished.emit()
            return
        try:
            os.makedirs(asset_dir, exist_ok=True)
            if not asset.get("file"):
                raise ValueError("素材包文件名为空")
            zip_path = os.path.join(asset_dir, asset.get("file", ""))
            bridge.progress.emit(0)
            resp = requests.get(asset.get("url"), stream=True, timeout=15, headers={"User-Agent": "Mozilla/5.0"})
            resp.raise_for_status()
            total = int(resp.headers.get("content-length", 0))
            downloaded = 0
            last_percent = -1
            with open(zip_path, "wb") as handle:
                for chunk in resp.iter_content(8192):
                    if chunk:
                        handle.write(chunk)
                        downloaded += len(chunk)
                        new_percent = int(downloaded / total * 100) if total else 0
                        if new_percent != last_percent:
                            last_percent = new_percent
                            bridge.progress.emit(new_percent)
            if not check_file_md5(zip_path, asset.get("md5", "")):
                try:
                    os.remove(zip_path)
                except OSError:
                    pass
                raise Exception("MD5 校验失败")
            jcy_config.ASSET_PACKAGE[asset["id"]] = True
        except Exception as exc:
            bridge.failed.emit(str(exc))
        finally:
            bridge.finished.emit()

    def _preview(self, url):
        if not url:
            messagebox.showerror("错误", "没有预览链接。", parent=self)
            return
        webbrowser.open(url)

    def _apply_asset(self, asset):
        if not self.controller._mod_dir_writable():
            if messagebox.askyesno(
                "需要管理员权限",
                "游戏目录不可写，应用素材需要管理员权限。\n将重新打开控制器，请在新窗口中再次应用。是否继续？",
                parent=self,
            ):
                self.controller._relaunch_elevated([])
            return
        try:
            asset_type = asset.get("type")
            if not asset_type or asset_type not in {item.get("type") for item in self._types}:
                messagebox.showerror("错误", "素材类型无效", parent=self)
                return
            old_asset_id = jcy_config.ASSET_CONFIG.get(asset_type, 0)
            if old_asset_id:
                old_asset = ASSET_DICT.get(old_asset_id)
                if not old_asset:
                    messagebox.showerror("错误", f"找不到原素材包：{old_asset_id}", parent=self)
                    return
                remove_result = self.controller.file_operations.remove_asset(old_asset)
                if not remove_result.get("ok"):
                    messagebox.showerror("错误", remove_result.get("message", "原素材移除失败"), parent=self)
                    return
            result = self.controller.file_operations.apply_asset(asset)
            if result.get("ok"):
                self.controller._write_applied_stamp()
                messagebox.showinfo("完成", result.get("message"), parent=self)
            else:
                messagebox.showerror("错误", result.get("message"), parent=self)
        except Exception as exc:
            print(exc)
            messagebox.showerror("错误", f"应用失败：{exc}", parent=self)
        finally:
            self.refresh_status(update_layout=False)
            self.main_ui.refresh_main_list()

    def _delete_asset(self, asset):
        zip_path = os.path.join(self.asset_dir.get().strip(), asset.get("file", ""))
        if os.path.exists(zip_path) and messagebox.askyesno("确认", f"确定要删除 {asset.get('file')} 吗？", parent=self):
            try:
                os.remove(zip_path)
                jcy_config.ASSET_PACKAGE[asset["id"]] = False
                messagebox.showinfo("完成", "素材包已删除。", parent=self)
            except Exception as exc:
                messagebox.showerror("错误", f"删除失败：{exc}", parent=self)
        self.refresh_status(update_layout=False)
        self.main_ui.refresh_main_list()


class FlatSwitchRow(QWidget):
    changed = Signal()

    def __init__(self, feature_id, data, default_selected=SWITCH_OFF):
        super().__init__()
        self.feature_id = feature_id
        self.group = QButtonGroup(self)
        outer = QVBoxLayout(self)
        outer.setContentsMargins(8, 0, 8, 0)
        row_host = QWidget()
        row = QHBoxLayout(row_host)
        row.setContentsMargins(0, 6, 0, 6)
        category = QLabel(data.get("category", ""))
        category.setMinimumWidth(72)
        palette = category.palette()
        palette.setColor(QPalette.ColorRole.WindowText, QColor(128, 128, 128))
        category.setPalette(palette)
        target = QLabel(data.get("target", ""))
        target.setMinimumWidth(140)
        event = QLabel(data.get("event", ""))
        event.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Preferred)
        on = QRadioButton("开启")
        off = QRadioButton("关闭")
        on.setProperty("key", SWITCH_ON)
        off.setProperty("key", SWITCH_OFF)
        self.group.addButton(on)
        self.group.addButton(off)
        row.addWidget(category)
        row.addWidget(target)
        row.addWidget(event, 1)
        row.addWidget(on)
        row.addWidget(off)
        line = QFrame()
        line.setFrameShape(QFrame.Shape.HLine)
        outer.addWidget(row_host)
        outer.addWidget(line)
        self.group.buttonClicked.connect(lambda *_: self.changed.emit())
        self.set(default_selected)

    def get(self):
        button = self.group.checkedButton()
        return SWITCH_OFF if button is None else button.property("key")

    def set(self, key):
        target = str(key) if key is not None else SWITCH_OFF
        for button in self.group.buttons():
            button.setChecked(button.property("key") == target)
