"""输入为接收机读数，所有运算都在本地。"""
from statistics import median, pstdev
from dataclasses import dataclass, field
from itertools import pairwise
from timing import gap_indices, RC_TIMEOUT

NAMES = ['横滚', '俯仰', '油门', '偏航', '三档开关', '辅助 6', '辅助 7', '辅助 8']
FIELDS = ('MIN', 'TRIM', 'MAX', 'DZ', 'REV')


def calibration(params, ch):
    defaults = (1000, 1000 if ch == 3 else 1500, 2000, 10, 1)
    keys = [f'RC{ch}_{name}' for name in FIELDS]
    values = [params.get(k, d) for k, d in zip(keys, defaults)]
    low, mid, high, dz, rev = values
    valid = (500 <= low < high <= 2500 and 0 <= dz < high-low
             and rev in (-1, 1) and (ch == 3 or low+dz < mid < high-dz))
    if not valid:
        return defaults, '参数异常，采用参考值'
    return values, '参数完整' if all(k in params for k in keys) else '参数缺失，含参考值'


def normalized(x, ch, cal, *, steps=None):
    """普通调用只返回数值。查看单帧时传入空列表，沿实际执行分支记录算式。"""
    low, mid, high, dz, rev = cal
    if ch == 5:
        left, right = (low+mid)/2, (mid+high)/2
        gear = -1 if x < left else 1 if x > right else 0
        if steps is not None:
            steps.append(f'({low:g} + {mid:g}) / 2 = {left:g}，({mid:g} + {high:g}) / 2 = {right:g}。')
            steps.append(f'中档含两端。分区值 {gear} 乘方向 {rev:+g}，逻辑档位 {int(gear*rev)}。')
        return int(rev)*gear
    if ch == 3:
        ratio = max(0, min(1, (x-low-dz)/(high-low-dz)))
        if steps is not None:
            direction = '正向，直接取该值' if rev == 1 else '反向，用 1 减去该值'
            steps.append(f'中位不参与。下限 {low:g} + 死区 {dz:g} = {low+dz:g}，上限 {high:g}。')
            steps.append(f'{x-low-dz:g} / {high-low-dz:g} 限在 0～1 后为 {ratio:.4f}。{direction}。')
        return ratio if rev == 1 else 1-ratio
    if steps is not None:
        steps.append(f'偏差 {x:g} − {mid:g} = {x-mid:g} μs，死区为 ±{dz:g} μs。')
    if abs(x-mid) <= dz:
        if steps is not None:
            steps.append('落在死区内或恰好压线，输出 0。')
        return 0
    edge = mid+dz if x > mid else mid-dz
    span = high-edge if x > mid else edge-low
    ratio = max(-1, min(1, (x-edge)/span))
    if steps is not None:
        if x > mid:
            steps.append(f'右边界 {mid:g} + {dz:g} = {edge:g}，有效量程 {high:g} − {edge:g} = {span:g}。')
        else:
            steps.append(f'左边界 {mid:g} − {dz:g} = {edge:g}，有效量程 {edge:g} − {low:g} = {span:g}。')
        steps.append(f'({x:g} − {edge:g}) / {span:g} = {x-edge:g} / {span:g}，限在 ±1 后为 {ratio:.4f}，再乘方向 {rev:+g}。')
    return rev * ratio


def explain_input(x, ch, cal, trial):
    """原值与试算走同一个归一化函数。返回用于阅读的分段说明。"""
    if x is None:
        return [('本帧无法计算', ['缺值表示未收到有效脉宽。保留空位，不用数值零补齐。'])]
    result = []
    for title, params in [('原参数', cal), ('本地试算', trial)]:
        lines = []
        if params is None:
            lines.append('试算参数越界，请检查中位与死区。')
        else:
            value = normalized(x, ch, params, steps=lines)
            title += f'    →    档位 {value:g}' if ch == 5 else f'    →    {value:+.4f}'
        result.append((title, lines))
    if ch == 5:
        state = '≥ 1500，Exp4 启用' if exp4_enabled(x) else '< 1500，Exp4 未启用'
        result.append(('独立判断使能', [f'{x:g} {state}。比较的是原始脉宽，试算中位不会改变它。']))
    return result


def trial_calibration(ch, cal, trim, dz):
    """有效时返回试算副本。油门从下限起算，三档开关不用死区。"""
    low, mid, high, _, rev = cal
    if ch == 3:
        trim = mid
    if ch == 5:
        dz = 0
    if dz >= high-low or ch != 3 and not low+dz < trim < high-dz:
        return None
    return low, trim, high, dz, rev


def exp4_enabled(x):
    """课程 Exp4 直接比较原始脉宽，不读取三档归一化结果。"""
    return x >= 1500


def crossings(values, gaps=()):
    return sum(exp4_enabled(a) != exp4_enabled(b)
               for i, (a, b) in enumerate(pairwise(values), 1) if i not in gaps)


def command_series(values, ch, cal, trial):
    original = [normalized(x, ch, cal) if x is not None else None for x in values]
    curves = [('原指令' if ch != 5 else '逻辑档位', original)]
    if ch == 5:
        curves.append(('Exp4 使能', [int(exp4_enabled(x)) if x is not None else None for x in values]))
    if trial and (ch != 5 or trial[1] != cal[1]):
        curves.append(('试算', [normalized(x, ch, trial) if x is not None else None for x in values]))
    return curves


