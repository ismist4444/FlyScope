"""两组 PID 对同一个输入的可重复实验。"""
from PySide6.QtCore import QTimer, QElapsedTimer, Qt
from PySide6.QtWidgets import QWidget, QSlider
from widgets import card,line,label,spin,combo,button,Plot
from body_view import BodyView
from duel import capture_angle,capture_rc,simulate_pair

class DuelPage(QWidget):
    def __init__(self,monitor):
        super().__init__()
        self.monitor=monitor
        self.mode=combo(['实物抗扰动','同一阶跃 +15°','遥控片段对照'])
        self.axis=combo(['横滚','俯仰'])
        self.axis.setCurrentIndex(1)
        self.go=button('采样并注入',self.capture,True)
        self.auto=button('自动触发',self.arm_capture)
        self.auto.setCheckable(True)
        self.auto.setToolTip('实时采集时，先点此按钮。沿所选轴倾斜 10～45° 并稳住约 1 秒，触发一次。')
        self.replay=button('同输入重算',self.run)
        self.pause=button('暂停',self.toggle)
        self.hint=label('','muted')
        self.groups=[]
        controls=[]
        for name,kd in [('A',3),('B',0)]:
            boxes=[spin(0,50,True) for _ in range(3)]
            for w,v in zip(boxes,(9,1.5,kd)):
                w.setValue(v)
                w.setMinimumWidth(80)
                w.valueChanged.connect(self.changed)
            self.groups.append(boxes)
            controls.append(line(label(name,'title'),'Kp',boxes[0],'Ki',boxes[1],'Kd',boxes[2]))
        self.bodies=[BodyView() for _ in range(3)]
        self.names=[label(x,'title') for x in ('实物输入','A 组','B 组')]
        self.values=[label('','muted') for _ in range(3)]
        panels=line(*(card(n,b,v) for n,b,v in zip(self.names,self.bodies,self.values)))
        for j in range(3):
            panels.setStretch(j,1)
        self.plot=Plot()
        self.signal=combo(['角度响应','P 比例项','I 积分项','D 微分项','总输出'])
        self.signal.currentIndexChanged.connect(self.draw_signal)
        self.signal.setToolTip('同一轮数据切换观察量。D = −Kd × 模型角速度，角速度为零时 D 也为零。')
        self.position=QSlider(Qt.Horizontal)
        self.stamp=label()
        self.stats=label()
        self.setLayout(line(card(line(self.mode,self.axis,self.go,self.auto,self.replay,None,self.hint),
                                 line(controls[0],None,controls[1])),panels,
                            card(self.stats,self.plot,line(self.signal,self.pause,self.position,self.stamp)), vertical=True))
        self.layout().setStretch(2,1)
        self.clock=QElapsedTimer()
        self.timer=QTimer(self)
        self.timer.setInterval(33)
        self.timer.timeout.connect(self.advance)
        self.position.sliderPressed.connect(lambda:self.pick(self.position.value()))
        self.position.valueChanged.connect(self.render)
        self.plot.selected.connect(self.pick)
        self.preview=QTimer(self)
        self.preview.setInterval(100)
        self.preview.timeout.connect(self.preview_input)
        self.mode.currentIndexChanged.connect(self.clear)
        self.axis.currentIndexChanged.connect(self.clear)
        self.clear()

    def showEvent(self,e):
        super().showEvent(e)
        self.preview.start()
        self.preview_input()

    def hideEvent(self,e):
        self.timer.stop()
        if self.auto.isChecked():
            self.clear()
        self.pause.setText('继续')
        self.preview.stop()
        super().hideEvent(e)

    def changed(self):
        if self.target:
            self.hint.setText('参数已改，点同输入重算')
            self.timer.stop()
            self.pause.setText('继续')
            self.pause.setEnabled(False)

    def clear(self):
        self.record=self.monitor.record
        self.auto.setChecked(False)
        self.stable=None
        self.timer.stop()
        self.target=[]
        self.signal.setEnabled(False)
        self.source=''
        k=self.mode.currentIndex()
        self.go.setText(['采样并注入','启动阶跃','取最近 10 秒'][k])
        self.names[0].setText('实板倾角' if k==0 else '目标角度')
        self.hint.setText(['倾斜 10～30° 后点注入','相同时间、相同目标','截至当前或回放游标'][k])
        self.stats.setText('两组使用相同输入，独立计算。仅本地模型，100 Hz。')
        for view,caption in zip(self.bodies,self.values):
            view.set_frame(None,None)
            caption.clear()
        self.plot.show_data([],[],'°')
        for w in (self.replay,self.pause,self.position):
            w.setEnabled(False)
        self.stamp.clear()
        self.preview_input()

    def arm_capture(self):
        active=self.auto.isChecked()
        self.clear()
        if active and self.monitor.live:
            self.auto.setChecked(True)
            self.hint.setText('等待 10～45° · 稳住 1 秒')

    def now(self):
        m=self.monitor
        return m.stamp+m.live_clock.elapsed()/1000 if m.live else m.now

    def pose(self,j,value):
        a=[0.,0.,0.]
        a[self.axis.currentIndex()]=value
        self.bodies[j].set_frame(a,None)

    def preview_input(self):
        m=self.monitor
        self.auto.setVisible(m.live and not self.mode.currentIndex())
        if self.auto.isChecked() and not m.live:
            self.clear()
            return
        if self.record is not m.record:
            self.clear()
            return
        if self.record is None or self.target or self.mode.currentIndex():
            return
        from telemetry import at_time
        t=self.now()
        if self.auto.isChecked():
            try:
                angle,stamp=capture_angle(self.record,t,self.axis.currentIndex())
                if not 10<=abs(angle)<=45 or t-stamp>.25:
                    self.stable=None
                elif self.stable is None or abs(angle-self.stable[0])>3 or stamp-self.stable[2]>.25:
                    self.stable=(angle,stamp,stamp)
                elif stamp-self.stable[1]>=.7:
                    self.capture()
                    return
                else:
                    self.stable=(*self.stable[:2],stamp)
            except ValueError:
                self.stable=None
        a=at_time(self.record,t)
        if a['attitude'] and a['age']['attitude']<=.5:
            v=a['attitude'][self.axis.currentIndex()]
            if v is not None:
                self.pose(0,v)
                self.values[0].setText(('实时' if m.live else '监测游标')+f'  {t:.2f} s   {v:+.1f}°')
                return
        self.bodies[0].set_frame(None,None)
        self.values[0].setText('无新鲜姿态，请先采集或打开实录')

    def capture(self):
        self.clear()
        k=self.mode.currentIndex()
        j=self.axis.currentIndex()
        self.initial=0.
        try:
            if k==0:
                self.initial,t=capture_angle(self.record,self.now(),j)
                self.source=('实时' if self.monitor.live else '记录')+f' {t:.2f} s'
                self.target=[0.]*1001
                self.change=0
            elif k==1:
                self.source='本地阶跃'
                self.target=[0.]*50+[15.]*951
                self.change=50
            else:
                t=self.now()
                self.target=capture_rc(self.record,t,j)
                self.source=f'遥控至 {t:.2f} s'
                self.change=None
        except ValueError as exc:
            self.hint.setText(str(exc))
            return
        self.run()

    def run(self):
        if self.monitor.record is not self.record:
            self.clear()
            return
        if not self.target:
            return
        self.hint.setText(self.source+' · 已锁存')
        gains=[[w.value() for w in group] for group in self.groups]
        self.runs=simulate_pair(self.target,self.initial,gains,self.change)
        self.run_gains=gains
        self.signal.setEnabled(True)
        self.draw_signal()
        summary=[]
        for name,r in zip(('A','B'),self.runs):
            settle=f'{r.settled:.2f} s' if r.settled is not None else '未稳定'
            metric=f'峰值误差 {r.peak:.2f}°' if self.change is None else f'超调 {r.peak:.2f}°   稳定 {settle}'
            summary.append(f'{name}   {metric}   均方根误差 {r.rms:.2f}°')
        self.stats.setText('      /      '.join(summary))
        self.stats.setToolTip('稳定时间从输入生效算起，进入 ±0.5° 且直到末尾至少保持 1 秒。均方根误差按整段计算。')
        for w in (self.replay,self.pause,self.position):
            w.setEnabled(True)
        self.position.setRange(0,len(self.target)-1)
        self.position.setValue(0)
        self.render(0)
        self.play()

    def draw_signal(self):
        if not self.target:
            return
        k=self.signal.currentIndex()
        curves=[('目标',self.target)] if k==0 else []
        for name,r in zip('AB',self.runs):
            values=r.angles if k==0 else [frame[k] for frame in r.terms]
            curves.append((name,values))
        self.plot.show_data([i/100 for i in range(len(self.target))],curves,
                            '°' if not k else '控制量',cursor=min(self.position.value(),len(self.target)-1))

    def play(self):
        self.offset=self.position.value()
        self.clock.start()
        self.timer.start()
        self.pause.setText('暂停')

    def toggle(self):
        if self.timer.isActive():
            self.timer.stop()
            self.pause.setText('继续')
        else:
            if self.position.value()==self.position.maximum():
                self.position.setValue(0)
            self.play()

    def pick(self,i):
        self.timer.stop()
        self.pause.setText('继续')
        self.position.setValue(i)

    def advance(self):
        i=min(self.position.maximum(),self.offset+self.clock.elapsed()//10)
        self.position.setValue(i)
        if i==self.position.maximum():
            self.timer.stop()
            self.pause.setText('再播放')

    def render(self,i):
        if not self.target:
            return
        self.plot.cursor=i
        self.plot.update()
        self.stamp.setText(f'{i/100:.2f} s')
        first=self.initial if self.change==0 else self.target[i]
        self.pose(0,first)
        self.values[0].setText(f'{self.axis.currentText()} {first:+.1f}°   '+('初始倾角，目标 0°' if self.change==0 else self.source))
        for j,r in enumerate(self.runs,1):
            a,p,ii,d,u=r.terms[i]
            self.pose(j,a)
            self.values[j].setText(f'{a:+.1f}°    输出 {u:+.1f}    误差 {self.target[i]-a:+.1f}°\n'
                                   f'P {p:+.1f}    I {ii:+.1f}    D {d:+.1f}')
            self.values[j].setToolTip(f'P {p:.2f}    I {ii:.2f}    D {d:.2f}')
