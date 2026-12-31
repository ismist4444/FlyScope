"""PID 工作区的只读汇总。设备快照、采集记录和本地模型各自标明来源。"""
from datetime import datetime
from html import escape
import json
from pathlib import Path
from PySide6.QtWidgets import (QWidget,QTableWidget,QTableWidgetItem,QHeaderView,
    QAbstractItemView,QFileDialog,QMessageBox)
from PySide6.QtCore import Qt
from board_pid import fmt,real32,mapping,version
import board_pid_page
from widgets import label,card,line,button,combo

def history(folder,device=None):
    entries=[]
    skipped=0
    for p in sorted((Path(folder)/'history').glob('PID_before_*.json'),reverse=True):
        try:
            item=json.loads(p.read_bytes())
            d=item['device']
            key=item['key']
            if (item['kind']!='change' or item['action'] not in ('写入','复原')
                    or type(item['verified']) is not bool or not isinstance(d['uid'],str)
                    or not isinstance(d['version'],int) or not isinstance(item['backup'],str)
                    or not isinstance(item['created'],str) or not isinstance(key,str)
                    or key not in {k for k,_,_ in mapping(d['family'])}):
                raise ValueError()
            old=real32(item['values'][key])
            new=real32(item['requested'])
            if item['verified'] and real32(item['readback'])!=new:
                raise ValueError()
            if device is not None and d!=device:
                continue
            entries.append([item['created'][:19].replace('T',' '),d['family']+' '+version(d)+' · '+d['uid'],
                item['action'],key,fmt(old),fmt(new),fmt(new) if item['verified'] else '未确认',
                (f'{(new/old-1)*100:+.2f}%' if old else '从零启用'),item['backup']])
        except (ValueError,TypeError,KeyError,IndexError,OSError,OverflowError):
            skipped+=1
    return entries,skipped

HEAD=['时间','设备与固件','操作','参数','原值','目标','读回','目标变化']
def telemetry(rec):
    s=rec.get('streams',{})
    hb=s.get('hb',[])
    status='无心跳记录'
    if hb:
        _,sys,comp,mode,_=hb[-1]
        status=f'ID {sys}/{comp} · '+('已解锁' if mode&128 else '已上锁')+(' · HIL' if mode&32 else '')
    metrics=[('遥控输入',len(rec['rows'])),('姿态',len(s.get('attitude',[]))),
             ('惯性测量',sum(len(s.get(k,[])) for k in ('raw','scaled','highres'))),
             ('磁场',len(s.get('mag',[]))),('PWM 输出',len(s.get('pwm',[])))]
    return status,metrics

def table(headers,rows):
    def row(values,tag):
        return '<tr>'+''.join(f'<{tag}>{escape(str(x))}</{tag}>' for x in values)+'</tr>'
    return '<table><thead>'+row(headers,'th')+'</thead><tbody>'+''.join(row(r,'td') for r in rows)+'</tbody></table>'

def plot(series):
    data=[v for _,ys in series for v in ys]
    lo,hi=min(data),max(data)
    span=max(hi-lo,.001)
    parts=['<svg viewBox="0 0 780 196" width="100%" role="img" aria-label="角度响应曲线">']
    for i in range(5):
        y=12+i*36
        parts.append(f'<path d="M62 {y}H770" stroke="#d6e5eb"/><text x="2" y="{y+5}">{hi-span*i/4:.1f}°</text>')
    for i,((name,ys),color) in enumerate(zip(series,('#8095ac','#00847b','#e07434'))):
        points=' '.join(f'{62+j*708/(len(ys)-1):.2f},{12+144*(hi-v)/span:.2f}' for j,v in enumerate(ys))
        parts.append(f'<polyline fill="none" stroke="{color}" stroke-width="2" points="{points}"/><text fill="{color}" x="{290+i*95}" y="187">{escape(name)}</text>')
    parts.append(f'<text x="62" y="187">0 s</text><text x="712" y="187">{(len(ys)-1)/100:g} s</text></svg>')
    return ''.join(parts)

