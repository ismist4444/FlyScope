"""实板参数管理。独享串口的短任务，只有用户确认后才提交单项改动。"""
from pathlib import Path
from PySide6.QtCore import Qt,QThread,Signal,QStandardPaths
from PySide6.QtWidgets import (QWidget,QTableWidget,QTableWidgetItem,QHeaderView,QAbstractItemView,
                               QLineEdit,QFileDialog,QMessageBox)
from board_pid import Session,load_file,write_file,fmt,real32,version,snapshot,mapping,MULTI,recovery
from widgets import card,line,label,button
import serial


def folder():
    return Path(QStandardPaths.writableLocation(QStandardPaths.DocumentsLocation))/'FlyScope'/'PID'


class Transaction(QThread):
    def __init__(self,port,baud,change=None):
        super().__init__()
        self.port,self.baud,self.change=port,baud,change
        self.data=self.error=self.backup=None
        self.armed=None

    def run(self):
        session=None
        try:
            with serial.Serial(self.port,self.baud,timeout=.03,write_timeout=.5) as stream:
                session=Session(stream)
                device=session.identify()
                if not self.change:
                    values=session.read_all()
                elif len(self.change)==2:
                    values=session.restore(*self.change,folder())
                else:
                    values=session.apply(*self.change,folder())
                self.data=snapshot(device,values)
                self.armed=session.armed
        except Exception as exc:
            self.error=str(exc)
        finally:
            if session:
                self.backup=session.backup


