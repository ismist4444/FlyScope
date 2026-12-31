from bisect import bisect_left
from html import escape
from plot_math import vertices, axis_ticks
from PySide6.QtCore import Qt, QPointF, QRectF, Signal
from PySide6.QtGui import QColor, QPainter, QPainterPath, QPen, QPixmap
from PySide6.QtWidgets import (QWidget, QLabel, QPushButton, QHBoxLayout, QVBoxLayout, QAbstractSpinBox,
                               QSpinBox, QDoubleSpinBox, QFrame, QComboBox, QSizePolicy,
                               QDialog, QTextEdit, QApplication)

COLORS = ['#008a83', '#df793c', '#5067d7', '#bd5597']
STYLE = """
QWidget { color:#173449; font: 10pt "Microsoft YaHei UI"; }
QMainWindow, QWidget#workspace, QTabWidget::pane { background:#eef3f6; border:none }
QFrame#card, QWidget#bar { background:white; border:1px solid #dce5eb; border-radius:12px }
QFrame#masthead { background:#102e42; border-radius:11px }
QFrame#masthead QLabel { color:#b7d2de }
QFrame#masthead QLabel#brand { color:white; font-size:17pt; font-weight:800 }
QFrame#masthead QLabel#status { color:#abefdf; background:#164954; border-radius:6px; padding:5px 9px }
QFrame#masthead QPushButton { color:#eff9ff; border:1px solid #416074; background:#193b52; padding:5px 11px }
QFrame#masthead QPushButton:hover { background:#2d536b }
QFrame#masthead QPushButton#primary { background:#0c887d; border-color:#0c887d }
QFrame#masthead QPushButton#primary:hover { background:#0a7067 }
QFrame#masthead QPushButton:disabled { color:#7995a5 }
QFrame#masthead QMenu { background:white; border:1px solid #ccd8e0 }
QMenu::item { padding:7px 20px }
QMenu::item:selected { color:#00695e; background:#e2f5f1 }
QPushButton::menu-indicator { image:none }
QLabel#title { font-size:12pt; font-weight:700 }
QLabel#brand { font-size:18pt; font-weight:800; color:#007d77 }
QLabel#muted { color:#587083 }
QLabel#metric { font: bold 16pt "Consolas"; color:#00847b }
QPushButton, QComboBox, QSpinBox, QDoubleSpinBox {
 background:white; border:1px solid #cddae3; border-radius:6px; padding:5px 9px; min-height:20px }
QPushButton:hover { background:#e5f5f3; border-color:#009789 }
QComboBox:focus, QSpinBox:focus, QDoubleSpinBox:focus { border:1px solid #00887c }
QSpinBox:disabled, QDoubleSpinBox:disabled { background:#edf2f4; color:#84939c }
QPushButton:disabled { color:#a0adb4 }
QPushButton#primary { background:#007e77; color:white; border:none; padding:6px 14px }
QPushButton#primary:hover { background:#00665e }
QPushButton:checked { color:#006d66; background:#e2f5f1; border-color:#48b5a8 }
QTabBar::tab { background:transparent; border:none; padding:9px 22px; margin-right:8px; color:#485f72; font-size:10.5pt }
QTabBar::tab:hover { background:#e1eaed }
QTabBar::tab:selected { color:#006e68; border-bottom:3px solid #00877e; font-weight:bold }
QSlider::groove:horizontal { height:5px; background:#d9e5ec; border-radius:2px }
QSlider::sub-page:horizontal { background:#139990 }
QSlider::handle:horizontal { width:13px; margin:-4px 0; border-radius:6px; background:#007e77 }
QToolTip {background:white; color:#173449}
"""


def label(text='', style=''):
    w = QLabel(text)
    w.setTextFormat(Qt.PlainText)
    w.setObjectName(style)
    return w


def button(text, slot, primary=False):
    w = QPushButton(text)
    w.clicked.connect(slot)
    if primary:
        w.setObjectName('primary')
    return w


def spin(lo, hi, decimal=False):
    w = QDoubleSpinBox() if decimal else QSpinBox()
    w.setRange(lo, hi)
    w.setButtonSymbols(QAbstractSpinBox.PlusMinus)
    if decimal:
        w.setSingleStep(.1)
    w.setKeyboardTracking(False)
    return w


def combo(items):
    w = QComboBox()
    w.addItems(items)
    return w


def line(*items, vertical=False):
    box = QVBoxLayout() if vertical else QHBoxLayout()
    box.setSpacing(10)
    for item in items:
        if item is None:
            box.addStretch()
        elif isinstance(item, (QVBoxLayout, QHBoxLayout)):
            box.addLayout(item)
        else:
            box.addWidget(label(item) if isinstance(item, str) else item)
    return box


def card(*items):
    frame = QFrame()
    frame.setObjectName('card')
    layout = line(*items, vertical=True)
    layout.setContentsMargins(16, 11, 16, 11)
    frame.setLayout(layout)
    return frame


