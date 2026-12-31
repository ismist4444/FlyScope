"""在上位机拟合磁场。原始数据和飞控姿态从不被校正值覆盖。"""
import json
from pathlib import Path
from math import sin,cos,radians,degrees,atan2,hypot
import numpy as np
from PySide6.QtCore import Qt,QTimer,QPointF
from PySide6.QtGui import QPainter,QPen,QColor
from PySide6.QtWidgets import QWidget,QSlider,QFileDialog,QSizePolicy
from widgets import line,card,label,button,Plot
from ellipsoid import fit
from telemetry import at_time

def heading(field,angles):
    # 绕 X 和 Y 摆平磁场，再求相对磁北的航向。不做地磁偏角修正。
    r,p=map(radians,angles[:2])
    x,y,z=field
    north=x*cos(p)+(y*sin(r)+z*cos(r))*sin(p)
    east=y*cos(r)-z*sin(r)
    if hypot(north,east)<1e-6 or abs(cos(p))<.1:
        return None
    return degrees(atan2(-east,north))%360

class Cloud(QWidget):
    def __init__(self,ink):
        super().__init__()
        self.ink=ink
        self.angle=30
        self.points=None
        self.setMinimumSize(260,155)
        self.setSizePolicy(QSizePolicy.Expanding,QSizePolicy.Expanding)

    def paintEvent(self,event):
        p=QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        if self.points is None:
            p.setPen(QColor('#627589'))
            p.drawText(self.rect(),Qt.AlignCenter,'等待拟合')
            return
        p.translate(self.width()/2,self.height()/2)
        a=radians(self.angle)
        view=np.array([[cos(a),-sin(a),0],[.42*sin(a),.42*cos(a),-.9075]])
        size=min(self.width(),self.height())*.39
        def project(data):
            return [QPointF(x,y) for x,y in (data@view.T)*size]
        p.setPen(QPen(QColor('#ccdce4'),1))
        for pt,name in zip(project(np.eye(3)*1.18),'XYZ'):
            p.drawLine(-pt,pt)
            p.drawText(pt,name)
        u,v=np.mgrid[0:2*np.pi:55j,-np.pi/2:np.pi/2:11j]
        mesh=np.stack((np.cos(u)*np.cos(v),np.sin(u)*np.cos(v),np.sin(v)),axis=-1)
        p.setPen(QPen(QColor('#b4c8d6'),.8))
        for curve in [*mesh[::6],*mesh.transpose(1,0,2)[1::2]]:
            p.drawPolyline(project(curve@self.surface.T+self.center))
        p.setPen(QPen(QColor(self.ink),2))
        p.drawPoints(project(self.points))
        p.setPen(QPen(QColor('#e65a28'),6))
        p.drawPoint(project(self.center[None,:])[0])

