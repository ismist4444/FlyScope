"""飞控多路数据用电脑接收时间对齐，不对空档插值。时间为秒，轴序为 X、Y、Z。"""
from bisect import bisect_right
from dataclasses import dataclass
from itertools import pairwise
from math import hypot
from operator import itemgetter
from statistics import fmean
from records import WIDTHS
from timing import RC_TIMEOUT

STAMP = itemgetter(0)
HEARTBEAT_TIMEOUT = 3
HIL_ENABLED = 32  # MAV_MODE_FLAG_HIL_ENABLED。16 是 STABILIZE_ENABLED。
SAFETY_ARMED = 128
G = 9.80665


def ch5_color(us):
    """按本组开关的三档区间查参考色，未确认板端状态或灯光反馈。"""
    if us is not None:
        for center, color in ((1000, '蓝'), (1500, '青'), (2000, '紫')):
            if abs(us-center) <= 100:
                return color
    return ''


def at_time(rec, now):
    """每路只取当前时刻之前的最后一帧。过期值不参与状态显示。"""
    streams = rec.get('streams', {})
    result = {'age': {}}
    for key in WIDTHS:
        rows = streams.get(key, [])
        i = bisect_right(rows, now, key=STAMP)-1
        age = now-rows[i][0] if i >= 0 else None
        limit = HEARTBEAT_TIMEOUT if key == 'hb' else RC_TIMEOUT
        result['age'][key] = age
        result[key] = rows[i][1:] if age is not None and age <= limit else None
    times = rec.get('times') or []
    i = bisect_right(times, now)-1
    age = now-times[i] if i >= 0 else None
    result['age']['rc'] = age
    result['rc'] = rec['rows'][i] if age is not None and age <= RC_TIMEOUT else None
    if result['hb']:
        system, component, mode, _ = result['hb']
        status = '已解锁' if mode & SAFETY_ARMED else '已上锁'
        simulation = 'HIL' if mode & HIL_ENABLED else '未置 HIL 标志'
        result['mode'] = f'ID {system}/{component}   ·   {simulation}   ·   {status}'
    else:
        result['mode'] = '等待心跳' if result['age']['hb'] is None else '心跳过期，状态未知'
    return result


@dataclass(frozen=True)
class StillResult:
    level: str
    note: str
    mean: tuple = ()
    gravity: float | None = None
    count: int = 0


def still_check(rows, now, threshold=1.0):
    """取覆盖两秒的最近一段。零偏只能在操作者确认静置时作参考。"""
    end = bisect_right(rows, now, key=STAMP)
    if not end or now-rows[end-1][0] > .30:
        return StillResult('insufficient', '没有新鲜的 IMU 采样')
    start = bisect_right(rows, rows[end-1][0]-2+1e-9, hi=end, key=STAMP)-1
    if start < 0 or end-start < 10:
        return StillResult('insufficient', '等待连续两秒、至少 10 帧')
    segment = rows[start:end]
    if any(b[0]-a[0] > .30+1e-9 for a, b in pairwise(segment)):
        return StillResult('insufficient', '窗口内间隔超过 0.30 s，暂停静置检查')
    if any(None in row for row in segment):
        return StillResult('insufficient', '六轴缺值或本帧未更新，暂停静置检查')
    # 下列数值为本软件的课堂筛选条件，不是飞控的故障标准。
    norms = [hypot(*r[4:]) for r in segment]
    if any(abs(n-G) > 1 for n in norms):
        return StillResult('motion', '加速度模长偏离 1 g，暂停零偏估计')
    for i in (1, 2, 3):
        rates = [r[i] for r in segment]
        if max(map(abs, rates)) > 5 or max(rates)-min(rates) > 2:
            return StillResult('motion', '出现转动或明显波动，暂停零偏估计')
    gravity = fmean(norms)
    means = tuple(fmean(row[i] for row in segment) for i in (1, 2, 3))
    axes = '、'.join(name for name, value in zip('XYZ', means) if abs(value) > threshold)
    if axes:
        return StillResult('bias', f'{axes} 轴均值偏大，先确认静置再复测', means, gravity, len(segment))
    return StillResult('steady', '角速度均值在设定范围内', means, gravity, len(segment))


def outside_reference(pulse):
    """课堂用脉宽参考区间，端点计入。0 可能来自未用通道，单列统计。"""
    return pulse != 0 and not 1000 <= pulse <= 2000


@dataclass
class OutputStats:
    low: int | None = None
    high: int | None = None
    zeros: int = 0
    count: int = 0
    outside: int = 0
    first: float | None = None


def pwm_summary(rows):
    results = [OutputStats() for _ in range(8)]
    for row in rows:
        for item, value in zip(results, row[1:]):
            if value == 0:
                item.zeros += 1
                continue
            item.count += 1
            if item.low is None or value < item.low:
                item.low = value
            if item.high is None or value > item.high:
                item.high = value
            if outside_reference(value):
                item.outside += 1
                if item.first is None:
                    item.first = row[0]
    return results


def time_bounds(rec):
    series = [s for s in rec.get('streams', {}).values() if s]
    if rec.get('rgb'):
        series.append(rec['rgb'])
    times = rec.get('times') or []
    earliest = [s[0][0] for s in series]
    latest = [s[-1][0] for s in series]
    if times:
        earliest.append(times[0])
        latest.append(times[-1])
    return min(earliest, default=0), max(latest, default=0)


def imu_source(rec):
    streams = rec.get('streams', {})
    return next((k for k in ('highres','scaled','raw') if streams.get(k)), 'scaled')


@dataclass(frozen=True)
class Notice:
    time: float
    kind: str
    text: str
    channel: int | None = None
    value: int | None = None


def alarm_events(rec, threshold=1.0, source=None):
    """找每类提示第一次出现的时刻。静置检查间隔约 0.2 s，输出逐帧检查。"""
    streams = rec.get('streams', {})
    events = []
    end = time_bounds(rec)[1]
    heartbeats = streams.get('hb', [])
    for i, row in enumerate(heartbeats):
        following = heartbeats[i+1][0] if i+1 < len(heartbeats) else end
        deadline = row[0]+HEARTBEAT_TIMEOUT
        if following > deadline+.0005:
            events.append(Notice(deadline+.001, 'heartbeat', '心跳过期'))
            break
    for row in streams.get('pwm', []):
        axes = [j for j, pulse in enumerate(row[1:]) if outside_reference(pulse)]
        if axes:
            text = '、'.join(f'OUT{j+1} 为 {row[j+1]} μs' for j in axes)
            events.append(Notice(row[0], 'pwm', text+'，超出参考范围', axes[0], row[axes[0]+1]))
            break
    rows = streams.get(source or imu_source(rec), [])
    check_at = 0
    for row in rows:
        if row[0] >= check_at:
            result = still_check(rows, row[0], threshold)
            if result.level == 'bias':
                events.append(Notice(row[0], 'bias', result.note))
                break
            check_at = row[0]+.2-1e-9
    return sorted(events, key=lambda item: item.time)
