"""独立的声呐点击窗口。启动时只读取画面，不修改原控制台或配置。"""
import sys
from threading import Event

from PyQt6.QtCore import Qt, QThread, pyqtSignal
from PyQt6.QtGui import QImage, QPixmap
from PyQt6.QtWidgets import (
    QApplication, QHBoxLayout, QLabel, QLineEdit, QPlainTextEdit, QPushButton,
    QSizePolicy, QVBoxLayout, QWidget,
)

from auto_click import run_task
from config import ADB_SERIAL


class Task(QThread):
    message = pyqtSignal(str)
    preview = pyqtSignal(object)

    def __init__(self, serial, mode, previous):
        super().__init__()
        self.serial = serial
        self.mode = mode
        self.previous = previous
        self.stop = Event()

    def show_plan(self, plan):
        if self.mode == 'click' and (self.previous is None or
                plan.hits.level != self.previous.hits.level or
                plan.hits.targets != self.previous.hits.targets or
                plan.pending != self.previous.pending):
            raise ValueError('海域、命中图或待点格子已变更，请重新预览。')
        self.preview.emit(plan)

    def run(self):
        try:
            result = run_task(self.serial, execute=self.mode != 'preview',
                              wait_new=self.mode == 'wait', stop=self.stop,
                              log=self.message.emit, on_plan=self.show_plan)
        except Exception as exc:
            result = f'已停止 · {exc}'
        self.message.emit(result)


class Window(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowTitle('海岛奇兵 · 声呐自动点击')
        self.resize(960, 790)
        self.task = self.plan = self.picture = None
        self.closing = False
        main = QVBoxLayout(self)
        main.setContentsMargins(18, 16, 18, 16)
        main.setSpacing(10)
        top = QHBoxLayout()
        self.title = QLabel('声呐自动点击')
        self.title.setStyleSheet('font-size: 20px; font-weight: bold')
        top.addWidget(self.title, 1)
        top.addWidget(QLabel('设备地址'))
        self.serial = QLineEdit(ADB_SERIAL)
        self.serial.setMaximumWidth(210)
        self.serial.textChanged.connect(self.reset_preview)
        top.addWidget(self.serial)
        self.refresh = QPushButton('识别并预览')
        self.refresh.clicked.connect(lambda: self.start('preview'))
        top.addWidget(self.refresh)
        main.addLayout(top)
        self.canvas = QLabel()
        self.canvas.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.canvas.setStyleSheet('background: #102732; color: #cce1ed; border-radius: 8px; font-size: 16px')
        self.canvas.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Ignored)
        self.canvas.setMinimumSize(480, 270)
        main.addWidget(self.canvas, 1)
        main.addWidget(QLabel('黄圈标出点击顺序。请确认命中图来自本局，并选中蓝色单发道具。实际点击会消耗道具。'))
        self.logs = QPlainTextEdit()
        self.logs.setReadOnly(True)
        self.logs.setFixedHeight(90)
        self.logs.document().setMaximumBlockCount(200)
        main.addWidget(self.logs)
        buttons = QHBoxLayout()
        self.play = QPushButton('按预览自动点击')
        self.play.setStyleSheet('QPushButton:enabled { background: #006654; color: white; border-radius: 5px }')
        self.play.clicked.connect(lambda: self.start('click'))
        self.watch = QPushButton('等待下一张新图并自动点击')
        self.watch.clicked.connect(lambda: self.start('wait'))
        self.cancel = QPushButton('停止')
        self.cancel.clicked.connect(self.stop)
        self.cancel.setEnabled(False)
        for button in (self.play, self.watch, self.cancel):
            button.setMinimumHeight(38)
            buttons.addWidget(button)
        main.addLayout(buttons)
        self.reset_preview()

    def reset_preview(self):
        self.plan = self.picture = None
        self.play.setEnabled(False)
        self.title.setText('声呐自动点击')
        self.canvas.setText('请在游戏里打开声呐棋盘，点击「识别并预览」')

    def show_plan(self, plan):
        self.plan = plan
        img = plan.preview()
        h, w = img.shape[:2]
        self.picture = QPixmap.fromImage(QImage(img.data, w, h, img.strides[0], QImage.Format.Format_BGR888))
        self.title.setText(f'{plan.hits.level} 号海域  ·  {len(plan.pending)} 个待点格')
        self.draw_preview()

    def draw_preview(self):
        if self.picture:
            self.canvas.setPixmap(self.picture.scaled(self.canvas.size(), Qt.AspectRatioMode.KeepAspectRatio,
                                                      Qt.TransformationMode.SmoothTransformation))

    def resizeEvent(self, event):
        super().resizeEvent(event)
        self.draw_preview()

    def start(self, mode):
        if self.task is not None:
            return
        self.task = Task(self.serial.text().strip(), mode, self.plan)
        self.logs.clear()
        self.reset_preview()
        self.canvas.setText('等待新的命中图…' if mode == 'wait' else '正在读取游戏画面…')
        self.serial.setEnabled(False)
        self.watch.setEnabled(False)
        self.refresh.setEnabled(False)
        self.cancel.setEnabled(True)
        self.task.preview.connect(self.show_plan)
        self.task.message.connect(self.logs.appendPlainText)
        self.task.finished.connect(self.finished)
        self.task.start()

    def stop(self):
        if self.task:
            self.task.stop.set()
            self.cancel.setEnabled(False)
            self.logs.appendPlainText('正在停止…')

    def finished(self):
        task, self.task = self.task, None
        task.deleteLater()
        if not self.plan:
            self.reset_preview()
        elif task.mode == 'preview':
            self.play.setEnabled(bool(self.plan.pending))
        else:
            self.title.setText(f'{self.plan.hits.level} 号海域  ·  本次点击计划')
        self.serial.setEnabled(True)
        self.watch.setEnabled(True)
        self.refresh.setEnabled(True)
        self.cancel.setEnabled(False)
        if self.closing:
            self.close()

    def closeEvent(self, event):
        if self.task:
            self.closing = True
            self.stop()
            event.ignore()
        else:
            event.accept()


if __name__ == '__main__':
    app = QApplication(sys.argv)
    app.setStyle('Fusion')
    window = Window()
    window.show()
    window.start('preview')
    sys.exit(app.exec())
