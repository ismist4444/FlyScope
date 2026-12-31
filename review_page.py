"""八路复查。只在用户打开此页时计算一次，避免边采集边反复汇总。"""
from pathlib import Path
from PySide6.QtCore import Qt, Signal, QSignalBlocker
from PySide6.QtGui import QColor
from PySide6.QtWidgets import QFileDialog, QMessageBox, QTableWidget, QTableWidgetItem, QHeaderView, QWidget
from analysis_rc import NAMES, review, calibration
from report import render
from timing import reception_summary
from widgets import button, card, label, line


class ReviewPage(QWidget):
    requested = Signal(int)

    def __init__(self):
        super().__init__()
        self.reports = []
        self.heading = label('', 'title')
        self.metadata = label('', 'muted')
        self.metadata.setWordWrap(True)
        self.timing = label('', 'muted')
        self.timing.setWordWrap(True)
        self.timing.setToolTip('同一批串口数据可能带有相同的电脑时间。接收间隔不能直接推断无线链路丢包。')
        self.table = QTableWidget(8, 8)
        self.table.setHorizontalHeaderLabels(
            ['通道', '最低～最高', '静置中值', '偏差', '标准差', '跨度 / 档位', '试算中位 / DZ', '检查范围'])
        self.table.setSelectionBehavior(QTableWidget.SelectRows)
        self.table.setSelectionMode(QTableWidget.SingleSelection)
        self.table.setEditTriggers(QTableWidget.NoEditTriggers)
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setMinimumSectionSize(27)
        self.table.verticalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.setAlternatingRowColors(True)
        self.table.setShowGrid(False)
        self.table.setStyleSheet("""
            QTableWidget { background: white; alternate-background-color: #f3f7fa;
                           border: none; selection-background-color: #d7f2ed; selection-color: #00665f }
            QHeaderView::section { background: #eaf0f5; border: none; padding: 8px 2px; color: #50657a }
            QTableWidget::item { border: none }
        """)
        self.title = label('', 'title')
        self.notes = label()
        self.notes.setWordWrap(True)
        self.notes.setMinimumHeight(91)
        self.open_channel = button('查看波形', self.jump, True)
        self.export_btn = button('导出实验报告', self.export)
        self.export_btn.setToolTip('生成含选中通道和闭环实验的本地 HTML，可在浏览器打印')
        self.feedback = label('', 'muted')
        self.actions = line(self.heading, None, self.feedback, self.export_btn)
        self.setLayout(line(card(self.actions, self.metadata, self.timing, self.table),
                            card(line(self.title, None, self.open_channel), self.notes), vertical=True))
        self.table.currentCellChanged.connect(self.describe)
        self.table.cellDoubleClicked.connect(self.jump)

    def show_record(self, rec):
        self.record = rec
        self.export_btn.setEnabled(bool(rec['rows']))
        self.feedback.clear()
        self.reports = review(rec)
        self.timing.setText(reception_summary(rec['times']))
        c = rec['config']
        start = c.get('rest_start', 0)
        segment = f"第 {start+1}～{start+c['rest']} 帧" if c['rest'] else '未指定'
        trials = dict(c.get('trials', {}))
        trials[str(c['channel'])] = [c['trim'], c['dz']]
        count = sum(item.status == '需复核' for item in self.reports)
        pending = sum(item.status in ('参考值', '待补测', '有缺值', '无数据') for item in self.reports)
        self.heading.setText(f'八路输入复查    ·    {count} 路需复核'
                             + (f'    ·    {pending} 路依据不足' if pending else ''))
        self.metadata.setText(f"静置窗口 {segment}    /    抖动阈值 {c['noise']} μs    /    "
                              "脉宽单位 μs    /    仅按原参数判断，试算不影响检查结果")
        with QSignalBlocker(self.table):
            self.table.clearContents()
            for item in self.reports:
                row = item.ch-1
                limits = f'{item.minimum}～{item.maximum}' if item.minimum is not None else '—'
                trial = trials.get(str(item.ch))
                trial_text = '—'
                if trial:
                    mid = '—' if item.ch == 3 else str(trial[0])
                    dz = '—' if item.ch == 5 else str(trial[1])
                    trial_text = f'{mid} / {dz}'
                cells = [f'CH{item.ch} {NAMES[row]}', limits,
                         '—' if item.center is None else f'{item.center:g}',
                         '—' if item.delta is None else f'{item.delta:+g}',
                         '—' if item.sigma is None else f'{item.sigma:.2f}',
                         f'{item.coverage:.1%}' if item.coverage is not None else
                         (' / '.join(f'{g:g}' for g in item.gears) or '—'),
                         trial_text, item.status]
                for col, value in enumerate(cells):
                    cell = QTableWidgetItem(value)
                    cell.setTextAlignment(Qt.AlignCenter)
                    cell.setToolTip(value)
                    if col == 7:
                        color = {'已检查':'#047567', '需复核':'#bd441c'}.get(value, '#586d81')
                        cell.setForeground(QColor(color))
                    self.table.setItem(row, col, cell)
            self.table.selectRow(c['channel']-1)
        self.describe()

    def describe(self):
        row = self.table.currentRow()
        if row < 0:
            return
        result = self.reports[row]
        self.title.setText(f'CH{row+1}   {NAMES[row]}    /    {result.quality}')
        self.notes.setText('\n'.join(result.notes))

    def jump(self):
        if self.table.currentRow() >= 0:
            self.requested.emit(self.table.currentRow()+1)

    def export(self):
        ch = self.table.currentRow()+1
        if ch <= 0:
            return
        path = QFileDialog.getSaveFileName(self, '导出实验报告', f'FlyScope-CH{ch}.html',
                                           '网页报告 (*.html)', options=QFileDialog.DontConfirmOverwrite)[0]
        if not path:
            return
        # 报告聚焦当前行。不能把上一个通道的试算值转给它。
        c = self.record['config']
        cal, _ = calibration(self.record['params'], ch)
        trials = dict(c.get('trials', {}))
        trials[str(c['channel'])] = [c['trim'], c['dz']]
        trim, dz = trials.get(str(ch), [round(cal[1]), round(cal[3])])
        config = dict(c, channel=ch, trim=trim, dz=dz, swept=ch in c['swept_channels'])
        try:
            html = render(dict(self.record, config=config))
            with Path(path).open('x', encoding='utf8') as f:
                f.write(html)
            self.feedback.setText(f'已导出 CH{ch} 报告')
            self.feedback.setToolTip(path)
        except FileExistsError:
            QMessageBox.warning(self, '保留已有报告', '请使用一个新文件名。')
        except OSError as error:
            QMessageBox.warning(self, '无法保存', str(error))
