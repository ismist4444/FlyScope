"""把可重复的单通道试验展示为两组曲线与诊断依据。"""
from PySide6.QtCore import Signal
from PySide6.QtWidgets import QFileDialog, QMessageBox
from faults import CASES, inject, evidence
from records import save
from widgets import QWidget, Plot, button, card, combo, label, line, spin


class FaultPage(QWidget):
    review = Signal(object)

    def __init__(self):
        super().__init__()
        self.kind = combo([case.name for case in CASES])
        self.amount = spin(0, 100)
        self.control = label()
        self.hint = label('', 'muted')
        self.origin = label('', 'muted')
        self.chart = Plot()
        self.before = label()
        self.after = label()
        for text in (self.before, self.after):
            text.setWordWrap(True)
            text.setMinimumHeight(82)
        self.inspect = button('在诊断页复查', lambda: self.review.emit(self.result))
        self.export = button('保存模拟副本', self.export_file, True)
        controls = card(line(label('离线故障注入', 'title'), self.kind, self.control, self.amount,
                             button('重置', self.select), None, self.inspect, self.export),
                        self.hint)
        graph = card(line(label('同一通道对照', 'title'), None, self.origin), self.chart)
        comparison = line(card(label('原始记录', 'title'), self.before),
                          card(label('模拟副本', 'title'), self.after))
        comparison.setStretch(0, 1)
        comparison.setStretch(1, 1)
        self.setLayout(line(controls, graph, comparison, vertical=True))
        self.kind.currentIndexChanged.connect(self.select)
        self.amount.valueChanged.connect(self.compute)
        self.select()

    def select(self):
        self.case = CASES[self.kind.currentIndex()]
        c = self.case
        self.control.setText(c.control)
        self.amount.blockSignals(True)
        self.amount.setRange(c.low, c.high)
        self.amount.setSuffix(' '+c.unit)
        self.amount.setValue(c.initial)
        self.amount.blockSignals(False)
        self.compute()

    def compute(self):
        original, self.result = inject(self.case, self.amount.value())
        a, baseline = evidence(original, self.case)
        b, experiment = evidence(self.result, self.case)
        count = sum(x != y for x, y in zip(a, b))
        self.hint.setText(self.case.hint+'    ·    仅修改内置样本副本，已改变 '+str(count)+' 点')
        self.before.setText('\n'.join(baseline))
        self.after.setText('\n'.join(experiment))
        ts = original['times']
        axis = range(1, len(a)+1) if ts is None else ts[:len(a)]
        unit = '序号' if ts is None else '接收时间 s'
        self.origin.setText(f"{original['source']}    /    CH{self.case.channel}    /    {len(a)} 点    /    {unit}")
        self.chart.show_data(axis, [('原始', a), ('注入后', b)], 'μs')

    def export_file(self):
        path = QFileDialog.getSaveFileName(self, '保存模拟副本', '模拟_'+self.case.name+'.json',
                                           '实验记录 (*.json)')[0]
        if path:
            try:
                save(path, self.result)
                self.hint.setText('已保存模拟副本，可通过打开记录重新分析。')
            except FileExistsError:
                QMessageBox.warning(self, '保留原记录', '请使用新文件名。')
            except (OSError, ValueError) as exc:
                QMessageBox.warning(self, '保存失败', str(exc))
