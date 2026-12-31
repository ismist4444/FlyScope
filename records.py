import csv
import json
import math
from datetime import datetime
from pathlib import Path

DATA = Path(__file__).resolve().parent / 'data'
SAMPLES = ('实验 1.3 · 校准前', '实板 · 右杆全行程', '实板 · 左杆与三档开关')
STREAM_LIMIT = 500000
WIDTHS = {'hb': 4, 'pwm': 8, 'highres': 6, 'scaled': 6, 'raw': 6, 'attitude': 3, 'mag': 3}


def has_telemetry(rec):
    return any(rows for key, rows in rec.get('streams', {}).items() if key != 'hb')


def sample(index):
    """每次从磁盘取一份新数据，避免修改共享对象。"""
    if index == 0:
        return example()
    filename = {1: 'rc-right.json', 2: 'rc-left.json'}[index]
    rec = load(DATA/filename)
    rec['source'] = SAMPLES[index]
    return rec


def new_record(source):
    return dict(version=1, source=source, created=datetime.now().astimezone().isoformat(),
                rows=[], times=[], params={}, events=[],
                config=dict(channel=4, rest=0, swept=False, noise=5, trim=1500, dz=10,
                            gains=[9, 1.5, 3], recovery=True))


def example():
    rec = new_record('实验 1.3  /  校准前参数')
    with (DATA/'rc_capture.csv').open() as f:
        rec['rows'] = [list(map(int, row)) for row in csv.reader(f)]
    rec['times'] = None
    rec['params'] = json.loads((DATA/'before.json').read_text())
    rec['config'].update(rest=300, swept=True, swept_channels=[1,2,3,4,5], trim=1462)
    return rec


def validate(rec):
    def number(x, lo, hi):
        return type(x) in (float, int) and lo <= x <= hi and math.isfinite(x)

    def check(ok, field):
        if not ok:
            raise ValueError('无效字段 ' + field)

    check(isinstance(rec, dict) and rec.get('version') == 1, 'version')
    for k in ('source', 'created'):
        check(isinstance(rec[k], str), k)
    check(isinstance(rec['events'], list) and all(isinstance(x, str) for x in rec['events']), 'events')
    if 'rgb' in rec:
        check(isinstance(rec['rgb'],list) and len(rec['rgb'])<=10000,'RGB 记录')
        previous=0
        for entry in rec['rgb']:
            check(isinstance(entry,list) and len(entry)==2 and number(entry[0],previous,1e9)
                  and entry[1] in ('blue','green','red','off','release'),'RGB 指令')
            previous=entry[0]
    if 'archive' in rec:
        archive = rec['archive']
        check(isinstance(archive, dict) and isinstance(archive.get('file'), str)
              and 1 <= len(archive['file']) <= 255, '原始文件')
        check(type(archive.get('total')) is int and type(archive.get('accepted')) is int
              and 0 < archive['accepted'] <= archive['total'] <= 1000000, '原始报文数')
    rows, times = rec['rows'], rec['times']
    streams = rec.get('streams', {})
    check(isinstance(streams, dict) and streams.keys() <= WIDTHS.keys(), 'streams')
    if streams:
        check(times is not None and streams.get('hb'), '遥测时间与来源')
    total = 0
    for kind, series in streams.items():
        check(isinstance(series, list), kind)
        total += len(series)
        check(total <= STREAM_LIMIT, '遥测记录长度')
        previous = 0
        for frame in series:
            check(isinstance(frame, list) and len(frame) == WIDTHS[kind]+1, kind)
            check(number(frame[0], previous, 1e9), kind+' 时间')
            previous = frame[0]
            if kind in ('hb', 'pwm'):
                ceiling = 255 if kind == 'hb' else 65535
                check(all(type(v) is int and 0 <= v <= ceiling for v in frame[1:]), kind)
                if kind == 'hb':
                    check(frame[1:3] == series[0][1:3], '飞控来源')
            else:
                check(all(v is None or number(v, -1e6, 1e6) for v in frame[1:]), kind)
    if streams:
        first = streams['hb'][0][0]
        check(all(not series or series[0][0] >= first for series in streams.values()), '心跳前遥测')
    check(isinstance(rows, list) and len(rows) <= 500000 and (rows or has_telemetry(rec)), 'rows')
    for row in rows:
        check(isinstance(row, list) and len(row) == 8 and
              all(x is None or type(x) is int and 500 <= x <= 2500 for x in row), 'PWM')
    if times is not None:
        check(isinstance(times, list) and len(times) == len(rows)
              and all(number(x, 0, 1e9) for x in times) and times == sorted(times), 'times')
    check(isinstance(rec['params'], dict) and
          all(number(x, -1e6, 1e6) for x in rec['params'].values()), 'params')
    c = rec['config']
    check(isinstance(c, dict), 'config')
    if 'monitor' in c:
        m = c['monitor']
        check(isinstance(m, dict) and type(m.get('active')) is bool, 'monitor')
        check(type(m.get('view')) is int and 0 <= m['view'] <= 4, '遥测视图')
        check(type(m.get('channel')) is int and 0 <= m['channel'] < 8, '遥测通道')
        check(m.get('imu') in ('highres', 'scaled','raw'), 'IMU 来源')
        check(number(m.get('threshold'), .10, 5) and number(m.get('time'), 0, 1e9), '遥测阈值或时间')
    for key, lo, hi in [('channel',1,8), ('rest',0,500000), ('noise',1,100),
                        ('trim',500,2500), ('dz',0,400)]:
        check(type(c[key]) is int and lo <= c[key] <= hi, key)
    cursor, view = rec.get('cursor', 0), c.get('view', 0)
    start = c.get('rest_start', 0)
    check(type(start) is int and 0 <= start < 500000, 'rest_start')
    check(type(c.get('zoom', False)) is bool, 'zoom')
    check(type(c.get('display', 0)) is int and c.get('display', 0) in (0, 1), 'display')
    check(type(cursor) is int and 0 <= cursor < max(1, len(rows)), 'cursor')
    check(type(view) is int and 0 <= view <= 5 and (view != 3 or c.get('recovery')), 'view')
    for key, lo, hi in [('tilt', -90, 90), ('hold', 0, 20)]:
        check(number(c.get(key, 0), lo, hi), key)
    index = c.get('lab_cursor', 0)
    check(type(index) is int and 0 <= index <= 1200, 'lab_cursor')
    channels = c.get('swept_channels', [])
    check(isinstance(channels, list) and all(type(i) is int and 1 <= i <= 8 for i in channels), 'swept_channels')
    trials = c.get('trials', {})
    check(isinstance(trials, dict), 'trials')
    for key, pair in trials.items():
        check(key in {str(i) for i in range(1, 9)} and isinstance(pair, list) and len(pair) == 2
              and type(pair[0]) is int and 500 <= pair[0] <= 2500
              and type(pair[1]) is int and 0 <= pair[1] <= 400, 'trials')
    check(type(c['swept']) is bool and type(c['recovery']) is bool, 'mode')
    check(isinstance(c['gains'], list) and len(c['gains']) == 3 and
          all(number(x, 0, 50) for x in c['gains']), 'gains')
    ref = c.get('reference')
    check(ref is None or isinstance(ref, list) and len(ref) == 3 and
          all(number(x, 0, 50) for x in ref), 'reference')
    return rec


def save(path, rec):
    payload = json.dumps(validate(rec), ensure_ascii=False, allow_nan=False)
    with Path(path).open('x', encoding='utf8') as f:
        f.write(payload)


def load(path):
    return validate(json.loads(Path(path).read_text(encoding='utf-8-sig')))