class BoardPID(QWidget):
    busy=Signal(bool)

    def __init__(self,window):
        super().__init__()
        self.host=window
        self.job=self.data=self.connected_port=None
        self.draft={}
        self.restore_values={}
        self.blocked=False
        self.unresolved=set()
        self.capturing=False
        self.read=button('读取飞控',self.request,True)
        self.device=label('尚未读取','title')
        self.port=label('','muted')
        self.save=button('备份原值',lambda:self.save_json(False))
        self.export=button('保存草稿',lambda:self.save_json(True))
        self.load=button('导入备份 / 草稿',self.open_json)
        self.reset=button('撤销编辑',self.revert)
        self.apply_btn=button('写入选中项',self.confirm,True)
        self.restore_btn=button('一键复原',self.confirm_restore)
        self.restore_btn.setToolTip('恢复本机首次写入前的 PID，仅写回差异项。复原前显示清单。')
        self.status=label('未读取','muted')
        self.apply_btn.setStyleSheet('QPushButton#primary:disabled {background:#e7edf1;color:#728899;border-color:#d6e0e6}')
        self.apply_btn.setToolTip('先读取已上锁的多旋翼飞控，再选择一行并修改。每次只写选中项。')
        self.notice=label('先在“设备与记录”选端口，停止普通采集，再点“读取飞控”。也可以打开本地备份。')
        self.notice.setWordWrap(True)
        self.table=QTableWidget(0,6)
        self.table.setHorizontalHeaderLabels(['轴向','控制项','固件参数名','读取值','待写值','状态'])
        self.table.verticalHeader().hide()
        self.table.verticalHeader().setDefaultSectionSize(28)
        self.table.setMinimumHeight(265)
        self.table.setAlternatingRowColors(True)
        self.table.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.table.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.table.setSelectionMode(QAbstractItemView.SingleSelection)
        self.table.horizontalHeader().setSectionResizeMode(QHeaderView.Stretch)
        self.table.horizontalHeader().setSectionResizeMode(2,QHeaderView.ResizeToContents)
        self.table.currentCellChanged.connect(self.select)
        self.table.setStyleSheet('QTableWidget {gridline-color:#e3ecef; alternate-background-color:#f5f9fa;selection-background-color:#d5f1ed;selection-color:#11374c} QHeaderView::section {background:#e9f2f4;color:#214253;padding:5px;border:0}')
        self.field=label('选择参数','title')
        self.editor=QLineEdit()
        self.editor.setMaxLength(24)
        self.editor.setMaximumWidth(155)
        self.editor.setPlaceholderText('输入新值')
        self.editor.setStyleSheet('padding:6px;border:1px solid #92bfbf;border-radius:6px')
        self.editor.textEdited.connect(self.edit)
        self.diff=label('','muted')
        self.tip=label('角度外环 P 将姿态误差转换为目标角速度。内环 P、I、D 调节角速度。参数只适用于对应的飞控和固件。','muted')
        self.tip.setWordWrap(True)
        self.log=label('','muted')
        self.log.setWordWrap(True)
        self.log.setTextInteractionFlags(Qt.TextSelectableByMouse)
        cap=card(line(self.device,None,self.port,self.read),self.tip)
        middle=card(self.table,line(self.field,self.editor,self.diff,None,self.reset,self.apply_btn))
        foot=card(line(self.save,self.export,self.load,None,self.status,self.restore_btn),self.notice,self.log)
        self.setLayout(line(cap,middle,foot,vertical=True))
        self.layout().setStretch(1,1)
        window.ports.currentIndexChanged.connect(self.controls)
        window.rate.currentIndexChanged.connect(self.controls)
        self.controls()

    def selected(self):
        i=self.table.currentRow()
        return self.table.item(i,2).text() if i>=0 and self.table.item(i,2) else None

    def controls(self):
        port=self.host.ports.currentData()
        self.port.setText(f'{port or "请先选端口"}  /  {self.host.rate.currentText()}'+('  ·  请停止采集' if self.capturing else ''))
        free=self.job is None
        self.read.setEnabled(free and not self.capturing and bool(port))
        self.table.setEnabled(free)
        self.load.setEnabled(free)
        self.save.setEnabled(free and bool(self.connected_port))
        self.reset.setEnabled(free and bool(self.data))
        key=self.selected()
        valid=bool(self.data) and None not in self.draft.values()
        self.export.setEnabled(free and valid)
        self.editor.setEnabled(free and key in self.draft)
        allowed=(self.read.isEnabled() and port==self.connected_port and valid and key in self.draft
                 and self.data['device']['uid'] and self.data['device']['version']
                 and self.data['device']['vehicle'] in MULTI
                 and self.draft[key]!=self.data['values'][key])
        self.apply_btn.setEnabled(bool(allowed and not self.blocked))
        self.restore_btn.setEnabled(bool(self.read.isEnabled() and port==self.connected_port
                                         and self.restore_values and not self.blocked))

    def refresh_restore(self):
        self.restore_values={}
        self.blocked=True
        if not self.connected_port:
            self.status.setText('只读')
            return
        info=self.data['device']
        if (len(self.data['values'])!=12 or not info['uid'] or not info['version']
                or info['vehicle'] not in MULTI or any(k.endswith('_P') and v==0 for k,v in self.data['values'].items())):
            self.status.setText('无法确认可复原，仅允许读取')
            return
        try:
            original,self.restore_values=recovery(folder(),self.data)
        except (OSError,ValueError,RuntimeError) as exc:
            self.status.setText('复原受阻')
            self.notice.setText(str(exc))
            return
        self.blocked=False
        if self.restore_values:
            self.unresolved.add(info['uid'])
            self.status.setText(f'{len(self.restore_values)} 项待复原')
            self.log.setText('首次写入前备份  '+str(original))
        else:
            self.unresolved.discard(info['uid'])
            self.status.setText('无待复原项')

    def confirm_restore(self):
        if not self.restore_btn.isEnabled():
            return
        info=self.data['device']
        changes=self.restore_values.copy()
        lines=[f"{key}    {fmt(self.data['values'][key])} → {fmt(v)}" for key,v in changes.items()]
        message=(f"{info['family']} {version(info)}   {self.connected_port}   {info['uid']}\n\n"
                 +'\n'.join(lines)+'\n\n恢复到本轮首次写入前，清除未提交编辑。请确认无桨、动力断开、已上锁。'
                 '逐项写入，异常即停，可能部分完成。确认复原吗？')
        if QMessageBox.warning(self,'复原真实飞控 PID',message,QMessageBox.Yes|QMessageBox.No,QMessageBox.No)==QMessageBox.Yes:
            self.start((self.data,changes))

    def select(self,*args):
        key=self.selected()
        v=self.draft.get(key)
        self.field.setText(key or '选择参数')
        self.editor.setText(fmt(v) if v is not None else '')
        self.describe()

    def describe(self):
        key=self.selected()
        v=self.draft.get(key)
        if v is None:
            self.diff.setText('未读取' if key not in self.draft else '比例项须大于 0' if key.endswith('_P') else '请输入有效的非负数')
        else:
            old=self.data['values'][key]
            self.diff.setText('与基准一致' if v==old else f'{fmt(old)} → {fmt(v)}')
        self.controls()

    def edit(self,text):
        key=self.selected()
        if key not in self.draft:
            return
        try:
            value=real32(float(text))
            if value==0 and key.endswith('_P') and self.data['values'][key]!=0:
                raise ValueError()
        except (OverflowError,ValueError):
            value=None
        self.draft[key]=value
        self.fill(self.table.currentRow(),key)
        self.describe()

    def fill(self,i,key):
        old=self.data['values'].get(key)
        new=self.draft.get(key)
        state='未返回' if old is None else '输入无效' if new is None else '待修改' if new!=old else '一致'
        for j,text in enumerate([fmt(old) if old is not None else '—',fmt(new) if new is not None else '—',state],3):
            cell=QTableWidgetItem(text)
            if state=='待修改':
                cell.setForeground(Qt.darkCyan)
            elif state=='输入无效':
                cell.setForeground(Qt.red)
            self.table.setItem(i,j,cell)

    def populate(self,focus=None):
        info=self.data['device']
        rows=list(mapping(info['family']))
        self.table.blockSignals(True)
        self.table.setRowCount(len(rows))
        current=0
        for i,(key,axis,field) in enumerate(rows):
            if focus==key:
                current=i
            for j,text in enumerate([axis,field,key]):
                self.table.setItem(i,j,QTableWidgetItem(text))
            self.fill(i,key)
        self.table.setCurrentCell(current,0)
        self.table.blockSignals(False)
        self.select()

    def revert(self):
        self.draft=self.data['values'].copy()
        self.populate(self.selected())

    def request(self):
        if self.data and self.draft!=self.data['values']:
            if QMessageBox.question(self,'重新读取','重新读取会替换本页未保存的编辑。继续吗？',
                                    QMessageBox.Yes|QMessageBox.No,QMessageBox.No)!=QMessageBox.Yes:
                return
        self.start()

    def start(self,change=None):
        port=self.host.ports.currentData()
        if self.job or self.host.worker or not port:
            return
        self.notice.setText('正在核对原值、备份和写入，请保持连接。' if change else '正在识别固件并逐项读取，请保持连接。')
        self.log.clear()
        self.job=Transaction(port,int(self.host.rate.currentText()),change)
        self.job.finished.connect(self.done)
        self.busy.emit(True)
        self.controls()
        self.job.start()

    def done(self):
        job=self.job
        self.job=None
        self.last_read=None
        job.deleteLater()
        if job.backup:
            self.log.setText('写前备份  '+str(job.backup))
        if job.error:
            if job.backup and job.change:
                self.unresolved.add(job.change[0]['device']['uid'])
            self.connected_port=None
            self.refresh_restore()
            self.notice.setText(job.error+'。请重新读取核对，未自动重试写入。')
            self.device.setText('状态待核对 · 表内仅为历史值')
            self.controls()
            self.busy.emit(False)
            return
        self.data=job.data
        info=self.data['device']
        self.connected_port=job.port if not job.armed else None
        self.device.setText(f"{info['family']}  {version(info)}   /   {job.port}   ·   {len(self.data['values'])}/12   ·   "+('已解锁，只读' if job.armed else '读取时已上锁'))
        if job.change and len(job.change)==2:
            self.draft=self.data['values'].copy()
            self.notice.setText(f'已复原 {len(job.change[1])} 项，12 项读回与原值一致。断电保存需重启后再核对。')
            self.populate()
        elif job.change:
            _,key,value=job.change
            self.draft[key]=value
            self.notice.setText(f'{key} 已写入并回读 {fmt(value)}。断电保留需重启后再次读取确认。')
            self.populate(key)
        else:
            self.draft=self.data['values'].copy()
            self.populate()
            self.notice.setText('选中一行，在下方编辑。写入会修改飞控持久参数，不能套用仿真增益。')
            if not info['uid'] or not info['version'] or info['vehicle'] not in MULTI:
                self.notice.setText('未确认唯一设备标识、版本或多旋翼机型，仅开放本地操作。')
            self.log.setText('设备标识  '+(info['uid'] or '未知')+'    ·    '+self.data['created'][:19].replace('T',' ')+'    ·    未返回项不可写。')
        self.last_read=('最近读取　'+self.device.text()+'　 ·　 '+(info['uid'] or '标识未知')+
                        '　 ·　 '+self.data['created'][:19].replace('T',' '))
        self.device.setToolTip(info['uid'])
        self.refresh_restore()
        self.controls()
        self.busy.emit(False)

    def save_json(self,proposed):
        kind='draft' if proposed else 'backup'
        path=QFileDialog.getSaveFileName(self,'保存 PID 参数',f'PID_{kind}.json','JSON (*.json)',options=QFileDialog.DontConfirmOverwrite)[0]
        if not path:
            return
        try:
            write_file(path,snapshot(self.data['device'],self.draft if proposed else self.data['values'],kind))
            self.log.setText('本地保存完成  '+path)
        except (OSError,ValueError) as exc:
            self.log.setText(f'保存失败，请使用新文件名。{exc}')

    def open_json(self):
        path=QFileDialog.getOpenFileName(self,'打开 PID 备份或草稿','','JSON (*.json)')[0]
        if not path:
            return
        try:
            self.preview(load_file(path))
        except (ValueError,OSError,TypeError) as exc:
            self.notice.setText('无法导入  '+str(exc))

    def preview(self,data):
        if self.connected_port:
            if not data['device']['uid'] or data['device']!=self.data['device']:
                raise ValueError('设备或固件不同，请使用同一板卡和版本的备份')
            if not data['values'].keys()<=self.data['values'].keys():
                raise ValueError('备份包含尚未实读的参数，请先重新读取')
            self.draft={**self.data['values'],**data['values']}
        else:
            self.data=data
            self.draft=data['values'].copy()
            self.device.setText('本地文件 · '+data['device']['family']+' '+version(data['device']))
        self.populate(next((k for k,v in self.draft.items() if self.data['values'][k]!=v),None))
        self.notice.setText('已载入待写值，未发送。逐行确认要恢复的参数。' if self.connected_port else '仅离线预览。要恢复，请先读取实板，再导入同板备份。')
        self.log.setText('文件时间  '+str(data.get('created','')))

    def confirm(self):
        if not self.apply_btn.isEnabled():
            return
        key=self.selected()
        info=self.data['device']
        value=self.draft[key]
        old=self.data['values'][key]
        delta=f'变化 {(value/old-1)*100:+.2f}%' if old else '从零开始启用该项'
        message=(f"{info['family']} {version(info)}   {self.connected_port}   {info['uid']}\n\n"
                 f"{key}    {fmt(self.data['values'][key])} → {fmt(value)}\n\n"
                 f"{delta}。本次只写这一项，将影响真实飞控。请确认已上锁、无桨、断开动力。程序不判断增益是否适合飞行。"
                 "程序会先备份，写后读回。确认写入吗？")
        if QMessageBox.warning(self,'确认写入实板',message,QMessageBox.Yes|QMessageBox.No,QMessageBox.No)==QMessageBox.Yes:
            self.start((self.data,key,value))
