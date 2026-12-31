"""从飞控 ZYX 欧拉角选择连续的等价表示。原始报文始终保留。"""
from math import radians, cos, sin, acos, degrees
from timing import RC_TIMEOUT


def principal(degrees_value):
    """只保留当前方向。区间内的原值不重新取模，避免舍入误差。"""
    if degrees_value is None or -180 <= degrees_value < 180:
        return degrees_value
    return (degrees_value + 180) % 360 - 180


def quaternion(angles):
    r, p, y = (radians(a)/2 for a in angles)
    cr, cp, cy = cos(r), cos(p), cos(y)
    sr, sp, sy = sin(r), sin(p), sin(y)
    return (cr*cp*cy + sr*sp*sy, sr*cp*cy - cr*sp*sy,
            cr*sp*cy + sr*cp*sy, cr*cp*sy - sr*sp*cy)


def separation(a, b):
    dot = sum(x*y for x,y in zip(quaternion(a), quaternion(b)))
    return degrees(2*acos(min(1., abs(dot))))


def nearest(angles, last):
    r,p,y = angles
    def unwrap(triple):
        return [v + 360*round((old-v)/360) for v,old in zip(triple,last)]
    options = [unwrap(angles), unwrap((r+180,180-p,y+180))]
    result = min(options, key=lambda a: sum((u-v)**2 for u,v in zip(a,last)))
    if abs(abs(p)-90) < 1e-5:
        # 奇异点只能确定横滚、偏航的组合，保持上一帧偏航。
        result[0] += (last[2]-result[2]) * (1 if p>0 else -1)
        result[2] = last[2]
    return result


class Track:
    def __init__(self):
        self.rows = []
        self.jumps = []

    def sync(self, frames):
        for i in range(len(self.rows), len(frames)):
            t,*a = frames[i]
            if i and None not in a and None not in frames[i-1] and t-frames[i-1][0] <= RC_TIMEOUT:
                previous = frames[i-1][1:]
                turn = separation(a, previous)
                if turn >= 25 and t-frames[i-1][0] <= .2:
                    self.jumps.append((t,turn))
                a = nearest(a, self.rows[-1][1:])
            self.rows.append([t,*a])