class FrameDialog(QDialog):
    """只在点击时创建文字快照。界面负责排版，不再计算控制量。"""
    def __init__(self, parent):
        super().__init__(parent)
        self.setWindowTitle('FlyScope   /   本帧推导')
        self.setStyleSheet('QDialog {background:#eef3f6} QTextEdit {border:0; background:white; font-size:11pt}')
        available = QApplication.primaryScreen().availableGeometry()
        self.resize(min(710, available.width()-48), min(584, available.height()-64))
        self.body = QTextEdit()
        self.body.setReadOnly(True)
        self.body.document().setDocumentMargin(18)
        self.copy_btn = button('复制推导', self.copy)
        self.guide_btn = button('查看说明', self.read)
        self.setLayout(line(self.body, line(self.guide_btn, self.copy_btn, None, button('关闭', self.close, True)),
                            vertical=True))

    def present(self, caption, source, sections, code, chapter):
        self.chapter = chapter
        self.copy_btn.setText('复制推导')
        html = [f'<b style="font-size:15pt">{escape(caption)}</b>',
                f'<p style="color:#526c80">{escape(source)}</p>']
        for title, lines in sections:
            html.append(f'<p style="font-size:12pt;color:#00766e;margin-top:12px"><b>{escape(title)}</b></p>')
            html.extend(f'<p style="margin-top:5px;margin-bottom:0">{escape(s)}</p>' for s in lines)
        html.append(f'<p style="color:#526c80;margin-top:18px">{escape(code)}</p>')
        self.body.setHtml(''.join(html))
        self.open()

    def copy(self):
        QApplication.clipboard().setText(self.body.toPlainText())
        self.copy_btn.setText('已复制')

    def read(self):
        self.parent().open_guide(chapter=self.chapter)


class ChannelButton(QPushButton):
    """轨道表示脉宽在校准区间内的相对位置，仍按实测值显示数字。"""
    def __init__(self, channel, name):
        super().__init__()
        self.caption = f'CH{channel} {name}'
        self.id_text = label(f'CH{channel}', 'muted')
        self.value = label('—')
        self.value.setStyleSheet('font: bold 12pt Consolas; color:#164455')
        row = line(self.id_text, label(name), None, self.value)
        row.setContentsMargins(11, 3, 11, 8)
        self.setLayout(row)
        for child in self.findChildren(QLabel):
            child.setAttribute(Qt.WA_TransparentForMouseEvents)
        self.setCheckable(True)
        self.setMinimumSize(188, 40)
        self.ratio = None

    def set_reading(self, x, low, high):
        self.value.setText(str(x) if x is not None else '—')
        self.ratio = None if x is None else max(0, min(1, (x-low)/(high-low)))
        self.setAccessibleName(f'{self.caption} {x} μs' if x is not None else self.caption+' 无数据')
        self.update()

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        y = self.height()-6
        p.setPen(QPen(QColor('#d6e4e8'), 2))
        p.drawLine(12, y, self.width()-12, y)
        if self.ratio is not None:
            x = 12+(self.width()-24)*self.ratio
            p.setPen(QPen(QColor('#00897e' if self.isChecked() else '#7596aa'), 3, Qt.SolidLine, Qt.RoundCap))
            p.drawLine(QPointF(x-2, y), QPointF(x+2, y))


class PulseButton(QPushButton):
    """监测页紧凑通道卡。仅将进度条限制到轨道内，原值照常显示。"""
    def __init__(self, caption):
        super().__init__()
        self.caption = caption
        self.ratio = None
        self.setCheckable(True)
        self.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Fixed)
        self.setFixedHeight(self.fontMetrics().height()*2+23)
        self.setStyleSheet('QPushButton {padding: 3px 1px 12px; border-radius:7px;}')

    def reading(self, value, low, high, quality):
        self.ratio = None if value is None else max(0, min(1, (value-low)/(high-low)))
        self.setText(f"{self.caption}\n{value if value is not None else '—'}")
        self.setToolTip(f'{self.caption}　{low:g}～{high:g} μs　{quality}。进度条表示脉宽位置，点击查看波形。')
        self.update()

    def paintEvent(self, event):
        super().paintEvent(event)
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        track = QRectF(10, self.height()-10, max(1,self.width()-20), 4)
        p.setPen(Qt.NoPen)
        p.setBrush(QColor('#dce6ea'))
        p.drawRoundedRect(track, 2, 2)
        if self.ratio is not None:
            track.setWidth(track.width()*self.ratio)
            p.setBrush(QColor('#007e77' if self.isChecked() else '#36a89f'))
            p.drawRoundedRect(track, 2, 2)
            p.drawEllipse(QPointF(track.right(),track.center().y()), 3, 3)
        p.end()