class MagPage(QWidget):
    def __init__(self,monitor):
        super().__init__()
        self.monitor=monitor
        self.record=None
        self.count=label('','title')
        self.status=label()
        self.status.setWordWrap(True)
        self.heading=label('','muted')
        self.result=None
        self.export=button('导出校正矩阵',self.save)
        self.export.setEnabled(False)
        self.before,self.after=Cloud('#5166bd'),Cloud('#008a83')
        self.angle=QSlider(Qt.Horizontal)
        self.angle.setRange(-180,180)
        self.angle.setValue(30)
        self.angle.valueChanged.connect(self.rotate)
        self.plot=Plot()
        self.plot.setMinimumHeight(130)
        panes=line(card(label('校正前  /  拟合椭球','title'),self.before),
                   card(label('校正后  /  单位球','title'),self.after))
        panes.setStretch(0,1)
        panes.setStretch(1,1)
        self.setLayout(line(card(line(self.count,None,button('拟合当前记录',self.compute,True),self.export),
                                 self.status),panes,card(line('旋转视角',self.angle,None,self.heading),
                                 self.plot,label('横轴为采集时间（秒） ·  模长按各自均值归一化  ·  仅电脑试算，未修改 Pixhawk','muted')),vertical=True))
        self.layout().setStretch(1,3)
        self.layout().setStretch(2,2)
        self.timer=QTimer(self)
        self.timer.setInterval(250)
        self.timer.timeout.connect(self.refresh)

    def showEvent(self,event):
        super().showEvent(event)
        self.refresh()
        self.timer.start()

    def hideEvent(self,event):
        self.timer.stop()
        super().hideEvent(event)

    def rotate(self,value):
        for w in (self.before,self.after):
            w.angle=value
            w.update()

    def clear(self):
        self.result=None
        self.export.setEnabled(False)
        self.export.setText('导出校正矩阵')
        for w in (self.before,self.after):
            w.points=None
            w.update()
        self.heading.clear()
        self.plot.show_data([],[],'')
        self.status.setText('手持空架，多方向旋转并倒扣斜转，尽量远离金属与磁铁。也可打开“实板 · 倾斜与磁场”样本。')

    def refresh(self):
        m=self.monitor
        if self.record is not m.record:
            self.record=m.record
            self.clear()
        rows=self.record.get('streams',{}).get('mag',[])
        self.count.setText(f'磁力计  /  {len(rows):,} 帧   '+('采集中' if m.live else '记录'))
        if not rows and m.live:
            self.heading.setText('等待磁场报文，静置也应有帧。请检查心跳与订阅。')
        elif rows and self.result is None:
            self.heading.setText('最新 XYZ   '+' / '.join(f'{x:.1f}' if x is not None else '—' for x in rows[-1][1:]))
        elif not rows:
            self.heading.clear()
        if self.result is None:
            return
        t=m.stamp+m.live_clock.elapsed()/1000 if m.live else m.now
        snap=at_time(self.record,t)
        a,b=snap['attitude'],snap['mag']
        text='无同步磁航向'
        if a and b and None not in a+b and max(snap['age']['mag'],snap['age']['attitude'])<.5 and abs(snap['age']['mag']-snap['age']['attitude'])<.12:
            raw=heading(b,a)
            fixed=heading(self.result.apply(b),a)
            if raw is not None and fixed is not None:
                text=f'{t:.1f} s   磁航向试算  {raw:.1f}° → {fixed:.1f}°'
        self.heading.setText(text)
        self.heading.setToolTip('用同步横滚、俯仰进行倾斜补偿。未修正磁偏角，不作为真实航向精度依据。')

    def compute(self):
        self.refresh()
        self.clear()
        rows=self.record.get('streams',{}).get('mag',[])
        try:
            if not rows:
                raise ValueError('未收到磁场。PX4 需要 HIGHRES_IMU 更新三轴磁场，旧版 ArduPilot 请勾选 USB 临时订阅。')
            data=np.array(rows,dtype=float)
            raw=data[:,1:]
            result=fit(raw)
        except ValueError as e:
            self.status.setText('无法拟合  ·  '+str(e))
            return
        self.result=result
        fixed=result.apply(raw)
        scale=np.linalg.norm(raw,axis=1).mean()
        for w,points,center,surface in [(self.before,raw/scale,result.offset/scale,np.linalg.inv(result.matrix)/scale),
                                        (self.after,fixed,np.zeros(3),np.eye(3))]:
            w.points=points[::max(1,len(points)//3000)]
            w.center=center
            w.surface=surface
            w.update()
        def norm(x):
            r=np.linalg.norm(x,axis=1)
            return (r/r.mean()).tolist()
        self.plot.show_data(data[:,0].tolist(),[('原始',norm(raw)),('校正',norm(fixed))],'倍')
        off=' / '.join(f'{v:.1f}' for v in result.offset)
        self.status.setText(f'拟合快照 {result.n} 帧    球面覆盖 {result.coverage}%    留出样本模长变异系数 {result.before:.2f}% → {result.after:.2f}%    偏移 {off}')
        self.status.setToolTip('每五帧留出一帧，未参与拟合。100 个球面方向中 25° 内有样本的占比为覆盖率。')
        self.export.setEnabled(True)
        self.refresh()

    def save(self):
        self.refresh()
        if self.result is None:
            return
        path=QFileDialog.getSaveFileName(self,'导出磁场校正','FlyScope-mag.json','JSON (*.json)',options=QFileDialog.DontConfirmOverwrite)[0]
        if path:
            try:
                with Path(path).open('x',encoding='utf8') as f:
                    json.dump(self.result.export(),f,indent=2)
                self.export.setText('已导出 · 再导出')
            except OSError as exc:
                self.status.setText(f'导出失败，请换新文件名。{exc}')
