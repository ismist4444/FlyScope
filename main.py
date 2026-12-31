"""FlyScope 桌面入口。数据留在主线程，串口线程仅发送消息。"""
import json
import sys
import time
from bisect import bisect_right
from pathlib import Path
from flyscope_version import VERSION
from statistics import median
from serial.tools import list_ports
from PySide6.QtCore import Qt, QTimer, QSignalBlocker
from PySide6.QtGui import QShortcut, QIcon
from PySide6.QtWidgets import QDialog, QTextBrowser
from PySide6.QtWidgets import (QApplication, QMainWindow, QTabWidget, QSlider, QCheckBox,
                               QFileDialog, QMessageBox, QWidget, QPlainTextEdit, QSizePolicy)
import records
from timing import gap_indices
from control import explain_step
from analysis_rc import (NAMES, calibration, normalized, diagnose, trial_calibration, command_series,
                         exp4_enabled, explain_input)
from lab import Lab
from fault_page import FaultPage
from review_page import ReviewPage
from replay_page import LinkDemo
from replay import gap_record, board_record, import_capture
from monitor_page import MonitorPage
from monitor_demo import sensor_example
from PySide6.QtWidgets import QMenu, QPushButton, QScrollArea, QFrame
from link import Reader
from rgb_bridge import RGBReader, course_port
from widgets import STYLE, Plot, ChannelButton, FrameDialog, button, label, line, card, spin, combo

GUIDE = Path(__file__).resolve().parent / 'docs' / 'UserGuide.md'


class Pages(QTabWidget):
    def minimumSizeHint(self):
        size=super().minimumSizeHint()
        page=self.currentWidget()
        if page:
            size.setWidth(max(820,page.minimumSizeHint().width()+6))
            size.setHeight(max(455,page.minimumSizeHint().height()+self.tabBar().sizeHint().height()+6))
        return size


