"""用 ATTITUDE 欧拉角投影机体。没有姿态解时优先显示同一时刻的遥控输入。"""
from math import cos, sin, radians, tau
from PySide6.QtCore import Qt, QRectF, QPointF
from PySide6.QtGui import QColor, QPainter, QPen, QPolygonF
from PySide6.QtWidgets import QWidget, QSizePolicy


class BodyView(QWidget):
    def __init__(self):
        super().__init__()
        self.inputs = self.angles = None
        self.setMinimumHeight(124)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Expanding)

    def set_frame(self, angles, inputs):
        self.inputs = inputs
        self.angles = angles if angles and None not in angles else None
        self.update()

    def paintEvent(self, event):
        p = QPainter(self)
        p.setRenderHint(QPainter.Antialiasing)
        if self.angles:
            self.draw_pose(p)
        elif self.inputs:
            self.draw_input(p)
        else:
            p.setPen(QColor('#607988'))
            p.drawText(self.rect(), Qt.AlignCenter, '暂无可用的姿态或遥控数据')
        p.end()

    def draw_input(self, p):
        spacing = self.height()/5
        width = self.width()-96
        for i, value in enumerate(self.inputs[:5]):
            y = (i+.5)*spacing
            p.setPen(QColor('#436278'))
            p.drawText(QRectF(0, y-11, 42, 22), Qt.AlignVCenter, f'CH{i+1}')
            p.fillRect(QRectF(41, y-3, width, 6), QColor('#e1ebed'))
            if value is not None:
                length = width*max(0, min(1, (value-1000)/1000))
                p.fillRect(QRectF(41, y-3, length, 6), QColor('#00877d'))
                p.setPen(Qt.NoPen)
                p.setBrush(QColor('#00665e'))
                p.drawEllipse(QPointF(41+length, y), 4, 4)
            p.setPen(QColor('#17374b'))
            p.drawText(QRectF(self.width()-48, y-11, 46, 22), Qt.AlignVCenter | Qt.AlignRight,
                       '—' if value is None else str(value))

    def draw_pose(self, p):
        roll, pitch, yaw = map(radians, self.angles)
        scale = min(self.width(), self.height()*1.35)/4
        p.translate(self.width()/2, self.height()/2)

        def project(x, y, z=0, fixed=False):
            # 机体系为前、右、下。依次绕 X、Y、Z 旋转，再投影至固定观察平面。
            if not fixed:
                y, z = y*cos(roll)-z*sin(roll), y*sin(roll)+z*cos(roll)
                x, z = x*cos(pitch)+z*sin(pitch), z*cos(pitch)-x*sin(pitch)
                x, y = x*cos(yaw)-y*sin(yaw), x*sin(yaw)+y*cos(yaw)
            return QPointF(scale*(.94*y+.342*x), scale*(.88*z-.475*(.94*x-.342*y)))

        p.setPen(QPen(QColor('#e1ecef'), 1))
        for j in range(-3, 4):
            p.drawLine(project(-1.45, j*.46, fixed=True), project(1.45, j*.46, fixed=True))
            p.drawLine(project(j*.46, -1.45, fixed=True), project(j*.46, 1.45, fixed=True))
        for x in (1, -1):
            for y in (1, -1):
                p.setPen(QPen(QColor('#304e63'), max(4, scale*.11), Qt.SolidLine, Qt.RoundCap))
                p.drawLine(project(0,0), project(x,y))
                color = QColor('#00897d' if x > 0 else '#496580')
                p.setPen(QPen(color, 1.6))
                p.setBrush(QColor(0,139,128,36) if x > 0 else QColor(47,83,111,26))
                disk = QPolygonF([project(x+.42*cos(k*tau/32), y+.42*sin(k*tau/32), -.08)
                                  for k in range(32)])
                p.drawPolygon(disk)
                p.setBrush(color)
                p.drawEllipse(project(x,y,-.08), 3.5, 3.5)
        p.setPen(QPen(QColor('white'), 1.2))
        p.setBrush(QColor('#00857c'))
        p.drawPolygon(QPolygonF([project(x,y,-.16) for x,y in
                                  ((.82,0),(-.45,.46),(-.27,0),(-.45,-.46))]))
