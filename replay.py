"""导入 MAVLink 报文，或按相对时间在内存中重建脱敏教学帧。没有串口接口。"""
from collections import Counter
from io import StringIO
import json
from pathlib import Path
from link import LinkState, mav
from records import new_record, validate, has_telemetry, STREAM_LIMIT
from timing import gap_indices

CAPTURE = Path(__file__).resolve().parent/'data'/'hil-demo.jsonl'


def demo_frames():
    """实测相对时序、状态、八路输入和输出。协议头与设备时钟为演示时生成。"""
    tx = mav.MAVLink(None, srcSystem=1, srcComponent=1)
    with CAPTURE.open(encoding='utf8') as source:
        for n, line in enumerate(source, 1):
            if n > 920 or len(line) > 256:
                raise ValueError('教学数据超出限制')
            row = json.loads(line)
            if not isinstance(row, list) or len(row) != 3:
                raise ValueError('教学帧格式异常')
            t, kind, values = row
            if (type(t) not in (int, float) or not 0 <= t <= 30
                    or not isinstance(values, list)
                    or not all(type(x) is int and 0 <= x <= 65535 for x in values)):
                raise ValueError('教学帧数值异常')
            if kind == 'hb' and len(values) == 2 and max(values) <= 255:
                msg = mav.MAVLink_heartbeat_message(2, 12, values[0], 0, values[1], 3)
            elif kind == 'rc' and len(values) == 8:
                msg = mav.MAVLink_rc_channels_message(round(t*1000), 8, *values, *([65535]*10), 255)
            elif kind == 'out' and len(values) == 8:
                msg = mav.MAVLink_servo_output_raw_message(round(t*1e6), 0, *values)
            else:
                raise ValueError('未知教学帧类型或通道数量')
            tx.seq = (n-1) % 256
            yield t, msg.pack(tx).hex()


def demo_stream():
    """用与用户 JSONL 报文相同的解析和校验流程处理重建帧。"""
    return StringIO(''.join(json.dumps(pair)+'\n' for pair in demo_frames()))


def packets(source, *, max_seconds=1e9, max_lines=1000000):
    """每行只能包含相对秒数和单条完整 MAVLink 十六进制报文。"""
    parser = mav.MAVLink(None)
    previous = 0
    for index, line in enumerate(iter(lambda: source.readline(1025), ''), 1):
        if index > max_lines or len(line) > 1024:
            raise ValueError(f'报文第 {index} 行超出长度或条数限制')
        try:
            pair = json.loads(line)
            if not isinstance(pair, list) or len(pair) != 2:
                raise ValueError('需要 [接收秒数, 十六进制报文]')
            seconds, raw = pair
            if type(seconds) not in (int, float) or not previous <= seconds <= max_seconds:
                raise ValueError('时间异常')
            data = bytes.fromhex(raw)
            msg = parser.parse_char(data)
            if msg is None or msg.get_msgbuf() != data or msg.get_type().startswith('UNKNOWN'):
                raise ValueError('帧不完整、帧数不对或类型未知')
        except (mav.MAVError, TypeError, ValueError, RecursionError) as exc:
            raise ValueError(f'报文第 {index} 行校验失败，{exc}') from exc
        yield seconds, msg
        previous = seconds


def import_capture(path):
    """通用原始记录只解析一次，沿用实时连接的首心跳和同源筛选。"""
    path = Path(path)
    demo = path.resolve() == CAPTURE.resolve()
    record = new_record(('原始报文重建 · 脱敏样本 · ' if demo else '原始报文 · ')+path.stem)
    streams = record['streams'] = {}
    link = LinkState()
    total = accepted = telemetry = 0
    with (demo_stream() if demo else path.open(encoding='utf-8-sig')) as source:
        for t, msg in packets(source):
            total += 1
            decoded = link.accept(msg, t)
            mag = link.magnetic(msg)
            if mag is not None:
                telemetry += 1
                if telemetry > STREAM_LIMIT:
                    raise ValueError('遥测数据超过 50 万帧')
                streams.setdefault('mag', []).append([t,*mag])
                if not decoded:
                    accepted += 1
            if not decoded:
                continue
            kind, values = decoded
            if kind == 'rc':
                if len(record['rows']) >= 500000:
                    raise ValueError('遥控数据超过 50 万帧')
                record['times'].append(t)
                record['rows'].append(values)
            elif kind == 'param':
                name, value = values
                record['params'][name] = value
            else:
                telemetry += 1
                if telemetry > STREAM_LIMIT:
                    raise ValueError('遥测数据超过 50 万帧')
                streams.setdefault(kind, []).append([t, *values])
            accepted += 1
    if not record['rows'] and not has_telemetry(record):
        raise ValueError('缺少飞控心跳或同源测量帧')
    record['archive'] = dict(file=path.name, total=total, accepted=accepted)
    record['events'] = [f'导入 {path.name} 共 {total} 条，按首个飞控心跳及支持的类型接纳 {accepted} 条。',
                        '时间来自主机接收时刻。记录只反映文件所保存的报文。']
    if demo:
        record['events'][1] = '保留台架相对时间、状态和八路数值，通信帧由程序重建。'
    record['events'].extend(link.warnings)
    return validate(record)