@dataclass
class ChannelReview:
    ch: int
    notes: list[str] = field(default_factory=list)
    status: str = '待补测'
    center: float | None = None
    delta: float | None = None
    sigma: float | None = None
    coverage: float | None = None
    gears: tuple = ()
    minimum: int | None = None
    maximum: int | None = None
    quality: str = '参数完整'


def inspect_channel(xs, ch, cal, rest, swept, noise, *, start=0, focus='all', gaps=()):
    """start 为静置起点下标，rest 为点数。行程检查使用全段。"""
    low, mid, high, dz, _ = cal
    result = ChannelReview(ch)
    notes = result.notes
    valid = [x for x in xs if x is not None] if None in xs else xs
    if not valid:
        result.status = '无数据'
        notes.append('无有效脉宽，请检查接收机、广播数据和通道数量')
        return result
    result.minimum, result.maximum = min(valid), max(valid)
    missing = len(xs)-len(valid)
    # 先按帧号切片。先过滤空值会使窗口错位。
    window = xs[start:start+rest] if focus != 'travel' else []
    interrupted = any(start < i < start+len(window) for i in gaps)
    complete = len(window) == rest and rest >= 10 and None not in window and not interrupted
    if complete:
        result.status = '已检查' if swept else '仅静置'
        center, sigma = median(window), pstdev(window)
        result.center, result.sigma = center, sigma
        notes.append(f'静置 第 {start+1}～{start+rest} 帧  ·  中值 {center:g} μs，标准差 {sigma:.2f} μs')
        if ch in (1, 2, 4):
            delta = center-mid
            result.delta = delta
            if abs(delta) > dz:
                result.status = '需复核'
            verdict = '超出死区，请核对回中' if abs(delta) > dz else '在死区内'
            notes.append(f'中位偏差 {delta:+g} μs，死区 ±{dz:g} μs，{verdict}')
        if ch == 3:
            notes.append(f'距校准下限 {center-low:+g} μs，请结合实际油门位置判断')
        if sigma > noise:
            result.status = '需复核'
            notes.append(f'波动超过 {noise:g} μs，请复核静置条件和接收链路')
    elif interrupted:
        notes.append(f'静置窗口内接收间隔超过 {RC_TIMEOUT} s，请在同一连续区段内重新选取')
    elif None in window:
        notes.append('静置窗口有缺值，暂停该窗口的偏移与抖动判断')
    elif focus != 'travel':
        notes.append('静置段未指定或不足，请选择至少 10 点且不越过记录末尾')
    if ch == 5 and complete:
        count = crossings(window)
        notes.append(f'Exp4 门限 1500 μs，静置段跨越 {count} 次')
        if count:
            result.status = '需复核'
            notes.append('静置时跨越使能门限，请检查中档稳定性')
    if missing:
        result.status = '有缺值'
        notes.append(f'全段有 {missing} 个缺值，跳过全程判断')
        return result
    if ch == 5:
        states = sorted({normalized(x, ch, cal) for x in xs})
        result.gears = tuple(states)
        gears = ' / '.join(f'{s:g}' for s in states)
        if focus == 'rest':
            notes.append(f'静置段已见档位 {gears}')
        else:
            notes.append(f'已见档位 {gears}，Exp4 门限全段跨越 {crossings(xs, gaps)} 次'
                         + ('（跳过断流处）' if gaps else ''))
        if swept and len(states) < 3:
            result.status = '需复核'
            notes.append('三档未集齐，请核对开关映射')
    elif focus == 'rest':
        return result
    elif swept and len(xs) >= 10:
        span = high-low
        coverage = (result.maximum-result.minimum)/span
        result.coverage = coverage
        notes.append(f'行程跨度 {coverage:.1%}，实测 {result.minimum} ～ {result.maximum} μs')
        if coverage < .05:
            result.status = '需复核'
            notes.append('通道疑似无响应，请核对映射并重新扫杆')
        elif result.minimum > low+.1*span or result.maximum < high-.1*span:
            result.status = '需复核'
            notes.append('端点覆盖不足，请复测两端并检查校准')
    else:
        notes.append('未确认全行程或样本不足，跳过行程判断')
    return result




def diagnose(xs, ch, cal, rest, swept, noise, *, start=0, focus='all', gaps=()):
    """单通道页面与模拟实验只需文字，总览还要用到数值字段。"""
    return inspect_channel(xs, ch, cal, rest, swept, noise, start=start, focus=focus, gaps=gaps).notes


def review(rec):
    cfg = rec['config']
    gaps = gap_indices(rec['times'])
    swept = set(cfg.get('swept_channels', []))
    if cfg['swept']:
        swept.add(cfg['channel'])
    results = []
    for ch in range(1, 9):
        cal, quality = calibration(rec['params'], ch)
        values = [row[ch-1] for row in rec['rows']]
        result = inspect_channel(values, ch, cal, cfg['rest'], ch in swept,
                                 cfg['noise'], start=cfg.get('rest_start', 0), gaps=gaps)
        result.quality = quality
        if quality != '参数完整' and result.status not in ('无数据', '有缺值'):
            result.status = '参考值'
        results.append(result)
    return results
