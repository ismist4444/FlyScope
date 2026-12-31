"""以主机采样时刻驱动本地双轴演示。模型反馈和手动台架观测严格分开。"""
from bisect import bisect_right
from collections import deque
from PySide6.QtCore import QTimer, QElapsedTimer
from PySide6.QtWidgets import QWidget
from analysis_rc import calibration, normalized
from control import DT, PID
from lab import DEFAULT_GAINS
from body_view import BodyView
from telemetry import at_time, time_bounds
from widgets import button, card, combo, label, line, spin, Plot


class Axis:
    def __init__(self):
        self.angle = self.rate = 0.
        self.pid = PID(*DEFAULT_GAINS)

    def step(self, target, gains):
        self.pid.kp,self.pid.ki,self.pid.kd = gains
        # 与 control.simulate 同步，先记录本帧角度和控制量，再推进下一帧。
        before = self.angle
        u = self.pid.update(target-self.angle, self.rate)
        self.rate += (1.8*u-1.2*self.rate)*DT
        self.angle += self.rate*DT
        return before, self.pid.p, self.pid.i, self.pid.d, u


def command(rec, t, cal):
    times = rec.get('times') or []
    i = bisect_right(times,t)-1
    if i<0 or t-times[i] > .5:
        return
    rc = rec['rows'][i][:2]
    if None not in rc:
        return tuple(30*normalized(x,j,cal[j-1]) for j,x in enumerate(rc,1))


class Tracking(QWidget):
    def __init__(self, monitor):
        super().__init__()
        self.monitor = monitor
        self.record = None
        self.clock = QElapsedTimer()
        self.mode = combo(['遥控 CH1 / CH2','本地阶跃 ±15°'])
        self.axis = combo(['横滚','俯仰'])
        self.axis.setCurrentIndex(1)
        self.gains = [spin(0,50,True) for _ in DEFAULT_GAINS]
        self.status = label('', 'title')
        self.values = [label('', 'muted') for _ in range(3)]
        self.bodies = [BodyView() for _ in range(3)]
        titles = ['目标姿态','Pixhawk 姿态估计','PID 模型响应']
        self.titles = [label(t,'title') for t in titles]
        panels = line(*(card(t,b,v) for t,b,v in zip(self.titles,self.bodies,self.values)))
        for i in range(3):
            panels.setStretch(i,1)
        self.parts = label('', 'title')
        self.mag = label('', 'muted')
        self.plot = Plot()
        self.plot.setMinimumHeight(155)
        self.note = label('', 'muted')
        self.note.setWordWrap(True)
        self.restart = button('重新演示',self.reset)
        self.setLayout(line(card(line(self.mode,self.axis,None,'Kp',self.gains[0],
                           'Ki',self.gains[1],'Kd',self.gains[2],button('默认增益',self.defaults),self.restart),
                           line(self.status,None,self.mag)), panels,
                           card(self.parts,self.plot,self.note),vertical=True))
        self.layout().setStretch(2,1)
        self.defaults()
        self.mode.currentIndexChanged.connect(self.reset)
        self.axis.currentIndexChanged.connect(self.reset)
        self.timer = QTimer(self)
        self.timer.setInterval(40)
        self.timer.timeout.connect(self.tick)

    def defaults(self):
        for box,val in zip(self.gains,DEFAULT_GAINS):
            box.setValue(val)

    def showEvent(self,event):
        super().showEvent(event)
        self.reset()
        self.timer.start()

    def hideEvent(self,event):
        self.timer.stop()
        super().hideEvent(event)

    def reset(self):
        self.record = self.monitor.record
        if self.record is None:
            return
        self.live = self.monitor.live
        self.start,self.end = time_bounds(self.record)
        if self.live:
            self.start = self.live_time()
        self.clock.start()
        self.history = deque(maxlen=301)
        self.index = 0
        self.models = None
        self.tick()

    def live_time(self):
        return self.monitor.stamp + self.monitor.live_clock.elapsed()/1000

    def tick(self):
        m = self.monitor
        if self.record is not m.record or self.live != m.live:
            self.reset()
            return
        rec = self.record
        step = self.mode.currentIndex()
        elapsed = self.live_time()-self.start if self.live else self.clock.elapsed()/1000
        if not self.live and not step:
            elapsed = min(elapsed,self.end-self.start)
        end_index = max(0,int(elapsed/DT))
        if end_index-self.index > 100:
            self.models = None
            self.index = end_index
            self.history.clear()
        axis = self.axis.currentIndex()
        gains = tuple(w.value() for w in self.gains)
        settings = [calibration(rec['params'],j) for j in (1,2)]
        cal = [pair[0] for pair in settings]
        frames = rec.get('streams',{}).get('attitude',[])
        poses = frames
        for i in range(self.index,end_index+1):
            t = self.start+i*DT
            if step:
                target = [0.,0.]
                target[axis] = (0,15,0,-15)[(i//250)%4]
            else:
                target = command(rec,t,cal)
            j = bisect_right(poses,t,key=lambda row:row[0])-1
            actual = poses[j][1:] if j>=0 and t-poses[j][0]<=.5 and None not in poses[j] else None
            if step and not self.live:
                actual = None
            response = None
            if target is None:
                self.models = None
            else:
                if self.models is None:
                    self.models = [Axis(),Axis()]
                response = [model.step(goal,gains) for model,goal in zip(self.models,target)]
            self.last = target,actual,response
            if i%4==0 or not self.history:
                self.history.append((i*DT,target[axis] if target else None,
                                     actual[axis] if actual else None,response[axis][0] if response else None))
        self.index = end_index+1
        target,actual,response = self.last
        simulated = [v[0] for v in response] if response else None
        self.titles[0].setText('本地阶跃目标' if step else '遥控目标 · ±30°')
        for b,l,angles in zip(self.bodies,self.values,(target,actual,simulated)):
            # 三个视图对齐机头，隔离非受控的偏航自由度。
            b.set_frame([*angles[:2],0] if angles else None,None)
            l.setText(f'横滚 {angles[0]:z.1f}°    俯仰 {angles[1]:z.1f}°' if angles else '无同步数据')
        if response:
            value,p,integral,d,u = response[axis]
            self.parts.setText(f'{self.axis.currentText()}模型   误差 {target[axis]-value:+.1f}°    P {p:+.1f}    I {integral:+.1f}    D {d:+.1f}    输出 {u:+.1f}')
        else:
            self.parts.setText('缺少新鲜的 CH1 / CH2，模型暂停。可选择本地阶跃。')
        mode = '实时' if self.live else '本地' if step else '回放结束' if elapsed>=self.end-self.start else '回放'
        self.status.setText(f'{mode}   {elapsed:.1f} s   ·   100 Hz 教学模型')
        mag = at_time(rec,self.start+elapsed)['mag'] if self.live or not step else None
        self.mag.setText('磁场 XYZ    '+(' / '.join(f'{v:.1f}' if v is not None else '—' for v in mag) if mag else '暂无数据'))
        hint = '本地阶跃' if step else 'CH1 横滚、CH2 俯仰' + ('（含参考校准值）' if any(x[1]!='参数完整' for x in settings) else '')
        self.note.setText(hint+'。机头对齐，仅比较横滚和俯仰。实测来自飞控，模型只用自身反馈。增益仅在本页生效，不写飞控。')
        columns = list(zip(*self.history))
        self.plot.show_data(columns[0],list(zip(('目标','实测','模型'),columns[1:])),'°',wrap_angles=True)