class Plot(QWidget):
    selected = Signal(int)

    def __init__(self):
        super().__init__()
        self.setMinimumSize(370, 165)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)
        self.series = []
        self.x = []
        self.cursor = None
        self.background = None
        self.bounds = None
        self.window_range = None
        self.wrap_angles = False

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.pick(event.position().x())

    def mouseMoveEvent(self, event):
        if event.buttons() & Qt.LeftButton:
            self.pick(event.position().x())

    def pick(self, pixel):
        if not len(self.x):
            return
        ratio = max(0, min(1, (pixel-63)/(self.width()-91)))
        target = self.x[0]+ratio*(self.x[-1]-self.x[0])
        i = min(bisect_left(self.x, target), len(self.x)-1)
        if i > 0 and target-self.x[i-1] < self.x[i]-target:
            i -= 1
        self.selected.emit(i)

    def show_data(self, x, series, unit, cursor=None, window_range=None, *, wrap_angles=False):
        self.wrap_angles = wrap_angles
        self.x, self.series, self.unit, self.cursor = x, series, unit, cursor
        self.window_range = window_range
        self.background = None
        self.bounds = None
        self.update()

    def paintEvent(self, event):
        # 固定曲线只绘一次。回放每帧重用这张图，单独移动标记。
        dpr = self.devicePixelRatioF()
        key = (self.width(), self.height(), dpr)
        if self.background is None or self.size_key != key:
            self.size_key = key
            self.background = QPixmap(self.size()*dpr)
            self.background.setDevicePixelRatio(dpr)
            self.background.fill(Qt.transparent)
            canvas = QPainter(self.background)
            self.draw_curves(canvas)
            canvas.end()
        p = QPainter(self)
        p.drawPixmap(0, 0, self.background)
        if self.cursor is None or self.bounds is None or not 0 <= self.cursor < len(self.x):
            return
        i = self.cursor
        lo, hi = self.bounds
        x = 63+(self.width()-91)*(self.x[i]-self.x[0])/(self.x[-1]-self.x[0] or 1)
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QPen(QColor('#345771'), 1, Qt.DashLine))
        p.drawLine(QPointF(x, 34), QPointF(x, self.height()-35))
        for j, (_, ys) in enumerate(self.series):
            if ys[i] is not None:
                y = 34+(self.height()-69)*(hi-ys[i])/(hi-lo)
                p.setPen(QPen(QColor('white'), 1.5))
                p.setBrush(QColor(COLORS[j]))
                p.drawEllipse(QPointF(x, y), 4.5, 4.5)

    def draw_curves(self, p):
        p.setRenderHint(QPainter.Antialiasing)
        p.setPen(QColor('#61778a'))
        vals = [v for _, ys in self.series for v in ys if v is not None]
        if not vals:
            p.drawText(self.rect(), Qt.AlignCenter, '等待有效样本')
            return
        x0, x1 = self.x[0], self.x[-1]
        lo, hi = min(vals), max(vals)
        whole_us = self.unit == 'μs' and lo >= 0
        if whole_us:
            pad = max(2, round((hi-lo)*.09))
            lo, hi = max(0, lo-pad), hi+pad
        else:
            pad = max(.1, (hi-lo)*.09)
            lo, hi = lo-pad, hi+pad
        self.bounds = lo, hi
        w, h = self.width()-91, self.height()-69

        def px(x):
            return 63 + w*(x-x0)/(x1-x0 or 1)

        def py(y):
            return 34 + h*(hi-y)/(hi-lo)

        p.drawText(4, 16, self.unit)
        if self.window_range is not None:
            start, end = self.window_range
            left, right = px(self.x[start]), px(self.x[end])
            p.fillRect(QRectF(left, 34, max(2, right-left), h), QColor('#e6f6f1'))
            p.setPen(QColor('#277666'))
            p.drawText(QRectF(w-72, 0, 135, 24), Qt.AlignRight, '▧  静置窗口')
        align = Qt.AlignCenter
        for y_value, text in axis_ticks(lo, hi, frames=whole_us):
            y = py(y_value)
            p.setPen(QColor('#e3ebef'))
            p.drawLine(QPointF(63, y), QPointF(w+63, y))
            p.setPen(QColor('#587083'))
            p.drawText(QRectF(0, y-11, 58, 22), align, text)
        for x_value, text in axis_ticks(x0, x1, isinstance(self.x, range)):
            p.drawText(QRectF(px(x_value)-32, h+40, 64, 22), align, text)
        left = 110
        for i, (name, ys) in enumerate(self.series):
            color = QColor(COLORS[i])
            p.setPen(color)
            p.drawText(left, 16, '━  '+name)
            left += 54+p.fontMetrics().horizontalAdvance(name)
            path = QPainterPath()
            for j, action in vertices(self.x, ys, w, self.wrap_angles):
                x, y = self.x[j], ys[j]
                if action == 'dot':
                    p.save()
                    p.setBrush(color)
                    p.drawEllipse(QPointF(px(x), py(y)), 2.5, 2.5)
                    p.restore()
                elif action == 'move':
                    path.moveTo(px(x), py(y))
                else:
                    path.lineTo(px(x), py(y))
            pen = QPen(color, 2 if i < 2 else 1.5, Qt.SolidLine if i < 2 else Qt.DashLine)
            if len(ys) > 4*w:
                # 密集的锯齿路径使用单像素画笔，避免为每个折角计算宽描边。
                pen.setWidth(0)
            p.setPen(pen)
            p.drawPath(path)