def report(w,events,skipped):
    h=['''<!doctype html><html lang="zh"><meta charset="utf-8"><title>FlyScope · PID 调试报告</title>
<style>body{font:15px/1.65 "Microsoft YaHei",sans-serif;color:#14354a;margin:4% auto;width:91%;max-width:1080px}
header{padding:18px 24px;background:#112f43;color:white;border-left:7px solid #009486}
h1{margin:0}h2{color:#00766d;margin:26px 0 8px;border-bottom:2px solid #b9dcd9;break-after:avoid}
td,th{text-align:left;padding:6px 9px;border-bottom:1px solid #dae5ea;overflow-wrap:anywhere}th{background:#e3f2f0}
table{border-collapse:collapse;width:100%;font-size:13px}p{white-space:pre-wrap;overflow-wrap:anywhere}
svg,tr{break-inside:avoid}svg text{font:13px sans-serif}@page{size:A4;margin:14mm}
@media print{body{width:auto;font-size:10pt;margin:0}td,th{font-size:8pt;padding:4px}header{background:white;color:#112f43}}</style>
<header>FLYSCOPE &nbsp; / &nbsp; PIXHAWK<h1>PID 调试与综合诊断报告</h1>''',
       datetime.now().astimezone().isoformat(timespec='seconds'),'</header>']
    def text(t):
        h.append('<p>'+escape(str(t))+'</p>')
    q=w.board_pid
    # 本次报告中临时编号，保留跨行对应关系，不输出硬件序列号。
    aliases={}
    def device_name(uid):
        return aliases.setdefault(uid, f'设备 {len(aliases)+1}')
    h.append('<h2>01　实板参数快照</h2>')
    if q.data and q.connected_port:
        info=q.data['device']
        text(f"{info['family']} {version(info)} · {device_name(info['uid'])} · {q.connected_port} · {q.data['created']} · 读取时已上锁")
        text(q.status.text()+'。表内仅列出读取值，未提交的草稿不计入。')
        h.append(table(['轴向','控制环节','固件参数','读取值'],[(axis,f,k,fmt(q.data['values'][k]) if k in q.data['values'] else '未返回') for k,axis,f in mapping(info['family'])]))
    else:
        text('暂无可核对的已上锁实板快照。离线文件和上次失败前的数值未计入。')
    h.append('<h2>02　参数修改与读回</h2>')
    text(w.summary.scope.currentText()+' · 本机记录，独立于下方采集时段。未确认表示没有完成读回核验，不能据此判断是否写入。')
    if events:
        masked=[]
        for event in events:
            row=event[:8]
            label,_,uid=row[1].partition(' · ')
            row[1]=label+' · '+device_name(uid)
            masked.append(row)
        h.append(table(HEAD,masked))
    else:
        text('当前范围没有修改记录。')
    if skipped:
        text(f'有 {skipped} 条本地记录损坏，已跳过。')
    h.append('<h2>03　实验输入与反馈</h2>')
    r=w.rec
    status,counts=telemetry(r)
    text(f"{r['source']} · {r['created']}\n末帧心跳　{status}。记录可能来自样本或其他设备，不推定与参数快照同源。")
    h.append(table([n for n,_ in counts],[[f'{v} 帧' for _,v in counts]]))
    if r['rows']:
        text(w.title.text()+'　'+w.stats.text()+'\n'+w.notes.text())
    else:
        text('缺少遥控输入，无法判断摇杆范围。')
    if not counts[1][1]:
        text('无姿态反馈，无法从本记录评估实物响应。')
    h.append('<h2>04　俯仰闭环 · 本地模型</h2>')
    lab=w.lab
    cfg=lab.config()
    text(lab.mode.currentText()+'　Kp / Ki / Kd　'+' / '.join(f'{v:g}' for v in cfg['gains']))
    if cfg['recovery']:
        text(f"受限倾角 {cfg['tilt']:g}° · 持续 {cfg['hold']:g} s，扶正后比较积分处理")
    elif cfg['reference']:
        text(lab.info.text())
    text(lab.result.text()+'\n'+lab.detail.text())
    curves=[('目标',lab.a['target']),(lab.name,lab.a['pitch'])]
    if lab.b:
        curves.append((lab.other,lab.b['pitch']))
    h.append(plot(curves))
    h.append('<h2>05　抗扰与 A/B · 本地模型</h2>')
    d=w.duel
    if d.target and d.record is w.rec and hasattr(d,'run_gains'):
        text(f'{d.axis.currentText()} · {d.mode.currentText()} · {d.source} · 初值 {d.initial:.2f}°')
        h.append(table(['组别','Kp','Ki','Kd','均方根误差'],[[name,*g,f'{run.rms:.3f}°'] for name,g,run in zip('AB',d.run_gains,d.runs)]))
        text(d.stats.text())
        h.append(plot([('目标',d.target),('A',d.runs[0].angles),('B',d.runs[1].angles)]))
        text('按最近一次计算使用的增益绘制。稳定时间要求误差保持在 ±0.5° 内直至结束且至少持续 1 秒。')
    else:
        text('当前记录尚未完成 A/B 对照。')
    text('模型使用自身反馈。仿真结果不代表真实飞行性能，实板写后读回不验证掉电保存。')
    return ''.join(h)+'</html>'