class Window(QMainWindow):
    def __init__(self):
        super().__init__()
        self.setWindowTitle(f'FlyScope {VERSION}   /   Pixhawk PID 调试与诊断')
        self.setWindowIcon(QIcon(str(records.DATA/'FlyScope.ico')))
        available = QApplication.primaryScreen().availableGeometry()
        self.resize(min(1200, available.width()-24), min(800, available.height()-55))
        self.worker = None
        self.previous = None
        self.dirty = self.pending = False
        self.timer = QTimer(self)
        self.timer.timeout.connect(self.tick)
        self.timer.start(50)
        self.next_refresh = 0
        self.playing = False
        self.banner = label('', 'status')
        self.source = label('', 'muted')
        self.source.setSizePolicy(QSizePolicy.Ignored, QSizePolicy.Preferred)
        self.sample = QPushButton('实验样本  ▾')
        menu = QMenu(self.sample)
        for index, title in enumerate(records.SAMPLES):
            menu.addAction(title).triggered.connect(lambda checked, i=index: self.load_sample(i))
        self.gap_sample = menu.addAction('模拟 · 实采报文断流')
        self.gap_sample.triggered.connect(self.load_gap)
        self.tilt_sample = menu.addAction('实板 · ArduCopter 手动倾斜')
        self.tilt_sample.triggered.connect(lambda: self.load_monitor('tilt'))
        menu.addAction('实板 · 姿态突变复查', lambda: self.load_monitor('jump'))
        menu.addAction('实板 · 倾斜与磁场', lambda: self.load_monitor('mag'))
        self.rgb_sample=menu.addAction('实板 · 姿态与 RGB 联动')
        self.rgb_sample.triggered.connect(lambda: self.load_monitor('rgb'))
        self.sample.setMenu(menu)
        self.open_btn = button('打开记录', self.open_file)
        self.save_btn = button('另存实验', self.save_file, True)
        self.help_btn = button('使用手册', self.open_guide)
        self.help_btn.setToolTip('F1 · 打开当前实验的离线说明')
        self.help_key = QShortcut(Qt.Key_F1, self)
        self.help_key.activated.connect(self.open_guide)
        logo = label()
        logo.setPixmap(self.windowIcon().pixmap(34, 34))
        self.access = label('PIXHAWK   /   只读诊断','muted')
        self.tools=QPushButton('辅助工具  ▾')
        extras=QMenu(self.tools)
        self.tools.setMenu(extras)
        extras.addAction('使用手册    F1',lambda:self.open_guide())
        head = line(logo, label('FlyScope  PID', 'brand'), self.access,
                    self.source, self.banner, self.tools, self.sample, self.open_btn, self.save_btn)
        head.setStretch(3, 1)
        masthead = card(head)
        masthead.setObjectName('masthead')
        self.tabs = tabs = Pages()
        self.steps = FrameDialog(self)
        self.lab = Lab()
        self.lab.explain_btn.clicked.connect(self.explain_model_frame)
        self.fault = FaultPage()
        self.fault.review.connect(self.review_fault)
        self.review = ReviewPage()
        self.review.requested.connect(self.show_channel)
        self.rc=self.rc_page()
        tabs.addTab(self.rc, '遥控输入')
        tabs.addTab(self.fault, '故障注入')
        tabs.addTab(self.lab, '俯仰闭环实验')
        tabs.addTab(self.review, '实验复查')
        self.device = self.device_page()
        self.gap_sample.setEnabled(self.demo_link.session is not None)
        tabs.addTab(self.device, '设备与记录')
        self.monitor = MonitorPage()
        self.monitor.rgb_stop.clicked.connect(self.stop_rgb)
        self.monitor.requested.connect(self.load_monitor)
        self.monitor.measured.setEnabled(self.demo_link.session is not None)
        tabs.addTab(self.monitor, '飞控监测')
        from tracking import Tracking
        self.tracking = Tracking(self.monitor)
        tabs.addTab(self.tracking, '实时 PID 对照')
        from duel_page import DuelPage
        from mag_page import MagPage
        self.duel=DuelPage(self.monitor)
        self.mag=MagPage(self.monitor)
        tabs.addTab(self.duel,'抗扰与 A/B')
        tabs.addTab(self.mag,'磁场拟合')
        from board_pid_page import BoardPID
        self.board_pid=BoardPID(self)
        tabs.addTab(self.board_pid,'飞控 PID 参数')
        self.board_pid.busy.connect(self.pid_busy)
        tabs.tabBar().setStyleSheet('QTabBar::tab {padding:9px 9px; margin-right:3px}')
        from pid_summary import Summary
        self.summary=Summary(self)
        tabs.addTab(self.summary,'历史与报告')
        for i,(page,name) in enumerate([(self.device,'设备总览'),(self.board_pid,'飞控 PID 参数'),
                (self.monitor,'姿态监测'),(self.rc,'遥控输入'),(self.tracking,'实时 PID 对照'),
                (self.lab,'俯仰闭环'),(self.duel,'抗扰 A/B'),(self.mag,'磁场拟合'),(self.summary,'历史与报告')]):
            tabs.tabBar().moveTab(tabs.indexOf(page),i)
            tabs.setTabText(i,name)
        tabs.setCurrentWidget(self.device)
        self.auxiliary=(self.fault,self.review)
        for page in self.auxiliary:
            idx=tabs.indexOf(page)
            tabs.setTabVisible(idx,False)
            extras.addAction(tabs.tabText(idx),lambda checked=False,p=page:self.show_aux(p))
        extras.addSeparator()
        self.rgb_action=extras.addAction('RGB 联动',lambda:self.rgb_btn.click())
        self.demo_action=extras.addAction('显示通信断流实验')
        self.demo_action.setCheckable(True)
        self.demo_action.toggled.connect(self.show_link)
        self.rgb_btn.hide()
        self.rgb_help.hide()
        self.demo_link.hide()
        self.board_pid.busy.connect(self.update_overview)
        self.ports.currentIndexChanged.connect(self.update_overview)
        tabs.currentChanged.connect(self.page_changed)
        root = QWidget()
        root.setObjectName('workspace')
        root.setLayout(line(masthead, tabs, vertical=True))
        scroller = QScrollArea()
        scroller.setWidgetResizable(True)
        scroller.setFrameShape(QFrame.NoFrame)
        scroller.setWidget(root)
        self.setCentralWidget(scroller)
        self.install(records.example())

    def show_link(self,visible):
        self.demo_link.setVisible(visible)
        if visible:
            self.tabs.setCurrentWidget(self.device)

    def show_aux(self,page):
        if page is self.review and self.worker:
            QMessageBox.information(self,'实验复查','请先停止采集。')
            return
        self.tabs.setTabVisible(self.tabs.indexOf(page),True)
        self.tabs.setCurrentWidget(page)

    def read_pid(self):
        self.tabs.setCurrentWidget(self.board_pid)
        self.board_pid.read.click()

    def update_overview(self,*args):
        from pid_summary import telemetry
        q=self.board_pid
        status,counts=telemetry(self.rec)
        for widget,(_,v) in zip(self.metrics,counts):
            widget.setText(f'{v:,}')
        self.stream_title.setText(('采集中' if self.worker else '离线记录')+'   /   '+self.rec['source'])
        self.hb_text.setText('末帧心跳　'+status)
        self.read_pid_btn.setEnabled(q.read.isEnabled())
        self.rgb_action.setEnabled(self.rgb_btn.isEnabled())
        self.summary.export.setEnabled(not self.worker and not q.job)
        if q.job:
            self.ident.setText('正在核对飞控身份与参数…')
        elif getattr(q,'last_read',None):
            self.ident.setText(q.last_read)
        else:
            self.ident.setText('尚未读取实板　 ·　选择串口后读取 PID，或开始采集传感器数据')
        if self.tabs.currentWidget()==self.summary and not q.job and not self.worker:
            self.summary.update_rows()

    def open_startup(self):
        """首次显示已录制的 HIL 报文，启动软件不会尝试连接。"""
        if self.demo_link.session is not None:
            self.load_monitor('board')

    def open_guide(self, *, chapter=None):
        """始终使用随本版本发布的手册，不从导入的记录中接受路径。"""
        try:
            guide = GUIDE.read_text(encoding='utf8')
        except OSError as exc:
            QMessageBox.warning(self, '打开手册失败', str(exc))
            return
        topics = {self.duel:'抗扰 A/B', self.lab:'俯仰闭环', self.tracking:'实时 PID 对照',
                  self.fault:'故障注入', self.review:'实验复查', self.board_pid:'飞控 PID 参数',
                  self.monitor:'姿态监测', self.mag:'磁场拟合', self.device:'设备总览',
                  self.summary:'历史与报告'}
        default = '通信断流' if gap_indices(self.rec['times']) else '遥控输入'
        topic = {25:'遥控输入',26:'俯仰闭环'}.get(chapter,topics.get(self.tabs.currentWidget(),default))
        if not hasattr(self,'guide_window'):
            self.guide_window = QDialog(self)
            self.guide_window.resize(700,560)
            self.guide_body = QTextBrowser()
            self.guide_body.setOpenLinks(False)
            self.guide_body.document().setDocumentMargin(20)
            self.guide_window.setLayout(line(self.guide_body,vertical=True))
        self.guide_window.setWindowTitle('FlyScope  /  '+topic)
        self.guide_body.setMarkdown(guide)
        cursor=self.guide_body.document().find(topic)
        if not cursor.isNull():
            self.guide_body.setTextCursor(cursor)
        self.guide_window.show()
        self.guide_window.raise_()

    def rc_page(self):
        self.channels = []
        for ch, name in enumerate(NAMES, 1):
            b = ChannelButton(ch, name)
            b.clicked.connect(lambda checked, n=ch: self.choose(n))
            self.channels.append(b)
        side = card(line(label('通道监测', 'title'), None, label('PWM  /  μs', 'muted')),
                    *self.channels, None, button('样本校准后中位 / DZ', self.after))
        side.layout().setSpacing(7)
        self.plot = Plot()
        self.title = label('', 'title')
        self.value = label('', 'metric')
        self.stats = label('', 'muted')
        self.slider = QSlider(Qt.Horizontal)
        self.plot.selected.connect(self.seek)
        self.slider.sliderPressed.connect(self.stop_play)
        self.slider.valueChanged.connect(self.frame)
        self.position = label()
        self.play = button('播放', self.toggle)
        self.speed = combo(['0.5×', '1×', '2×', '4×'])
        self.speed.setCurrentIndex(1)
        self.axis = label('', 'muted')
        self.zoom = button('放大静置段', self.refresh)
        self.zoom.setCheckable(True)
        self.display = combo(['原始波形', '指令对照'])
        self.display.currentIndexChanged.connect(self.refresh)
        chart = card(line(self.title, self.value, None, self.stats, self.display, self.zoom), self.plot,
                     line(self.play, self.speed, self.slider, self.position, self.axis))
        self.rest, self.noise = spin(0, 500000), spin(1, 100)
        self.begin = spin(1, 500000)
        self.begin.setToolTip('静置段从哪一帧开始，帧号从 1 开始')
        self.rest.setToolTip('静置段点数。填 0 跳过静置诊断，至少 10 点才能判断。')
        self.start_here = button('取游标', lambda: self.begin.setValue(self.slider.value()+1))
        self.start_here.setToolTip('用当前帧作为静置窗口的第一帧')
        self.swept = QCheckBox('已扫全行程')
        self.trim, self.dz = spin(500, 2500), spin(0, 400)
        self.notes = label()
        self.notes.setWordWrap(True)
        self.notes.setMinimumHeight(74)
        self.trial = label()
        self.trial.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.trial.setWordWrap(True)
        self.base = label('', 'muted')
        self.revert = button('恢复原值', self.reset_trial)
        self.explain_btn = button('本帧推导', self.explain_input_frame)
        diag = card(line(label('静置窗口', 'title'), self.begin, self.start_here, '点数', self.rest,
                         None, '抖动阈值 μs', self.noise, self.swept), self.notes,
                    line('本地试算', '中位', self.trim, '死区', self.dz, self.revert, None, self.base),
                    line(self.trial, self.explain_btn))
        for box in (self.begin, self.rest, self.noise):
            box.valueChanged.connect(self.refresh)
        for box in (self.trim, self.dz):
            box.valueChanged.connect(self.change_trial)
        self.swept.toggled.connect(self.set_sweep)
        page = QWidget()
        layout = line(side, line(chart, diag, vertical=True))
        layout.setStretch(1, 1)
        page.setLayout(layout)
        return page

    def device_page(self):
        self.ports = combo([])
        self.ports.setMaximumWidth(430)
        self.rate = combo(['115200', '57600', '921600', '230400'])
        self.scan = button('刷新端口', self.scan_ports)
        self.apm_usb = QCheckBox('ArduPilot USB 临时订阅')
        self.apm_usb.setToolTip('仅限直连 ArduPilot USB 的 SR0 端口。查询原始频率，只开启频率为零的组，停止时关闭。')
        self.connect_btn = button('开始采集', self.connect_device, True)
        self.rgb_btn = button('启动 RGB 联动',self.start_rgb)
        self.rgb_btn.setToolTip('只匹配 FLYSCOPE_RGB_SERIAL 指定的台架，临时启用灯控。')
        self.state = label('离线浏览', 'title')
        self.log = QPlainTextEdit()
        self.log.setReadOnly(True)
        self.log.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Ignored)
        self.log.setMinimumHeight(60)
        self.log.setPlaceholderText('当前记录没有通信事件。')
        self.details = label()
        self.details.setWordWrap(True)
        self.scan_ports()
        self.demo_link = LinkDemo()
        page = QWidget()
        self.read_pid_btn=button('读取飞控 PID',self.read_pid,True)
        self.ident=label('','muted')
        self.ident.setWordWrap(True)
        self.stream_title=label('','title')
        self.stream_title.setWordWrap(True)
        self.hb_text=label('','muted')
        self.rgb_help=label('仅课程空架 · 临时接管灯光','muted')
        self.metrics=[label('0','metric') for _ in range(5)]
        counters=line(*(card(label(name+'  /  帧','muted'),n) for name,n in zip(
            ('遥控输入','姿态','惯性测量','磁场','PWM 输出'),self.metrics)))
        for i in range(5):
            counters.setStretch(i,1)
        page.setLayout(line(card(line(label('Pixhawk  /  MAVLink', 'title'),None,
            label('参数读取与连续采集分开使用','muted')),
            line(self.ports, self.scan, '波特率', self.rate, None, self.connect_btn,self.read_pid_btn),
            line(self.apm_usb, label('旧版 ArduCopter 直连 USB 时勾选，停止采集后再拔线。', 'muted'), None),
            line(self.rgb_btn,self.rgb_help,None),self.ident),
            card(line(self.stream_title,self.hb_text),self.details,counters,
                 line(button('查看姿态',lambda:self.tabs.setCurrentWidget(self.monitor)),
                      button('对照 PID',lambda:self.tabs.setCurrentWidget(self.tracking)),
                      button('抗扰 A/B',lambda:self.tabs.setCurrentWidget(self.duel)),
                      None,button('查看历史与报告',lambda:self.tabs.setCurrentWidget(self.summary)))),
            card(line(label('通信事件', 'title'), None,self.state), self.log),
            self.demo_link, vertical=True))
        page.layout().setStretch(2,1)
        page.layout().itemAt(2).widget().layout().setStretch(1,1)
        return page

    def scan_ports(self):
        previous = self.ports.currentData()
        self.ports.clear()
        candidates = []
        for port in list_ports.comports():
            self.ports.addItem(port.description+'  /  '+port.device, port.device)
            if (port.vid, port.pid) == (0x26AC, 0x0011):
                candidates.append(port.device)
        # 只预选已验证过的设备类型，不在刷新时打开任何串口。
        selected = self.ports.findData(previous) if previous else -1
        if selected == -1 and len(candidates) == 1:
            selected = self.ports.findData(candidates[0])
        self.ports.setPlaceholderText('选择飞控串口' if self.ports.count() else '未发现串口')
        self.ports.setCurrentIndex(selected)

    def install(self, rec):
        self.rec = rec
        self.monitor.install(rec)
        self.dirty = False
        self.zoom.setChecked(rec['config'].get('zoom', False))
        with QSignalBlocker(self.display):
            self.display.setCurrentIndex(rec['config'].get('display', 0))
        self.stop_play()
        self.sweeps = set(rec['config'].get('swept_channels', []))
        self.ch = rec['config']['channel']
        c = rec['config']
        self.trials = dict(c.get('trials', {}))
        if rec['rows']:
            # 兼容早期记录中只保存了当前一路的试算值。
            self.trials[str(self.ch)] = [c['trim'], c['dz']]
        with QSignalBlocker(self.rest), QSignalBlocker(self.noise), QSignalBlocker(self.begin):
            self.rest.setValue(c['rest'])
            self.begin.setValue(c.get('rest_start', 0)+1)
            self.noise.setValue(c['noise'])
        if c['swept']:
            self.sweeps.add(self.ch)
        self.lab.restore(c)
        self.choose(self.ch)
        self.banner.setText('离线')
        self.state.setText('离线浏览')
        self.log.setPlainText('\n'.join(rec['events']))
        self.slider.setValue(min(rec.get('cursor', 0), self.slider.maximum()))

    def set_sweep(self, checked):
        if checked:
            self.sweeps.add(self.ch)
        else:
            self.sweeps.discard(self.ch)
        self.refresh()

    def choose(self, ch):
        self.ch = ch
        with QSignalBlocker(self.swept):
            self.swept.setChecked(ch in self.sweeps)
        for i, b in enumerate(self.channels, 1):
            b.setChecked(i == ch)
        self.trim.setEnabled(ch != 3)
        self.dz.setEnabled(ch != 5)
        self.show_trial()
        self.refresh()

    def show_trial(self):
        cal, _ = calibration(self.rec['params'], self.ch)
        trim, dz = self.trials.get(str(self.ch), [round(cal[1]), round(cal[3])])
        with QSignalBlocker(self.trim), QSignalBlocker(self.dz):
            self.trim.setValue(trim)
            self.dz.setValue(dz)

    def change_trial(self):
        self.trials[str(self.ch)] = [self.trim.value(), self.dz.value()]
        if self.display.currentIndex():
            self.refresh()
        else:
            self.frame()

    def reset_trial(self):
        self.trials.pop(str(self.ch), None)
        self.show_trial()
        self.refresh()

    def after(self):
        params = json.loads((records.DATA/'after.json').read_text())
        cal, _ = calibration(params, self.ch)
        self.trim.setValue(round(cal[1]))
        self.dz.setValue(round(cal[3]))

    def refresh(self):
        rows, times = self.rec['rows'], self.rec['times']
        telemetry_count = sum(map(len, self.rec.get('streams', {}).values()))
        counts = f'RC {len(rows):,} 帧' + (f' · 遥测 {telemetry_count:,} 帧' if telemetry_count else '')
        n = len(rows)
        if self.tabs.currentWidget()==self.device:
            self.source.setText('    设备与采集')
        elif self.tabs.currentWidget()==self.summary:
            self.source.setText('    历史与报告')
        elif self.tabs.currentWidget() == self.board_pid:
            self.source.setText('    实板增益   /   独立于教学模型')
        elif self.tabs.currentWidget() == self.lab:
            self.source.setText('    本地仿真   /   单轴俯仰模型')
        elif self.tabs.currentWidget() == self.monitor:
            self.source.setText(f"    {self.rec['source']}"+('   /   采集中' if self.worker else '   /   离线'))
        elif self.tabs.currentWidget() != self.fault:
            self.source.setText(f"    {self.rec['source']}   ·   {counts}"+('   /   采集中' if self.worker else ''))
        if not self.worker:
            self.source.setToolTip(self.source.text())
        self.details.setText(f"记录创建于 {self.rec['created'][:19].replace('T',' ')}   ·   {counts}   ·   RC 参数 {len(self.rec['params'])} / 40")
        if self.tabs.currentWidget()==self.device:
            self.update_overview()
        self.title.setText(f'CH{self.ch}   {NAMES[self.ch-1]}')
        self.axis.setText('样本序号' if times is None else '接收时间 s')
        start = self.begin.value()-1
        stop = start+self.rest.value()
        can_zoom = not self.worker and 10 <= self.rest.value() and stop <= n
        self.zoom.setEnabled(can_zoom)
        if not can_zoom:
            self.zoom.setChecked(False)
        zoomed = self.zoom.isChecked()
        self.zoom.setText('返回全段' if zoomed else '放大静置段')
        with QSignalBlocker(self.slider):
            self.slider.setRange(start if zoomed else 0, stop-1 if zoomed else max(n-1, 0))
        if self.worker:
            self.slider.setValue(max(n-1, 0))
        self.play.setEnabled(n > 1 and not self.worker)
        self.save_btn.setEnabled(bool(n or records.has_telemetry(self.rec)) and not self.worker)
        self.cal, quality = calibration(self.rec['params'], self.ch)
        self.base.setText(f'原中位 {self.cal[1]:g}   /   DZ {self.cal[3]:g}   ·   {quality}')
        ys = [row[self.ch-1] for row in rows]
        xs = [x for x in ys if x is not None]
        self.stats.setText(f'全段 {min(xs)}～{max(xs)}  ·  中值 {median(xs):g}' if xs else '')
        notes = diagnose(ys, self.ch, self.cal, self.rest.value(), self.swept.isChecked(),
                         self.noise.value(), start=self.begin.value()-1, gaps=gap_indices(times))
        self.notes.setText('\n'.join(notes))
        axis = range(1,n+1) if times is None else times
        highlight = (start, stop-1) if can_zoom and not zoomed else None
        if zoomed:
            axis, ys = axis[start:stop], ys[start:stop]
        if self.display.currentIndex():
            trial = trial_calibration(self.ch, self.cal, self.trim.value(), self.dz.value())
            curves = command_series(ys, self.ch, self.cal, trial)
            self.plot.show_data(axis, curves, '指令', window_range=highlight)
        else:
            self.plot.show_data(axis, [('静置段 PWM' if zoomed else '原始 PWM', ys)], 'μs',
                                window_range=highlight)
        self.frame()

    def frame(self):
        rows = self.rec['rows']
        i = min(self.slider.value(), len(rows)-1)
        row = rows[i] if rows else [None]*8
        self.explain_btn.setEnabled(bool(rows) and not self.worker)
        for j, b in enumerate(self.channels):
            cal, _ = calibration(self.rec['params'], j+1)
            b.set_reading(row[j], cal[0], cal[2])
        ts = self.rec['times']
        clock = f'    {ts[i]:.2f} s' if ts else ''
        self.position.setText(f'{i+1} / {len(rows)}{clock}' if rows else '未收到 RC')
        self.plot.cursor = i-self.slider.minimum() if rows else None
        self.plot.update()
        x = row[self.ch-1]
        self.value.setText(f'{x} μs' if x else '—')
        if not x:
            self.trial.setText('无有效采样')
            return
        cal, _ = calibration(self.rec['params'], self.ch)
        low, mid, high, dz, rev = cal
        trial = trial_calibration(self.ch, cal, self.trim.value(), self.dz.value())
        if trial is None:
            self.trial.setText('试算参数越界，请检查中位与死区')
            return
        a, b = normalized(x, self.ch, cal), normalized(x, self.ch, trial)
        if self.ch == 5:
            state = '启用' if exp4_enabled(x) else '未启用'
            self.trial.setText(f'原档位 {a:g}    →    试算 {b:g}      Exp4 原始门限 ≥ 1500 μs    ·    {state}')
        else:
            self.trial.setText(f'当前指令    {a:+.4f}    →    试算 {b:+.4f}        校准范围 {low:g} ～ {high:g} μs     方向 {rev:+g}')

    def explain_input_frame(self):
        self.stop_play()
        i = self.slider.value()
        x = self.rec['rows'][i][self.ch-1]
        cal, quality = calibration(self.rec['params'], self.ch)
        trial = trial_calibration(self.ch, cal, self.trim.value(), self.dz.value())
        pulse = '缺值' if x is None else f'{x} μs'
        self.steps.present(f'CH{self.ch} {NAMES[self.ch-1]}　/　第 {i+1} 帧　/　{pulse}',
                           f"{self.rec['source']}　·　{quality}　·　仅本地计算",
                           explain_input(x, self.ch, cal, trial), 'analysis_rc.normalized', 25)

    def explain_model_frame(self):
        lab = self.lab
        i = lab.cursor.value()
        group = '清零' if lab.view.currentIndex() == 3 else lab.name
        condition = (f'历史倾角 {lab.tilt.value():g}° 保持 {lab.hold.value():.2f} s 后扶正'
                     if lab.recovery else '0.50 s 时目标从 0° 变为 10°')
        self.steps.present(f"单轴教学模型　/　{group}组　/　{lab.current['t'][i]:.2f} s",
                           f'{condition}　·　100 Hz　·　显示值经过舍入　·　不发送到飞控',
                           explain_step(lab.current, i, lab.config()['gains']),
                           'control.PID.update  →  control.simulate', 26)

    def seek(self, index):
        if not self.worker:
            self.stop_play()
            self.slider.setValue(index+self.slider.minimum())
            self.slider.setFocus()

    def stop_play(self):
        self.playing = False
        self.play.setText('播放')

    def toggle(self):
        if self.playing:
            self.stop_play()
            return
        if self.slider.value() == self.slider.maximum():
            self.slider.setValue(self.slider.minimum())
        self.last = time.monotonic()
        self.fraction = 0
        self.playing = True
        self.play.setText('暂停')

    def tick(self):
        if self.pending and time.monotonic() >= self.next_refresh:
            self.next_refresh = time.monotonic() + .2
            self.pending = False
            self.refresh()
        if self.playing:
            now = time.monotonic()
            step = (now-self.last)*float(self.speed.currentText()[:-1])
            self.last = now
            i = self.slider.value()
            ts = self.rec['times']
            if ts is None:
                total = self.fraction+step*30
                j = i+int(total)
                self.fraction = total-int(total)
            else:
                target = ts[i]+self.fraction+step
                j = bisect_right(ts, target)-1
                self.fraction = target-ts[j]
            self.slider.setValue(j)
            if j >= self.slider.maximum():
                self.stop_play()

    def allow_replace(self):
        return not self.dirty or QMessageBox.question(self, '未保存采集', '放弃尚未保存的采集数据？') == QMessageBox.Yes

    def demo(self):
        self.load_sample(0)

    def page_changed(self):
        self.tabs.updateGeometry()
        for page in self.auxiliary:
            if self.tabs.currentWidget()!=page:
                self.tabs.setTabVisible(self.tabs.indexOf(page),False)
        if self.tabs.currentWidget()==self.summary:
            self.summary.update_rows()
        params=self.tabs.currentWidget() == self.board_pid
        self.banner.setVisible(not params or bool(self.worker))
        if not self.worker and not self.board_pid.job:
            self.access.setText('PIXHAWK   /   参数管理' if params else 'PIXHAWK   /   只读诊断')
        testing = self.tabs.currentWidget() == self.fault
        self.stop_play()
        self.monitor.pause()
        self.demo_link.pause()
        self.save_btn.setVisible(not testing and not params and self.tabs.currentWidget()!=self.summary)
        if testing:
            self.source.setText('    独立实验   /   内置样本副本')
        else:
            self.refresh()
        if self.tabs.currentWidget() == self.review:
            self.review.show_record(self.snapshot())

    def pid_busy(self,active):
        for widget in (self.ports,self.rate,self.scan,self.connect_btn,self.rgb_btn):
            widget.setEnabled(not active)
        self.access.setText('PIXHAWK   /   参数通信' if active else
                            'PIXHAWK   /   参数管理' if self.tabs.currentWidget()==self.board_pid else
                            'PIXHAWK   /   只读诊断')

    def show_channel(self, ch):
        self.choose(ch)
        self.tabs.setCurrentWidget(self.rc)

    def review_fault(self, rec):
        if not self.worker and self.allow_replace():
            self.install(rec)
            self.tabs.setCurrentWidget(self.rc)

    def load_sample(self, index):
        if self.allow_replace():
            self.install(records.sample(index))
            self.tabs.setCurrentWidget(self.rc)

    def load_gap(self):
        if not self.allow_replace():
            return
        try:
            rec = gap_record()
        except (OSError, ValueError, TypeError, RuntimeError) as error:
            QMessageBox.warning(self, '演示报文不可用', str(error))
            return
        self.install(rec)
        self.tabs.setCurrentWidget(self.rc)

    def load_monitor(self, sample):
        if self.worker or not self.allow_replace():
            return
        try:
            if sample == 'rgb':
                rec = records.load(records.DATA/'RGB-demo.json')
            elif sample == 'tilt':
                rec = records.load(records.DATA/'ArduCopter-tilt.json')
            elif sample == 'jump':
                rec = records.load(records.DATA/'attitude-jump.json')
            elif sample == 'mag':
                rec = records.load(records.DATA/'mag-turn.json')
            else:
                rec = board_record() if sample == 'board' else sensor_example()
            self.install(records.validate(rec))
        except (OSError, ValueError, KeyError, TypeError, RuntimeError) as error:
            QMessageBox.warning(self, '无法加载监测记录', str(error))
            return
        self.tabs.setCurrentWidget(self.monitor)

    def open_file(self):
        path = QFileDialog.getOpenFileName(self, '打开实验', '',
                                            '实验记录和原始报文 (*.json *.jsonl)')[0]
        if not path or not self.allow_replace():
            return
        try:
            raw = Path(path).suffix.lower() == '.jsonl'
            loaded = import_capture(path) if raw else records.load(path)
            self.install(loaded)
            if raw or not loaded['rows'] or loaded['config'].get('monitor', {}).get('active'):
                self.tabs.setCurrentWidget(self.monitor)
            else:
                self.tabs.setCurrentWidget(self.rc)
        except (OSError, KeyError, TypeError, ValueError, RecursionError) as e:
            QMessageBox.warning(self, '记录无效', str(e))

    def snapshot(self):
        c = dict(channel=self.ch, rest=self.rest.value(), swept=self.swept.isChecked(), swept_channels=sorted(self.sweeps),
                 noise=self.noise.value(), trim=self.trim.value(), dz=self.dz.value(),
                 trials=dict(self.trials), rest_start=self.begin.value()-1,
                 display=self.display.currentIndex(), zoom=self.zoom.isChecked(), **self.lab.config())
        if self.rec.get('streams') or (self.rec.get('times') and self.tabs.currentWidget() == self.monitor):
            c['monitor'] = self.monitor.config(self.tabs.currentWidget() == self.monitor)
        return dict(self.rec, config=c, cursor=self.slider.value())

    def save_file(self):
        path = QFileDialog.getSaveFileName(self, '另存为新文件', 'FlyScope.json', '实验记录 (*.json)')[0]
        if not path:
            return
        try:
            records.save(path, self.snapshot())
            self.dirty = False
            self.state.setText('已另存实验')
        except FileExistsError:
            QMessageBox.warning(self, '保留原记录', '请选择一个新文件名。')
        except (OSError, ValueError) as e:
            QMessageBox.warning(self, '保存失败', str(e))

    def stop_rgb(self):
        if self.worker and 'rgb' in self.rec:
            self.worker.requestInterruption()
            self.monitor.rgb_stop.setEnabled(False)
            self.connect_btn.setEnabled(False)
            self.event_line('正在归还灯控，请保持连接')

    def start_rgb(self):
        if self.worker or self.board_pid.job:
            return
        port=course_port(list_ports.comports())
        if not port:
            self.state.setText('未找到指定设备，请检查 FLYSCOPE_RGB_SERIAL 和 USB。')
            self.tabs.setCurrentWidget(self.device)
            return
        if QMessageBox.warning(self,'临时接管灯光',
                f'{port} · 仅限无桨、无动力的 ArduCopter 3.6.7 台架。将临时更改灯控与订阅参数。'
                '请保持连接至恢复完成，中断可能残留设置。继续吗？',
                QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:
            return
        if not self.allow_replace():
            return
        self.previous=self.snapshot(),self.dirty
        rec=records.new_record('RGB 联动 · '+port)
        rec['rgb']=[]
        self.install(rec)
        self.tabs.setCurrentWidget(self.monitor)
        self.access.setText('PIXHAWK   /   RGB 联动')
        self.monitor.rgb_stop.setEnabled(True)
        self.begin_capture(RGBReader(port))

    def connect_device(self):
        if self.board_pid.job:
            return
        if self.worker:
            if 'rgb' in self.rec:
                self.stop_rgb()
                return
            self.worker.requestInterruption()
            self.connect_btn.setEnabled(False)
            return
        port = self.ports.currentData()
        if not port:
            self.state.setText('请连接设备并刷新端口')
            return
        if not self.allow_replace():
            return
        baud = int(self.rate.currentText())
        # 收到第一帧之前，暂存旧工作区。串口占用不能让已打开的记录消失。
        self.previous = self.snapshot(), self.dirty
        self.install(records.new_record(f'{port} / {baud}'))
        self.begin_capture(Reader(port, baud, apm_usb=self.apm_usb.isChecked()))

    def begin_capture(self,worker):
        self.worker = worker
        self.refresh()
        self.worker.packet.connect(self.receive)
        self.worker.status.connect(self.event_line)
        self.worker.finished.connect(self.disconnected)
        self.lock(True)
        self.event_line('正在打开串口')
        self.worker.start()

    def lock(self, connected):
        self.banner.setVisible(connected or self.tabs.currentWidget()!=self.board_pid)
        self.board_pid.capturing=connected
        self.board_pid.controls()
        self.demo_link.pause()
        self.monitor.set_live(connected, self.demo_link.session is not None)
        self.demo_link.setEnabled(not connected and self.demo_link.session is not None)
        self.review.setEnabled(not connected)
        self.tabs.setTabEnabled(self.tabs.indexOf(self.review), not connected)
        self.fault.inspect.setEnabled(not connected)
        self.connect_btn.setText('停止采集' if connected else '开始采集')
        self.connect_btn.setEnabled(True)
        self.rgb_btn.setEnabled(not connected)
        for w in (self.open_btn, self.sample, self.ports, self.rate, self.scan, self.slider,self.apm_usb):
            w.setEnabled(not connected)

        self.update_overview()

    def event_line(self, text):
        message = time.strftime('%H:%M:%S')+'   '+text
        self.rec['events'].append(message)
        self.log.appendPlainText(message)
        self.state.setWordWrap(True)
        self.state.setText(text)
        self.banner.setText(text if len(text) < 23 else '串口异常 · 见设备页')
        self.source.setToolTip(text)

    def receive(self, kind, value, seconds):
        if kind == 'rgb':
            self.rec['rgb'].append([seconds,value])
            self.monitor.note_packet(seconds)
            self.pending=True
            return
        if kind == 'warning':
            self.rec['events'].append(value)
            self.log.appendPlainText(value)
            return
        self.monitor.note_packet(seconds)
        if kind in records.WIDTHS:
            streams = self.rec.setdefault('streams', {})
            if sum(map(len, streams.values())) >= records.STREAM_LIMIT:
                self.worker.requestInterruption()
                self.event_line('遥测已达到 50 万帧上限，停止本次采集')
                return
            streams.setdefault(kind, []).append([seconds, *value])
            self.pending = True
            # 单纯收到心跳时，继续保护先前的记录。IMU、姿态和输出都可以独立采集。
            if kind != 'hb':
                self.dirty = True
                self.previous = None
        elif kind == 'rc':
            if len(self.rec['rows']) >= 500000:
                self.worker.requestInterruption()
                self.event_line('已达到 50 万帧上限')
                return
            self.rec['rows'].append(value)
            self.rec['times'].append(seconds)
            self.dirty = self.pending = True
            self.previous = None
        elif kind == 'param':
            key, number = value
            self.rec['params'][key] = number
            if key.startswith(f'RC{self.ch}_'):
                self.show_trial()
            self.pending = True

    def disconnected(self):
        rgb='rgb' in self.rec
        result=self.worker.outcome if rgb else None
        unverified=rgb and self.worker.unverified
        self.worker.deleteLater()
        self.worker = None
        self.access.setText('PIXHAWK   /   只读诊断')
        self.lock(False)
        if self.previous is not None:
            # 本次连接日志显示在界面，不混入上一份实验的原始事件。
            attempt = self.rec['events']
            record, was_dirty = self.previous
            self.previous = None
            self.install(record)
            self.dirty = was_dirty
            self.log.appendPlainText('本次连接未获得 RC 数据\n'+'\n'.join(attempt))
            self.state.setText(result or '未收到遥控或飞控测量数据，已保留原记录。请检查下方通信事件。')
            if rgb:
                self.tabs.setCurrentWidget(self.device)
                if unverified:
                    QMessageBox.warning(self,'请复核飞控设置',result)
            self.banner.setText('连接已结束')
            self.source.setToolTip(self.source.text())
            return
        self.show_trial()
        self.event_line(result or '已断开 · 仅显示历史数据')
        if rgb:
            self.banner.setText('恢复未确认' if unverified else '已断开 · 见设备页' if '未启动' in result else '灯控已结束')
            if unverified or '未启动' in result:
                self.tabs.setCurrentWidget(self.device)
            if unverified:
                QMessageBox.warning(self,'请复核飞控设置',result)
        self.refresh()

    def closeEvent(self, event):
        if self.board_pid.job:
            self.board_pid.notice.setText('正在进行参数通信，请等待串口释放再退出。')
            event.ignore()
            return
        if self.worker:
            self.worker.requestInterruption()
            self.event_line('正在停止采集，请稍后再次关闭')
            event.ignore()
        elif self.board_pid.unresolved and QMessageBox.warning(self,'共享板交还提醒',
                '还有飞控 PID 未复原或待核对。退出不会自动改板，重开后可读取原板再复原。仍要退出吗？',
                QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:
            event.ignore()
        elif not self.allow_replace():
            event.ignore()
        else:
            event.accept()


if __name__ == '__main__':
    app = QApplication(sys.argv)
    app.setApplicationVersion(VERSION)
    app.setStyle('Fusion')
    app.setStyleSheet(STYLE)
    window = Window()
    if '--smoke' in sys.argv and (records.DATA/'RGB-demo.json').is_file():
        window.rgb_sample.trigger()
    elif (records.DATA/'ArduCopter-tilt.json').is_file():
        window.tilt_sample.trigger()
    else:
        window.open_startup()
    if '--smoke' in sys.argv:
        window.setAttribute(Qt.WA_DontShowOnScreen)
        window.steps.setAttribute(Qt.WA_DontShowOnScreen)
        window.show()
        app.processEvents()
        assert window.tabs.currentWidget() == window.monitor
        assert abs(window.monitor.now-140)<.002 and window.monitor.channel.currentIndex()==4
        assert window.monitor.yaw_mode.currentText() == '相对偏航'
        assert abs(window.monitor.pose.angles[2]) < .1
        assert window.monitor.inputs[4].isVisible() and window.monitor.inputs[4].ratio is not None
        window.monitor.out_tab.click()
        assert window.monitor.outputs[0].isVisible() and not window.monitor.inputs[0].isVisible()
        window.monitor.rc_tab.click()
        assert window.monitor.channel.currentIndex()==4
        window.monitor.rgb_next.click()
        assert '绿' in window.monitor.lamp.text()
        assert window.worker is None
        assert window.monitor.sensor == 'raw' and '未置 HIL' in window.monitor.mode.text()
        window.monitor.measured.click()
        assert len(window.rec['streams']['pwm']) == 579 and len(window.rec['rows']) == 296
        assert '回放' in window.monitor.mode.text() and 'HIL' in window.monitor.mode.text()
        window.tilt_sample.trigger()
        assert window.monitor.sensor == 'raw' and len(window.rec['rows']) == 930
        assert window.monitor.pose.angles[0] < -10
        assert abs(window.monitor.pose.angles[2]) < 3
        window.monitor.synthetic.click()
        window.monitor.next_alert.click()
        assert 'Y 轴' in window.monitor.notice.text()
        window.monitor.next_alert.click()
        assert '心跳过期' in window.monitor.mode.text()
        window.monitor.next_alert.click()
        assert '2150' in window.monitor.current.text()
        window.load_sample(0)
        assert len(window.rec['rows']) == 1035
        assert not window.windowIcon().pixmap(32).isNull()
        assert GUIDE.is_file()
        window.explain_btn.click()
        assert '-23 / 486' in window.steps.body.toPlainText()
        window.steps.close()
        window.choose(5)
        assert '未启用' in window.trial.text()
        window.lab.compute()
        window.load_sample(2)
        assert len(window.rec['rows']) == 1000
        window.show_aux(window.fault)
        window.fault.kind.setCurrentIndex(3)
        assert '跨越 99 次' in window.fault.after.text()
        window.fault.inspect.click()
        assert window.rec['rows'][5][4] == 1500
        assert '全段跨越 102 次' in window.notes.text()
        window.show_aux(window.review)
        assert window.review.table.rowCount() == 8
        window.tabs.setCurrentWidget(window.device)
        window.demo_link.gap.click()
        assert '心跳超时' in window.demo_link.status.text()
        window.demo_link.interrupt.click()
        window.demo_link.finish()
        assert window.demo_link.session.accepted == 296
        window.gap_sample.trigger()
        assert len(window.rec['rows']) == 256 and window.slider.value() == 96
        assert '接收间隔超过 2 s' in window.notes.text()
        window.show_aux(window.review)
        assert '4.109 s' in window.review.timing.text()
        window.tabs.setCurrentWidget(window.lab)
        window.lab.mode.setCurrentIndex(0)
        window.lab.explain_btn.click()
        assert '1.6227' in window.steps.body.toPlainText()
        window.steps.close()
        window.lab.pin.click()
        window.lab.gains[2].setValue(0)
        assert '68.1%' in window.lab.result.text()
        assert '7.2%' in window.lab.result.text()
        for n in range(window.tabs.count()):
            window.tabs.setCurrentIndex(n)
            app.processEvents()
            assert not window.grab().isNull()
        window.tabs.setCurrentWidget(window.summary)
        window.duel.mode.setCurrentIndex(1)
        window.duel.capture()
        from pid_summary import report
        assert report(window,[],0).count('<svg')==2
        window.tabs.setCurrentWidget(window.board_pid)
        assert window.tabs.currentWidget()==window.board_pid
        assert not window.board_pid.apply_btn.isEnabled()
        QTimer.singleShot(200, app.quit)
    else:
        window.tabs.setCurrentWidget(window.device)
        window.show()
    sys.exit(app.exec())
