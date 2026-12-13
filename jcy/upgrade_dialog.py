from PySide6.QtWidgets import (
    QDialog,
    QPlainTextEdit,
    QProgressBar,
    QPushButton,
    QVBoxLayout,
)

from jcy_qt import messagebox, process_events


class UpgradeDialog(QDialog):
    """升级配置文件对话框。"""

    def __init__(self, master, total_steps):
        super().__init__(master)
        self.setWindowTitle("配置升级中")
        self.resize(500, 400)
        self.total_steps = total_steps

        self.text = QPlainTextEdit()
        self.text.setReadOnly(True)
        self.progress = QProgressBar()
        self.progress.setMaximum(max(1, total_steps))
        self.progress.setValue(0)
        self.btn_close = QPushButton("关闭")
        self.btn_close.setEnabled(False)
        self.btn_close.clicked.connect(self.close)

        layout = QVBoxLayout(self)
        layout.addWidget(self.text)
        layout.addWidget(self.progress)
        layout.addWidget(self.btn_close)
        self.show()
        process_events()

    def log(self, message: str):
        self.text.appendPlainText(message)
        process_events()

    def step(self):
        self.progress.setValue(self.progress.value() + 1)
        process_events()

    def complete(self):
        self.progress.setValue(self.progress.maximum())
        self.btn_close.setEnabled(True)
        process_events()
        messagebox.showinfo("升级完成", "配置文件升级完成！", parent=self)

    def update(self):
        self.show()
        process_events()

    def destroy(self):
        self.close()