class Summary(QWidget):
    def __init__(self,w):
        super().__init__()
        self.host=w
        self.scope=combo(['当前实板','本机全部设备'])
        self.scope.currentIndexChanged.connect(self.update_rows)
        self.title=label('','title')
        self.hint=label('','muted')
        self.hint.setWordWrap(True)
        self.rows=QTableWidget(0,len(HEAD))
        self.rows.setHorizontalHeaderLabels(HEAD)
        self.rows.setEditTriggers(QAbstractItemView.NoEditTriggers)
        self.rows.setSelectionBehavior(QAbstractItemView.SelectRows)
        self.rows.setSelectionMode(QAbstractItemView.SingleSelection)
        self.rows.verticalHeader().hide()
        self.rows.horizontalHeader().setSectionResizeMode(QHeaderView.ResizeToContents)
        self.rows.horizontalHeader().setSectionResizeMode(1,QHeaderView.Stretch)
        self.rows.horizontalHeader().setMinimumSectionSize(72)
        self.rows.setAlternatingRowColors(True)
        self.rows.setMinimumHeight(238)
        self.rows.setStyleSheet('QTableWidget{gridline-color:#dfeaec;alternate-background-color:#f3f8fa;selection-background-color:#cceeea;selection-color:#11374c} QHeaderView::section{background:#e9f2f4;padding:6px;border:none}')
        self.rows.currentCellChanged.connect(self.select)
        self.detail=label('','muted')
        self.detail.setWordWrap(True)
        self.detail.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.export=button('导出综合报告',self.save,True)
        self.setLayout(line(card(line(label('PID 修改历史','title'),self.scope,None,button('刷新',self.update_rows),self.export),self.hint),
            card(self.title,self.rows,self.detail),card(label('报告内容','title'),label('实板快照与修改记录　 /　遥控与传感器数据　 /　俯仰闭环　 /　抗扰 A/B 曲线','muted')),vertical=True))
        self.layout().setStretch(1,1)

    def update_rows(self,*args):
        q=self.host.board_pid
        info=q.data['device'] if q.connected_port else None
        all_devices=self.scope.currentIndex()==1
        self.events,self.skipped=history(board_pid_page.folder(),None if all_devices else info) if info or all_devices else ([],0)
        self.rows.setRowCount(0)
        self.rows.setRowCount(len(self.events))
        for i,event in enumerate(self.events):
            for j,t in enumerate(event[:8]):
                cell=QTableWidgetItem(t)
                cell.setToolTip(t)
                if j==6:
                    cell.setForeground(Qt.darkCyan if event[6]!='未确认' else Qt.darkRed)
                self.rows.setItem(i,j,cell)
        count=sum(e[6]!='未确认' for e in self.events)
        self.title.setText(f'{count} 项已核验　 ·　 {len(self.events)-count} 项未确认')
        self.hint.setText(('按时间倒序，逐项显示发送目标和读回值。' if all_devices or info else '先读取已上锁的飞控，或选择“本机全部设备”查看历史。')+ (f' 已跳过 {self.skipped} 条损坏记录。' if self.skipped else ''))
        self.export.setEnabled(not self.host.worker and not q.job)
        self.export.setToolTip('停止采集和参数通信后可导出 HTML，浏览器打印可保存 PDF。')
        if self.events:
            self.rows.setCurrentCell(0,0)
        else:
            self.detail.setText('从本版首次提交开始记录。历史为空时仍可导出当前实验。')

    def select(self,i,*args):
        if 0<=i<len(self.events):
            e=self.events[i]
            self.detail.setText(f'{e[3]}　{e[4]} → {e[5]}　 ·　 读回 {e[6]}　 ·　 写前备份 {board_pid_page.folder()/e[8]}')

    def save(self):
        if self.host.worker or self.host.board_pid.job:
            return
        self.update_rows()
        path=QFileDialog.getSaveFileName(self,'导出综合诊断报告',datetime.now().strftime('FlyScope-PID-%Y%m%d-%H%M%S.html'),'HTML (*.html)')[0]
        if path:
            try:
                Path(path).write_text(report(self.host,self.events,self.skipped),encoding='utf8')
                self.hint.setText('已导出，可用浏览器打印为 PDF　'+path)
            except OSError as exc:
                QMessageBox.warning(self,'导出失败',str(exc))