class Replay:
    def __init__(self):
        with demo_stream() as source:
            self.packets = list(packets(source, max_seconds=30, max_lines=920))
        if len(self.packets) != 920:
            raise ValueError('本节 30 秒演示需要完整的 920 条脱敏数据')
        self.reset()

    def reset(self):
        self.index = 0
        self.skipped = 0
        self.interrupt = False
        self.rows = []
        self.times = []
        self.streams = {}
        self.last_rc = None
        self.link = LinkState()
        self.counts = Counter()
        self.now = 0

    @property
    def accepted(self):
        return len(self.rows)

    @property
    def status(self):
        return self.link.status(self.now)

    def seek(self, seconds, interrupt=False):
        # 倒退或改变注入条件时，重新从第 0 秒累计，不能沿用未来的心跳。
        if seconds < self.now or interrupt != self.interrupt:
            self.reset()
        self.interrupt = interrupt
        self.now = seconds
        while self.index < len(self.packets):
            t, msg = self.packets[self.index]
            if t > seconds:
                break
            self.index += 1
            if interrupt and 10 <= t < 14:
                self.skipped += 1
                continue
            self.counts[msg.get_type()] += 1
            decoded = self.link.accept(msg, t)
            if decoded and decoded[0] == 'rc':
                self.last_rc = decoded[1]
                self.rows.append(self.last_rc)
                self.times.append(t)
            elif decoded and decoded[0] != 'param':
                kind, values = decoded
                self.streams.setdefault(kind, []).append([t, *values])


def board_record():
    """实采文件中没有 IMU 或姿态消息，不用其他实验的数字补齐。"""
    demo = Replay()
    demo.seek(30)
    rec = new_record('实采 · Pixhawk HIL 台架')
    rec.update(rows=demo.rows, times=demo.times, streams=demo.streams)
    rec['archive'] = dict(file=CAPTURE.name, total=len(demo.packets),
                          accepted=demo.accepted+sum(map(len, demo.streams.values())))
    rec['events'] = [
        f'脱敏样本 {CAPTURE.name}，30 秒。按原相对时序重建帧，并按首个飞控心跳筛选来源。',
        f"遥控 {demo.counts['RC_CHANNELS']} 条，接纳 {demo.accepted} 条。",
        f"输出 {demo.counts['SERVO_OUTPUT_RAW']} 条，接纳 {len(demo.streams.get('pwm', []))} 条。",
        '旧录制脚本未保存 IMU，文件也不含姿态或校准参数。输出为飞控上报值，未测量物理端口。']
    return rec


def gap_record():
    """重新回放一份副本，保持设备页的当前进度。文件没有 RC 参数，留空标为参考值。"""
    demo = Replay()
    demo.seek(30, interrupt=True)
    gaps = gap_indices(demo.times)
    if len(gaps) != 1:
        raise ValueError('演示文件未形成预期的单次接收间隔')
    after = next(iter(gaps))
    rec = new_record('模拟 · 实采报文断流')
    rec.update(rows=demo.rows, times=demo.times, streams=demo.streams, cursor=after)
    rec['events'] = [
        f'来源 {CAPTURE.name}，仅使用已确认来源的 RC，未采集参数。',
        f'演示从 10.000 s 起跳过 {demo.skipped} 条报文，14.000 s 起恢复读取。原文件保持不变。',
        f'第 {after} 和 {after+1} 帧之间存在接收空档。']
    rec['config'].update(channel=5, rest_start=max(0, after-10), rest=20)
    return rec
