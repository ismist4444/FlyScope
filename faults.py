"""故障注入只操作刚读出的内置样本，独立于串口与当前记录。"""
from copy import deepcopy
from dataclasses import dataclass
from analysis_rc import calibration, diagnose
from records import sample


@dataclass(frozen=True)
class Case:
    key: str
    name: str
    sample_id: int
    channel: int
    control: str
    unit: str
    low: int
    high: int
    initial: int
    hint: str


CASES = (
    Case('offset', '回中偏移', 1, 1, '偏移量', 'μs', -80, 80, 30,
         '移动开头 50 点。观察偏差绝对值何时超过死区。'),
    Case('jitter', '静置抖动', 1, 2, '扰动幅值', 'μs', 0, 30, 12,
         '对开头 50 点交替加减同一幅值，比较标准差与抖动阈值。'),
    Case('travel', '行程受限', 1, 1, '保留行程', '%', 0, 100, 60,
         '围绕校准中位压缩整段行程。将保留比例调到 0% 可模拟卡死。'),
    Case('switch', '开关门限', 0, 5, '每隔几帧升高 1 μs', '帧', 2, 30, 6,
         '在静置中档插入 1500 μs 脉冲。观察档位与 Exp4 使能判断的区别。'),
)


def inject(case, amount):
    """返回原始记录和带标记的实验副本，便于并排比较。"""
    if not case.low <= amount <= case.high:
        raise ValueError('试验参数越界')
    original = sample(case.sample_id)
    result = deepcopy(original)
    ch = case.channel
    cal, _ = calibration(original['params'], ch)
    mid = cal[1]
    config = result['config']
    rest = config['rest']
    config.update(channel=ch, trim=int(mid), dz=int(cal[3]), swept=True)
    for i, row in enumerate(result['rows']):
        x = row[ch-1]
        if case.key == 'travel':
            x = round(mid + (x-mid)*amount/100)
        elif i < rest:
            if case.key == 'offset':
                x += amount
            elif case.key == 'jitter':
                x += amount if i % 2 == 0 else -amount
            elif case.key == 'switch' and (i+1) % amount == 0:
                x += 1
        row[ch-1] = x
    description = f'模拟 · {case.name}   CH{ch}   {case.control} {amount} {case.unit}'
    result['source'] = description
    result['events'].append(description+'   原始来源 '+original['source'])
    result['cursor'] = next((i for i, (a, b) in enumerate(zip(original['rows'], result['rows']))
                             if a != b), 0)
    return original, result


def evidence(record, case):
    ch = case.channel
    cal, _ = calibration(record['params'], ch)
    cfg = record['config']
    values = [row[ch-1] for row in record['rows']]
    # 静置实验截取前段，避免正常扫杆淹没小幅变化
    sweep = case.key == 'travel'
    if not sweep:
        values = values[:cfg['rest']]
    notes = diagnose(values, ch, cal, cfg['rest'], sweep, cfg['noise'],
                     focus='travel' if sweep else 'rest')
    return values, notes
