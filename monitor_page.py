"""飞控只读监测。区分实时、回放与合成数据，始终只显示当前记录里的遥测。"""
from bisect import bisect_left, bisect_right
from math import ceil
from pathlib import Path
from PySide6.QtCore import Qt, Signal, QSignalBlocker, QTimer, QElapsedTimer
from PySide6.QtWidgets import QWidget, QSlider, QPushButton, QSizePolicy, QFileDialog, QMessageBox

from telemetry import (at_time, time_bounds, imu_source, still_check, alarm_events,
                       outside_reference, pwm_summary, ch5_color)
from widgets import Plot, PulseButton, button, card, combo, label, line, spin
from analysis_rc import calibration, NAMES
from body_view import BodyView
from rotation import Track, principal
from telemetry_report import render_watch


class MonitorPage(QWidget):
    requested = Signal(str)

    def __init__(self):
        super().__init__()
        self.record = None
        self.alerts = []
        self.timer = QTimer(self)
        self.timer.setInterval(50)
        self.timer.timeout.connect(self.tick)
        self.elapsed = QElapsedTimer()
        self.live = False
        self.live_clock = QElapsedTimer()
        self.poll = QTimer(self)
        self.poll.setInterval(200)
        self.poll.timeout.connect(self.live_tick)
        self.mode = label('', 'title')
        self.measured = button('30 秒实录', lambda: self.requested.emit('board'), True)
        self.synthetic = button('合成自检', lambda: self.requested.emit('check'))
        self.export_btn = button('导出监测报告', self.export)
        head = card(line(label('Pixhawk', 'title'), self.mode, None, self.measured, self.synthetic, self.export_btn))

        self.pose = BodyView()
        self.side_title = label('机体姿态', 'title')
        self.side_kind = label('', 'muted')
        self.orientation = label('', 'muted')
        self.magnet = label('', 'muted')
        self.magnet.setToolTip('PX4 HIGHRES_IMU 磁场换算为 mG，ArduPilot RAW_IMU 保留原字段。')
        self.turn = button('定位突变', self.seek_turn)
        self.turn.setToolTip('相邻报文在 0.2 秒内姿态变化至少 25°。仅用于筛查，快速转动也可能触发。')
        self.yaw_origin = None
        self.track = Track()
        self.yaw_mode = combo(['原始角度', '相对偏航', '连续转角'])
        self.zero_yaw = button('偏航归零', self.reset_yaw)
        self.zero_yaw.setToolTip('以当前机头方向为 0°，整条曲线同步换算。只改变显示，记录和报告保留原值。')
        self.color_hint = label()
        self.color_hint.setToolTip('仅按 CH5 脉宽查配套模块的色表，不能证明装过模块或灯已亮。\n'
                                   '灯光模块还会检查待机状态、链路和连续三帧。')
        self.stationary = label()
        self.stationary.setWordWrap(True)
        self.mean = label('', 'muted')
        self.mean.setWordWrap(True)
        self.threshold = spin(.10, 5, True)
        self.threshold.setValue(1)
        self.threshold.setSuffix(' °/s')
        self.threshold.setToolTip('静置时任一轴角速度均值的绝对值超过此值则提示。仅作课堂参考。')
        side = card(line(self.side_title, None, self.side_kind),
                    self.pose, self.orientation, line(self.yaw_mode, self.zero_yaw), self.magnet, self.color_hint,
                    line(label('静置检查', 'title'), None, '阈值', self.threshold), self.stationary, self.mean)
        side.setFixedWidth(306)

        self.signal = combo(['输出上报', '陀螺仪', '加速度', '姿态角', '遥控输入'])
        self.channel = combo([f'OUT{i}' for i in range(1, 9)])
        self.channel.setMinimumWidth(self.channel.fontMetrics().horizontalAdvance('OUT8')+45)
        self.sensors = ('scaled','highres','raw')
        self.imu = combo([key.upper()+'_IMU' for key in self.sensors])
        self.current = label('', 'title')
        self.plot = Plot()
        self.summary = label('', 'muted')
        self.summary.setWordWrap(True)
        self.clock = label()
        self.slider = QSlider(Qt.Horizontal)
        self.play = QPushButton('播放')
        self.next_alert = QPushButton('下一提示')
        self.notice = label()
        self.notice.setWordWrap(True)
        self.notice.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        chart = card(line(self.signal, self.channel, self.imu, None, self.current),
                     self.plot, self.summary, line(self.play, self.slider, self.clock),
                     line(self.notice, self.turn, self.next_alert))
        body = line(side, chart)
        body.setStretch(1, 1)

        self.rc_tab = button('遥控输入 CH', lambda: self.show_bank(False))
        self.out_tab = button('飞控输出 OUT', lambda: self.show_bank(True))
        for tab in (self.rc_tab,self.out_tab):
            tab.setCheckable(True)
        self.inputs = [PulseButton(f'CH{i} {name}') for i,name in enumerate(NAMES,1)]
        for i,widget in enumerate(self.inputs):
            widget.clicked.connect(lambda checked,n=i: self.choose_channel(n,False))
        self.outputs = [QPushButton() for _ in range(8)]
        for i, widget in enumerate(self.outputs):
            widget.setCheckable(True)
            widget.setFixedHeight(self.inputs[0].height())
            widget.clicked.connect(lambda checked, n=i: self.choose_output(n))
        self.output_count = label('', 'muted')
        self.bank_hint = label('', 'muted')
        foot = card(line(self.rc_tab,self.out_tab,self.output_count,None,self.bank_hint),
                    line(*self.inputs,*self.outputs))
        foot.layout().setSpacing(6)
        foot.layout().setContentsMargins(14,7,14,8)
        self.show_bank(False)
        self.lamp=label('','title')
        self.rgb_status=label('','muted')
        self.rgb_stop=QPushButton('停止并恢复')
        self.rgb_next=QPushButton('下一次亮灯')
        self.rgb_next.clicked.connect(self.next_rgb)
        self.rgb_again=QPushButton('动作起点')
        self.rgb_again.clicked.connect(lambda: self.seek(140))
        self.rgb_panel=card(line(label('CH5 × RGB','title'),self.lamp,None,self.rgb_status,
                                 self.rgb_again,self.rgb_next,self.rgb_stop))
        self.rgb_panel.layout().setContentsMargins(16,5,16,5)
        self.lamp.setToolTip('显示电脑实际发出的 LED_CONTROL 指令。具体物理灯色需要目视确认。')
        self.rgb_panel.hide()
        layout = line(head, self.rgb_panel, body, foot, vertical=True)
        layout.setStretch(2, 1)
        self.setLayout(layout)
        self.signal.currentIndexChanged.connect(self.draw)
        self.yaw_mode.currentIndexChanged.connect(self.draw)
        self.channel.currentIndexChanged.connect(self.draw)
        self.imu.currentIndexChanged.connect(self.analyze)
        self.threshold.valueChanged.connect(self.analyze)
        self.slider.valueChanged.connect(self.render)
        self.slider.sliderPressed.connect(self.pause)
        self.play.clicked.connect(self.toggle)
        self.next_alert.clicked.connect(self.jump)
        self.plot.selected.connect(self.pick)
        self.signal.activated.connect(self.manual_view)
        self.channel.activated.connect(self.manual_view)
        self.imu.activated.connect(self.manual_sensor)

    def manual_view(self):
        self.auto_view = False

    def manual_sensor(self):
        self.auto_sensor = False

    def default_yaw(self):
        """新采集和新记录使用各自首个有效航向，停止采集时保留手动选择。"""
        self.yaw_origin = None
        with QSignalBlocker(self.yaw_mode):
            self.yaw_mode.setCurrentIndex(1)

    def set_live(self, enabled, demo_ok):
        self.pause()
        self.live = enabled
        self.rgb_stop.setVisible(enabled)
        self.rgb_next.setVisible(not enabled)
        self.slider.setEnabled(not enabled)
        self.measured.setEnabled(not enabled and demo_ok)
        self.synthetic.setEnabled(not enabled)
        if enabled:
            self.default_yaw()
            self.show_bank(False)
            self.auto_view = self.auto_sensor = True
            self.streams = self.record.setdefault('streams', {})
            self.play.setEnabled(False)
            self.export_btn.setEnabled(False)
            self.next_alert.setEnabled(False)
            self.note_packet(0)
            self.poll.start()
        else:
            self.poll.stop()
            if self.streams:
                self.select_live_streams()
                self.record['config']['monitor'] = self.config(self.isVisible())
                self.record['config']['monitor']['time'] = time_bounds(self.record)[1]
            self.install(self.record)

    def note_packet(self, seconds):
        self.stamp = seconds
        self.live_clock.start()

    def live_tick(self):
        if not self.live or not self.isVisible():
            return
        self.end = self.stamp + self.live_clock.elapsed()/1000
        self.start = max(0, self.end-12)
        self.select_live_streams()
        self.draw()

    def select_live_streams(self):
        """即使用户始终停在设备页，停止后也优先展示确实收到的数据。"""
        if self.auto_sensor:
            with QSignalBlocker(self.imu):
                self.imu.setCurrentIndex(self.sensors.index(imu_source(self.record)))
        if self.auto_view:
            with QSignalBlocker(self.signal):
                self.signal.setCurrentIndex(4 if 'rgb' in self.record else 1 if self.streams.get(self.sensor) else 0 if self.streams.get('pwm')
                                            else 3 if self.streams.get('attitude') else 4)
            if 'rgb' in self.record:
                with QSignalBlocker(self.channel):
                    self.channel.setCurrentIndex(4)

    @property
    def sensor(self):
        return self.sensors[self.imu.currentIndex()]

    def install(self, rec):
        self.pause()
        if rec is not self.record:
            self.track = Track()
            self.default_yaw()
            self.show_bank(False)
        self.record = rec
        self.rgb_panel.setVisible('rgb' in rec)
        self.rgb_again.setVisible(rec.get('source')=='实板 · 姿态与 RGB 联动' and not self.live)
        self.rgb_stop.setVisible(self.live)
        self.rgb_next.setVisible(not self.live)
        self.rgb_next.setEnabled(any(c in ('blue','green','red') for _,c in rec.get('rgb',[])))
        self.streams = rec.get('streams', {})
        self.start, self.end = time_bounds(rec)
        state = rec['config'].get('monitor', {})
        default_view = (1 if self.streams.get(imu_source(rec)) else 0 if self.streams.get('pwm')
                        else 3 if self.streams.get('attitude') else 4)
        with QSignalBlocker(self.slider), QSignalBlocker(self.imu), QSignalBlocker(self.signal), QSignalBlocker(self.channel), QSignalBlocker(self.threshold):
            self.channel.setCurrentIndex(state.get('channel', 0))
            self.threshold.setValue(state.get('threshold', 1))
            self.imu.setCurrentIndex(self.sensors.index(state.get('imu', imu_source(rec))))
            self.slider.setRange(0, min(2000000000, round((self.end-self.start)*1000)))
            self.slider.setValue(self.slider.maximum())
            if state:
                self.seek(min(self.end, max(self.start, state['time'])))
            self.signal.setCurrentIndex(state.get('view', default_view))
        self.play.setEnabled(self.slider.maximum() > 0)
        self.export_btn.setEnabled(bool(self.streams) and not self.live)
        self.export_btn.setText('导出监测报告')
        self.pulses = pwm_summary(self.streams.get('pwm', []))
        self.analyze()

    def export(self):
        self.pause()
        name = QFileDialog.getSaveFileName(self, '另存飞控监测报告', 'FlyScope-Monitor.html',
                                           '网页报告 (*.html)', options=QFileDialog.DontConfirmOverwrite)[0]
        if not name:
            return
        try:
            html = render_watch(self.record, time=self.now, sensor=self.sensor, threshold=self.threshold.value(),
                                view=self.signal.currentIndex(), channel=self.channel.currentIndex())
            with Path(name).open('x', encoding='utf8') as destination:
                destination.write(html)
            self.export_btn.setText('已导出 · 再导出')
            self.export_btn.setToolTip(name)
        except FileExistsError:
            QMessageBox.warning(self, '保留原报告', '同名文件已经存在，请换一个文件名。')
        except OSError as error:
            QMessageBox.warning(self, '导出失败', str(error))

    def config(self, active):
        return dict(active=active, time=self.now, channel=self.channel.currentIndex(),
                    view=self.signal.currentIndex(), threshold=self.threshold.value(), imu=self.sensor)

    def analyze(self):
        if self.live:
            self.draw()
            return
        self.alerts = alarm_events(self.record, self.threshold.value(), self.sensor)
        self.next_alert.setEnabled(bool(self.alerts))
        self.next_alert.setToolTip('\n'.join(f'{n.time:.3f} s   {n.text}' for n in self.alerts)
                                   or '未找到心跳超时、静置均值偏大或输出越界')
        self.draw()

    def pause(self):
        self.timer.stop()
        self.play.setText('播放')

    def toggle(self):
        if self.timer.isActive():
            self.pause()
            return
        if self.slider.value() == self.slider.maximum():
            self.slider.setValue(0)
        self.origin = self.slider.value()
        self.elapsed.start()
        self.play.setText('暂停')
        self.timer.start()

    def tick(self):
        self.slider.setValue(self.origin+self.elapsed.elapsed())
        if self.slider.value() >= self.slider.maximum():
            self.pause()

    def seek(self, seconds):
        self.pause()
        if self.end > self.start:
            step = self.slider.maximum()*(seconds-self.start)/(self.end-self.start)
            self.slider.setValue(ceil(step-1e-8))

    def pick(self, i):
        if not self.live:
            self.seek(self.plot.x[i])

    def jump(self):
        if not self.alerts:
            return
        event = next((n for n in self.alerts if n.time > self.now+.00001), self.alerts[0])
        if event.kind == 'pwm':
            self.choose_output(event.channel)
        elif event.kind == 'bias':
            self.signal.setCurrentIndex(1)
        self.seek(event.time)
        if event.kind == 'pwm':
            # 主机接收时刻可能重复。曲线显示最后一帧，首次越界证据保留在提示里。
            row = at_time(self.record, self.now)['pwm']
            if row is None or row[event.channel] != event.value:
                self.notice.setText(f'{event.time:.3f} s 有一帧 OUT{event.channel+1} 为 {event.value} μs，游标显示最新帧')
                self.notice.setToolTip(event.text)
                self.notice.setStyleSheet('color:#aa390f;font-weight:bold')

    def show_bank(self, output):
        # 切换底部通道列表不打断当前传感器曲线或回放。
        self.rc_tab.setChecked(not output)
        self.out_tab.setChecked(output)
        for rc,pwm in zip(self.inputs,self.outputs):
            rc.setVisible(not output)
            pwm.setVisible(output)
        self.bank_hint.setText('单位 μs　·　点选通道看波形　·　引脚电平未测量' if output else
                               '单位 μs　·　条形表示脉宽位置　·　点选通道看波形')
        if hasattr(self,'bank_counts'):
            self.output_count.setText(self.bank_counts[int(output)])

    def choose_output(self, index):
        self.choose_channel(index,True)

    def choose_channel(self,index,output):
        self.show_bank(output)
        self.manual_view()
        with QSignalBlocker(self.channel), QSignalBlocker(self.signal):
            self.channel.setCurrentIndex(index)
            self.signal.setCurrentIndex(0 if output else 4)
        self.draw()

    def seek_turn(self):
        jumps = self.track.jumps
        if jumps and not self.live:
            self.signal.setCurrentIndex(3)
            self.seek(next((t for t,_ in jumps if t>self.now+.001),jumps[0][0]))

    def reset_yaw(self):
        # 实时用最新采样，回放用当前游标。缺帧时不能拿历史方向归零。
        if self.live:
            self.live_tick()
        angles = at_time(self.record, self.now)['attitude']
        if not angles or angles[2] is None:
            return
        self.yaw_origin = angles[2]
        with QSignalBlocker(self.yaw_mode):
            self.yaw_mode.setCurrentIndex(1)
        self.draw()

    def angles_at(self, now):
        if self.yaw_mode.currentIndex() != 2:
            return at_time(self.record, now)['attitude']
        return at_time({'streams': {'attitude': self.track.rows}}, now)['attitude']

    def display_yaw(self, angle):
        if angle is None or not self.yaw_mode.currentIndex() or self.yaw_origin is None:
            return angle
        if self.yaw_mode.currentIndex() == 2:
            return angle - self.first_yaw
        return principal(angle - self.yaw_origin)

    def draw(self):
        self.track.sync(self.streams.get('attitude', []))
        self.turn.setVisible(bool(self.track.jumps) and not self.live)
        if self.yaw_origin is None:
            self.first_yaw = self.yaw_origin = next((r[3] for r in self.streams.get('attitude', []) if r[3] is not None), None)
        view = self.signal.currentIndex()
        ch = self.channel.currentIndex()
        self.channel.setVisible(view in (0, 4))
        self.imu.setVisible(view in (1, 2))
        key = ('pwm', self.sensor, self.sensor, 'attitude', 'rc')[view]
        self.key = key
        self.unit = ('μs', '°/s', 'm/s²', '°', 'μs')[view]
        if view in (0, 4):
            prefix = 'CH' if view == 4 else 'OUT'
            for i in range(8):
                self.channel.setItemText(i, prefix+str(i+1))
        frames = self.streams.get(key, [])
        if view == 3 and self.yaw_mode.currentIndex() == 2:
            frames = self.track.rows
        if self.live:
            first = bisect_left(frames, self.start, key=lambda row: row[0])
            frames = frames[first:]
        if view == 4:
            axis = self.record.get('times') or []
            first = bisect_left(axis, self.start) if self.live else 0
            axis = axis[first:]
            curves = [(f'CH{ch+1}', [r[ch] for r in self.record['rows'][first:]])] if axis else []
        else:
            axis = [row[0] for row in frames]
            if view == 0:
                curves = [(f'OUT{ch+1}', [r[ch+1] for r in frames])]
            else:
                names = ('横滚', '俯仰', '偏航') if view == 3 else ('X', 'Y', 'Z')
                offset = 4 if view == 2 else 1
                curves = [(name, [r[j] for r in frames]) for j, name in enumerate(names, offset)]
                if view == 3 and self.yaw_mode.currentIndex():
                    if self.yaw_mode.currentIndex() == 1:
                        curves[:2] = [(name, [principal(x) for x in values]) for name,values in curves[:2]]
                    curves[2] = (self.yaw_mode.currentText(), [self.display_yaw(r[3]) for r in frames])
        info = f'{len(axis)} 帧   ·   横轴为主机接收时间 s'
        if self.live:
            info = f'最近 12 s　·　{len(axis)} 帧　·　停止采集后可回放及检查完整记录'
        elif view == 0 and axis:
            item = self.pulses[ch]
            span = f'{item.low}～{item.high} μs' if item.count else '无非零值'
            info = f'{len(axis)} 帧　·　非零范围 {span}　·　零值 {item.zeros} 帧　·　超出 1000～2000 μs 参考范围 {item.outside} 帧'
        if view == 3 and self.track.jumps:
            t, turn = self.track.jumps[-1]
            info += f'　上次大幅转动 {t:.2f} s，帧间 {turn:.1f}°，请核对实际动作'
        self.summary.setText(info if axis or self.live else '当前记录没有这一路数据。可选择 30 秒实录或合成自检。')
        self.plot.show_data(axis, curves, self.unit, wrap_angles=view==3 and self.yaw_mode.currentIndex()!=2)
        self.render()

    def next_rgb(self):
        starts=[t for t,c in self.record.get('rgb',[]) if c in ('blue','green','red')]
        if starts and not self.live:
            self.seek(next((t for t in starts if t>self.now+.002),starts[0]))

    def render_rgb(self,now,rc):
        events=self.record['rgb']
        index=bisect_right(events,now,key=lambda item:item[0])-1
        color=events[index][1] if index>=0 else 'wait'
        name,ink={'blue':('蓝','#165acf'),'green':('绿','#00714a'),'red':('红','#bf351f'),
                  'off':('熄灯','#617487'),'wait':('等待指令' if self.live else '暂无指令','#617487'),
                  'release':('已归还灯控','#00714a')}[color]
        pulse=f'{rc[4]} μs' if rc and rc[4] is not None else '—'
        action='发送' if self.live else '回放'
        self.lamp.setText(f'{pulse}    ●  {action} · {name}')
        self.lamp.setStyleSheet(f'color:{ink};font-weight:600')
        self.rgb_status.setText('上 蓝×1   /   中 绿×2   /   下 红×3' if color!='release' else '状态灯交还飞控 · 仅回放指令')

    def render(self):
        now = self.end if self.live or self.slider.value()==self.slider.maximum() else (
            self.start + (self.end-self.start)*self.slider.value()/max(1, self.slider.maximum()))
        self.now = now
        snap = at_time(self.record, now)
        self.magnet.setVisible(bool(self.streams.get('mag')))
        self.magnet.setText('磁场 XYZ    '+(' / '.join(f'{x:.1f}' if x is not None else '—' for x in snap['mag']) if snap['mag'] else '无同步数据'))
        angles = self.angles_at(now)
        self.zero_yaw.setEnabled(bool(angles and angles[2] is not None))
        if angles:
            tilt = list(map(principal,angles[:2])) if self.yaw_mode.currentIndex()==1 else angles[:2]
            snap['attitude'] = [*tilt, self.display_yaw(angles[2])]
        self.yaw_mode.setToolTip('相对偏航显示当前方向，转满一圈回到原角度。连续转角从记录开头展开，允许超过 360°。原始角度保留飞控读数。')
        if self.live:
            mode = '实时   ·   '+snap['mode']
        elif self.record['source'].startswith('合成'):
            mode = '合成自检   ·   '+('非实测' if snap['hb'] else snap['mode'])
        else:
            mode = '回放   ·   '+snap['mode'] if self.streams else '当前记录没有飞控遥测'
        self.mode.setText(mode)
        self.clock.setText(f'实时 {now:.2f} s' if self.live else f'{now:.3f} / {self.end:.3f} s')
        self.plot.cursor = bisect_right(self.plot.x, now+1e-10)-1 if snap[self.key] else None
        self.plot.update()
        view, ch = self.signal.currentIndex(), self.channel.currentIndex()
        values = snap[self.key]
        if values is None:
            display = '已过期' if snap['age'][self.key] is not None else '暂无数据'
        elif view in (0, 4):
            value = values[ch]
            display = f'{self.channel.currentText()}   {value} μs' if value is not None else '缺值'
        else:
            offset = 3 if view == 2 else 0
            display = '  /  '.join(f'{x:z.2f}' if x is not None else '—'
                                    for x in values[offset:offset+3])+'  '+self.unit
        self.current.setText(display)
        for j,widget in enumerate(self.inputs):
            value = snap['rc'][j] if snap['rc'] else None
            cal,quality = calibration(self.record['params'],j+1)
            widget.setChecked(view == 4 and j == ch)
            widget.reading(value,cal[0],cal[2],quality)
        for j, widget in enumerate(self.outputs):
            value = snap['pwm'][j] if snap['pwm'] else None
            widget.setChecked(view == 0 and j == ch)
            widget.setText(f"OUT{j+1}\n{value if value is not None else '—'}")
            abnormal = value is not None and outside_reference(value)
            widget.setStyleSheet('color:#b03f0d;background:#fff0df;border-color:#dc9162' if abnormal else '')
        def count_text(key,count):
            if snap[key] is not None:
                return f'{count:,} 帧'
            if key=='rc' and count and not self.record.get('times'):
                return '无时间轴 · 请到遥控器诊断查看'
            status = '已过期' if snap['age'][key] is not None else '等待数据' if self.live else '暂无同步数据'
            return f'{count:,} 帧 · {status}'
        self.bank_counts = (count_text('rc',len(self.record['rows'])),
                            count_text('pwm',len(self.streams.get('pwm',[]))))
        self.output_count.setText(self.bank_counts[int(self.out_tab.isChecked())])
        self.pose.set_frame(snap['attitude'], snap['rc'])
        if 'rgb' in self.record:
            self.render_rgb(now,snap['rc'])
        color = ch5_color(snap['rc'][4]) if snap['rc'] and 'rgb' not in self.record and not self.streams.get('raw') else ''
        self.color_hint.setVisible(bool(color))
        if color:
            ink = {'蓝': '#1054bc', '青': '#007671', '紫': '#7240aa'}[color]
            self.color_hint.setText(f'●  CH5 参考色 {color}　·　无灯光回传')
            self.color_hint.setStyleSheet(f'color:{ink};font-weight:bold')
        else:
            self.color_hint.clear()
        if self.pose.angles:
            self.side_title.setText('机体姿态')
            self.side_kind.setText('绿色为机头')
            yaw_label = ('偏航','相对偏航','连续偏航')[self.yaw_mode.currentIndex()]
            self.orientation.setText(f'横滚 / 俯仰 / {yaw_label}\n'+' / '.join(f'{a:z.1f}°' for a in self.pose.angles))
        elif snap['rc']:
            self.side_title.setText('遥控输入')
            self.side_kind.setText('RC   /   μs')
            self.orientation.setText('无有效姿态报文，显示当前遥控输入。')
        else:
            self.side_title.setText('机体姿态')
            self.side_kind.setText('ATTITUDE')
            self.orientation.setText('没有姿态反馈时不推算机体方向。')
        imu = self.streams.get(self.sensor)
        result = None
        if imu:
            result = still_check(imu, now, self.threshold.value())
            self.stationary.setText(result.note)
            means = ' / '.join(f'{x:z.2f}' for x in result.mean)
            self.mean.setText(f'XYZ 均值   {means} °/s' if means else '等待可用的静置段')
        else:
            self.stationary.setText(('未收到 ' if self.live else '记录未包含 ')+self.imu.currentText())
            self.mean.setText('没有六轴数据，无法估计零偏。')
        flags = []
        if '心跳过期' in snap['mode']:
            flags.append('心跳过期，状态未知')
        if result and result.level == 'bias':
            flags.append(result.note)
        for j, pulse in enumerate(snap['pwm'] or [], 1):
            if outside_reference(pulse):
                flags.append(f'OUT{j} 为 {pulse} μs，超出参考范围')
        if flags:
            self.notice.setText('●  '+flags[0]+(f'　另有 {len(flags)-1} 项' if len(flags)>1 else ''))
            self.notice.setToolTip('\n'.join(flags))
            self.notice.setStyleSheet('color:#aa390f;font-weight:bold')
        else:
            if self.record['source'].startswith('合成'):
                self.notice.setText('合成自检，所有数值均由电脑生成。')
            else:
                alerts = [line for line in self.record['events'] if line.startswith('PreArm:')]
                if alerts:
                    self.notice.setText(f'记录含 {len(alerts)} 项飞控预检提示，详见设备与记录。')
                    self.notice.setToolTip('\n'.join(alerts))
                    self.notice.setStyleSheet('color:#aa390f;font-weight:bold')
                    return
                self.notice.setText('仅反映飞控上报值。' if self.streams else '可载入实采记录或在设备页开始采集。')
            self.notice.setToolTip('')
            self.notice.setStyleSheet('color:#536f82')
