"""每次锁存一次真实倾角或同一段指令。两组独立状态，使用同一个 100 Hz 时钟。"""
from bisect import bisect_right
from dataclasses import dataclass
from tracking import Axis,command
from analysis_rc import calibration
from control import DT

@dataclass
class Run:
    angles: list
    terms: list
    peak: float
    rms: float
    settled: float | None

def simulate_pair(target,initial,pair,change=None):
    results=[]
    for gains in pair:
        model=Axis()
        model.angle=initial
        values=[model.step(goal,gains) for goal in target]
        angles=[v[0] for v in values]
        errors=[a-b for a,b in zip(angles,target)]
        rms=(sum(e*e for e in errors)/len(errors))**.5
        settled=None
        peak=max(map(abs,errors))
        if change is not None:
            sign=1 if target[-1]>initial else -1
            peak=max(0,max(sign*e for e in errors[change:]))
            entered=1+max((i for i in range(change,len(target)) if abs(errors[i])>.5),default=change-1)
            if len(target)-1-entered>=100:
                settled=(entered-change)*DT
        results.append(Run(angles,values,peak,rms,settled))
    return results

def capture_angle(rec,t,axis):
    frames=rec.get('streams',{}).get('attitude',[])
    j=bisect_right(frames,t,key=lambda row:row[0])-1
    if j<0 or t-frames[j][0]>.5 or None in frames[j][1:3]:
        raise ValueError('没有新鲜姿态，请检查连接或把回放游标移到有效帧')
    if max(map(abs,frames[j][1:3]))>60:
        raise ValueError('请让机架接近水平，再沿所选轴倾斜 10～30°')
    angle=frames[j][axis+1]
    if abs(angle)<3:
        raise ValueError('所选轴倾角不足 3°，请抬起机头或机架一侧')
    return angle,frames[j][0]

def capture_rc(rec,t,axis):
    cal=[calibration(rec['params'],j)[0] for j in (1,2)]
    times=rec.get('times') or []
    if not times or t-times[0]<2:
        raise ValueError('至少需要两秒带时间的遥控记录')
    start=max(times[0],t-10)
    out=[]
    for i in range(round((t-start)/DT)+1):
        v=command(rec,start+i*DT,cal)
        if not v:
            raise ValueError('所选区间遥控数据中断，请重新录制')
        out.append(v[axis])
    return out
