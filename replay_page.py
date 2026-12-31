"""设备页的独立教学区。定时器改变观察时间，不创建或持有飞控串口。"""
import time
from PySide6.QtCore import Qt, QTimer
from PySide6.QtWidgets import QWidget, QSlider, QCheckBox
from replay import Replay
from widgets import button, card, label, line


class LinkDemo(QWidget):
    def __init__(self):
        super().__init__()
        self.session = None
        self.timer = QTimer(self)
        self.timer.setInterval(50)
        self.timer.timeout.connect(self.tick)
        self.slider = QSlider(Qt.Horizontal)
        self.slider.setRange(0, 30000)
        self.slider.setSingleStep(100)
        self.slider.setPageStep(1000)
        self.slider.sliderPressed.connect(self.pause)
        self.slider.valueChanged.connect(self.render)
        self.play = button('播放报文', self.toggle)
        self.interrupt = QCheckBox('模拟中断 10～14 s')
        self.interrupt.toggled.connect(self.render)
        self.gap = button('跳到超时', self.show_gap)
        self.end = button('看完整统计', self.finish)
        self.status = label('等待播放', 'title')
        self.summary = label()
        self.detail = label('', 'muted')
        self.clock = label('0.00 / 30 s')
        self.clock.setMinimumWidth(100)
        layout = line(card(line(label('离线报文演示', 'title'),
                                label('实采 30 秒   ·   不打开串口   ·   不替换当前记录', 'muted'),
                                None, self.interrupt, self.gap, self.end),
                           line(self.play, self.slider, self.clock),
                           self.status, self.summary, self.detail), vertical=True)
        layout.setContentsMargins(0, 0, 0, 0)
        self.setLayout(layout)
        try:
            self.session = Replay()
        except (OSError, ValueError, TypeError, RuntimeError) as error:
            self.status.setText('演示报文不可用，请检查发布包中的 data/hil-demo.jsonl。')
            self.status.setToolTip(str(error))
            self.setEnabled(False)
            return
        self.render()

    def toggle(self):
        if self.timer.isActive():
            self.pause()
            return
        if self.slider.value() == self.slider.maximum():
            self.slider.setValue(0)
        self.start = time.monotonic()-self.slider.value()/1000
        self.timer.start()
        self.play.setText('暂停回放')

    def tick(self):
        self.slider.setValue(round((time.monotonic()-self.start)*1000))
        if self.slider.value() == self.slider.maximum():
            self.pause()

    def pause(self):
        self.timer.stop()
        self.play.setText('播放报文')

    def show_gap(self):
        self.pause()
        self.interrupt.setChecked(True)
        self.slider.setValue(14000)

    def finish(self):
        self.pause()
        self.slider.setValue(self.slider.maximum())

    def render(self):
        demo = self.session
        demo.seek(self.slider.value()/1000, self.interrupt.isChecked())
        counts = demo.counts
        self.clock.setText(f'{demo.now:.2f} / 30 s')
        self.status.setText('回放状态    '+demo.status)
        self.status.setStyleSheet('color:#b45021' if '过期' in demo.status else 'color:#00776e')
        self.summary.setText(f"心跳  {counts['HEARTBEAT']}      遥控帧  {counts['RC_CHANNELS']}"
                             f"      来源确认后接纳  {demo.accepted}      舵机输出帧  {counts['SERVO_OUTPUT_RAW']}"
                             f"      模拟跳过  {demo.skipped}")
        hb = demo.link.heartbeat
        rc = demo.link.rc
        hb_text = f'{demo.now-hb:.2f} s' if hb is not None else '尚未收到'
        rc_text = f'{demo.now-rc:.2f} s' if rc is not None else '尚未接纳'
        self.detail.setText(f'距上次心跳 {hb_text}（超 3 s 过期）     距上次遥控帧 {rc_text}（超 2 s 过期）')
