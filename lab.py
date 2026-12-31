"""闭环实验页。控件改变模型参数或观察位置，数值运算集中在 control.py。"""
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QPushButton, QSlider, QWidget

from control import metrics, response, experiment, interpret
from widgets import Plot, button, card, combo, label, line, spin

DEFAULT_GAINS = (9, 1.5, 3)
MOTORS = ('M1', 'M2', 'M3', 'M4')


class Lab(QWidget):
    def __init__(self):
        super().__init__()
        self.mode = combo(['目标阶跃   0 → 10°', '重新启用   积分对照'])
        self.gains = [spin(0, 50, True) for _ in range(3)]
        self.view = combo(['俯仰角', '积分状态', '四路混控', '清零后混控', 'PID 分量', '限幅前后'])
        self.tilt = spin(-90, 90, True)
        self.tilt.setValue(-85.74)
        self.tilt.setSuffix(' °')
        self.hold = spin(0, 20, True)
        self.hold.setValue(10)
        self.hold.setSuffix(' s')
        self.history = QWidget()
        history = line('受限角度', self.tilt, '持续', self.hold, None,
                       label('两组共同扶正至 0°，角速度归零，仅改变积分初值', 'muted'))
        history.setContentsMargins(0, 0, 0, 0)
        self.history.setLayout(history)
        self.reference = None
        self.pin = button('将当前增益设为对照', self.pin_gains)
        self.unpin = button('移除对照', self.clear_gains)
        self.info = label('', 'muted')
        self.comparison = QWidget()
        controls = line(self.pin, self.unpin, self.info, None)
        controls.setContentsMargins(0, 0, 0, 0)
        self.comparison.setLayout(controls)
        self.graph = Plot()
        self.result = label()
        self.detail = label('', 'muted')
        self.result.setWordWrap(True)
        self.detail.setWordWrap(True)
        self.cursor = QSlider(Qt.Horizontal)
        self.cursor.setRange(0, 1200)
        self.graph.selected.connect(self.cursor.setValue)
        self.position = label('', 'title')
        self.equation = label()
        self.motors = label('', 'muted')
        self.equation.setWordWrap(True)
        self.motors.setWordWrap(True)
        self.start_btn = button('起点', lambda: self.cursor.setValue(self.start))
        self.peak_btn = button('峰值', lambda: self.cursor.setValue(self.stats.peak_at))
        self.settle_btn = button('进入稳态带', lambda: self.cursor.setValue(self.stats.settled_at))
        self.settle_btn.setToolTip('当前组进入 ±0.5° 且一直保持到末尾，至少 1 秒')
        self.clip_btn = button('首次限幅', lambda: self.cursor.setValue(self.stats.first_clipped))
        self.explain_btn = QPushButton('本帧推导')
        self.form = line(self.mode, None, 'Kp', self.gains[0], 'Ki', self.gains[1],
                         'Kd', self.gains[2], button('默认增益', lambda: self.set_gains(DEFAULT_GAINS)))
        top = card(self.form, self.history, self.comparison)
        chart = card(line(label('闭环响应', 'title'), self.view, None,
                          label('单轴教学模型   /   100 Hz   /   时间 s', 'muted'), self.explain_btn),
                     self.graph,
                     line(self.start_btn, self.peak_btn, self.settle_btn, self.clip_btn, self.cursor, self.position),
                     self.equation, self.motors)
        self.setLayout(line(top, chart, card(self.result, self.detail), vertical=True))
        for box in [*self.gains, self.tilt, self.hold]:
            box.valueChanged.connect(self.compute)
        self.mode.currentIndexChanged.connect(self.mode_changed)
        self.view.currentIndexChanged.connect(self.draw)
        self.cursor.valueChanged.connect(self.show_frame)
        self.set_gains(DEFAULT_GAINS)
        self.cursor.setValue(self.start)

    def config(self):
        return dict(view=self.view.currentIndex(), recovery=self.recovery,
                    gains=[w.value() for w in self.gains], tilt=self.tilt.value(),
                    hold=self.hold.value(), lab_cursor=self.cursor.value(), reference=self.reference)

    def restore(self, cfg):
        self.reference = cfg.get('reference')
        for control, value in ((self.mode, int(cfg['recovery'])), (self.view, cfg.get('view', 0))):
            control.blockSignals(True)
            control.setCurrentIndex(value)
            control.blockSignals(False)
        for control, value in ((self.tilt, cfg.get('tilt', -85.74)), (self.hold, cfg.get('hold', 10))):
            control.blockSignals(True)
            control.setValue(value)
            control.blockSignals(False)
        self.set_gains(cfg['gains'])
        self.cursor.setValue(cfg.get('lab_cursor', self.start))

    def pin_gains(self):
        self.reference = [w.value() for w in self.gains]
        self.compute()

    def clear_gains(self):
        self.reference = None
        self.compute()

    def set_gains(self, values):
        for box, val in zip(self.gains, values):
            box.blockSignals(True)
            box.setValue(val)
            box.blockSignals(False)
        self.compute()

    def mode_changed(self):
        self.compute()
        self.cursor.setValue(self.start)

    def compute(self):
        self.recovery = bool(self.mode.currentIndex())
        self.start = 0 if self.recovery else 50
        self.history.setVisible(self.recovery)
        self.comparison.setVisible(not self.recovery)
        self.unpin.setEnabled(self.reference is not None)
        self.info.setText('对照 Kp / Ki / Kd    '+'  /  '.join(f'{x:g}' for x in self.reference)
                          if self.reference else '固定一组增益，再修改上方参数，比较两组阶跃响应。')
        cases = experiment(self.config())
        self.a = cases[0][2]
        self.b = cases[1][2] if len(cases) > 1 else None
        self.name = '保留' if self.recovery else '当前'
        self.other = '清零' if self.recovery else '对照'
        self.view.model().item(3).setEnabled(self.recovery)
        if not self.recovery and self.view.currentIndex() == 3:
            self.view.setCurrentIndex(2)
        self.result.setText(self.name+'    '+metrics(self.a, self.recovery) +
                            ('\n'+self.other+'    '+metrics(self.b, self.recovery) if self.b else ''))
        self.detail.setText(interpret(self.a, self.b, self.recovery))
        self.draw()

    def draw(self):
        index = self.view.currentIndex()
        self.current = self.b if index == 3 else self.a
        self.stats = response(self.current, self.recovery)
        self.settle_btn.setEnabled(self.stats.settled_at is not None)
        self.clip_btn.setVisible(self.stats.first_clipped is not None)
        if index < 2:
            key = ['pitch', 'I'][index]
            series = [(self.name, self.a[key])]
            if self.b:
                series.append((self.other, self.b[key]))
            if not index:
                series.append(('目标', self.a['target']))
        elif index == 4:
            series = [('比例 P', self.a['P']), ('积分 Ki·I', self.a['KiI']), ('微分 D', self.a['D'])]
        elif index == 5:
            series = [('限幅前', self.a['raw']), ('限幅后', self.a['u'])]
        else:
            series = [(k, self.current[k]) for k in MOTORS]
        self.graph.show_data(self.a['t'], series, ['角度 °','积分 °·s','指令','指令','分量','输出'][index])
        self.show_frame()

    def show_frame(self):
        """移动游标时只从已算好的轨迹取数，不重复仿真。"""
        i = self.cursor.value()
        t = self.current
        self.graph.cursor = i
        self.graph.update()
        self.position.setText(f"{t['t'][i]:.2f} s")
        group = '清零' if self.view.currentIndex() == 3 else self.name
        self.equation.setText(
            f"{group}    角度 {t['pitch'][i]:.3f}°     误差 {t['error'][i]:+.3f}°"
            f"      P {t['P'][i]:+.2f}    Ki·I {t['KiI'][i]:+.2f}    D {t['D'][i]:+.2f}"
            f"      →    输出 {t['u'][i]:+.2f}" +
            (f"（原值 {t['raw'][i]:+.2f}）" if t['raw'][i] != t['u'][i] else ''))
        values = '      '.join(f'{k}  {t[k][i]:.2f}' for k in MOTORS)
        self.motors.setText(f"{values}        累计误差  {t['I'][i]:.2f} °·s")
