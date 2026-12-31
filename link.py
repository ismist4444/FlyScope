"""接收遥测、查询参数，支持可选 ArduPilot USB 临时订阅。串口由工作线程独占。"""
import time
import math
import serial
from PySide6.QtCore import QThread, Signal
from pymavlink.dialects.v20 import common as mav
from analysis_rc import FIELDS
from timing import RC_TIMEOUT
from apm_streams import Subscriptions

KEYS = [f'RC{i}_{key}' for i in range(1, 9) for key in FIELDS]
APM_REVERSE = {f'RC{i}_REVERSED':f'RC{i}_REV' for i in range(1,9)}


def measurement(x):
    """非数和非物理的极端占位值视为缺测，保留帧和其余有效轴。"""
    return x if math.isfinite(x) and abs(x) <= 1e6 else None


def decode(msg, ardupilot=False):
    kind = msg.get_type()
    if kind == 'HIGHRES_IMU':
        # 仅主实例。更新位 0～2 对应加速度，3～5 对应角速度，统一保存为先陀螺后加速度。
        if getattr(msg, 'id', 0) != 0 or not msg.fields_updated & 0x3f:
            return None
        row = [math.degrees(v) for v in (msg.xgyro, msg.ygyro, msg.zgyro)]
        row.extend((msg.xacc, msg.yacc, msg.zacc))
        return 'highres', [measurement(x) if msg.fields_updated & (1 << bit) else None
                           for bit, x in zip((3, 4, 5, 0, 1, 2), row)]
    if kind == 'SCALED_IMU' or (ardupilot and kind == 'RAW_IMU' and getattr(msg,'id',0)==0):
        gyro = [math.degrees(v/1000) for v in (msg.xgyro, msg.ygyro, msg.zgyro)]
        accel = [v*9.80665/1000 for v in (msg.xacc, msg.yacc, msg.zacc)]
        return ('raw' if kind == 'RAW_IMU' else 'scaled'), gyro + accel
    if kind == 'ATTITUDE':
        return 'attitude', [measurement(math.degrees(v)) for v in (msg.roll, msg.pitch, msg.yaw)]
    if kind == 'SERVO_OUTPUT_RAW' and msg.port == 0:
        # 原样记录第 0 组的 8 个字段。零值单独标识，不能由此推断引脚电平。
        return 'pwm', [getattr(msg, f'servo{i}_raw') for i in range(1, 9)]
    if kind in ('RC_CHANNELS', 'RC_CHANNELS_RAW'):
        count = getattr(msg, 'chancount', 8)
        if getattr(msg, 'port', 0) != 0:
            return
        row = []
        for i in range(1, 9):
            x = getattr(msg, f'chan{i}_raw')
            row.append(x if i <= count and 500 <= x <= 2500 else None)
        return 'rc', row
    if ardupilot and kind == 'PARAM_VALUE' and msg.param_id in APM_REVERSE and msg.param_value in (0,1):
        return 'param', (APM_REVERSE[msg.param_id], -1 if msg.param_value else 1)
    if kind == 'PARAM_VALUE' and msg.param_id in KEYS and math.isfinite(msg.param_value):
        return 'param', (msg.param_id, msg.param_value)
    if kind == 'HEARTBEAT' and msg.autopilot != mav.MAV_AUTOPILOT_INVALID:
        return 'hb', (msg.get_srcSystem(), msg.get_srcComponent(), msg.base_mode, msg.system_status)


MAG_BITS = mav.HIGHRES_IMU_UPDATED_XMAG | mav.HIGHRES_IMU_UPDATED_YMAG | mav.HIGHRES_IMU_UPDATED_ZMAG


class LinkState:
    """实板与报文回放共用的来源筛选和超时判断。now 由调用者传入。"""
    def __init__(self):
        self.target = None
        self.heartbeat = None
        self.rc = None
        self.ardupilot = False
        self.px4 = False
        self.last_rc = None
        self.warnings = []

    def accept(self, msg, now):
        if (msg.get_type()=='STATUSTEXT' and self.target == (msg.get_srcSystem(),msg.get_srcComponent())
                and msg.text.startswith('PreArm:') and msg.text not in self.warnings and len(self.warnings)<40):
            self.warnings.append(msg.text)
        item = decode(msg, self.ardupilot)
        if not item:
            return None
        kind, value = item
        if kind == 'hb' and self.target is None:
            self.target = value[:2]
            self.ardupilot = msg.autopilot == mav.MAV_AUTOPILOT_ARDUPILOTMEGA
            self.px4 = msg.autopilot == mav.MAV_AUTOPILOT_PX4
        if self.target != (msg.get_srcSystem(), msg.get_srcComponent()):
            return None
        if kind == 'hb':
            self.heartbeat = now
        elif kind == 'rc':
            if self.ardupilot:
                # 老版 ArduCopter 同时发 RAW 和完整通道，按飞控时刻及前八路去重。
                key = (msg.time_boot_ms, value)
                if key == self.last_rc:
                    return None
                self.last_rc = key
            self.rc = now
        return item

    def magnetic(self, msg):
        # 磁场可能独立更新，不能依赖本帧同时含有加速度或角速度。
        if self.target != (msg.get_srcSystem(),msg.get_srcComponent()) or getattr(msg,'id',0)!=0:
            return
        if self.ardupilot and msg.get_type()=='RAW_IMU':
            return [msg.xmag,msg.ymag,msg.zmag]
        if self.px4 and msg.get_type()=='HIGHRES_IMU' and msg.fields_updated & MAG_BITS == MAG_BITS:
            values=[measurement(v*1000) for v in (msg.xmag,msg.ymag,msg.zmag)]
            if None not in values and any(values):
                return values

    def online(self, now):
        return self.heartbeat is not None and now-self.heartbeat <= 3

    def status(self, now):
        if not self.online(now):
            return '等待飞控心跳' if now < 3 else '心跳超时 · 数据过期，请检查连接'
        if self.rc is None or now-self.rc > RC_TIMEOUT:
            return '心跳正常 · 遥控数据缺失或过期'
        return '心跳正常 · 接收中'


class Reader(QThread):
    packet = Signal(str, object, float)
    status = Signal(str)

    def __init__(self, port, baud, apm_usb=False):
        super().__init__()
        self.port, self.baud = port, baud
        self.apm_usb = apm_usb

    def run(self):
        try:
            with serial.Serial(self.port, self.baud, timeout=.08, write_timeout=.4) as stream:
                self.listen(stream)
        except Exception as exc:
            self.status.emit(f'串口中断  {exc}，检查占用、线缆或端口')

    def listen(self, stream):
        parser = mav.MAVLink(stream, srcSystem=255, srcComponent=190)
        parser.robust_parsing = True
        self.sub = None
        try:
            self.receive(stream,parser)
        finally:
            if self.sub:
                self.sub.close()

    def receive(self,stream,parser):
        start = time.monotonic()
        link = LinkState()
        pending = KEYS.copy()
        received = set()
        retries = 2
        next_request = 0
        previous = ''
        while not self.isInterruptionRequested():
            messages = parser.parse_buffer(stream.read(max(1, min(4096, stream.in_waiting)))) or []
            now = time.monotonic()-start
            for msg in messages:
                if self.sub:
                    self.sub.accept(msg)
                count = len(link.warnings)
                item = link.accept(msg, now)
                mag = link.magnetic(msg)
                if mag is not None:
                    self.packet.emit('mag', mag, now)
                if len(link.warnings)>count:
                    self.packet.emit('warning', link.warnings[-1], now)
                if not item:
                    continue
                kind, value = item
                if kind == 'hb' and link.ardupilot and self.apm_usb and self.sub is None:
                    self.sub = Subscriptions(parser, link.target)
                    self.sub.query()
                    self.status.emit('ArduPilot USB · 临时订阅遥测')
                if kind == 'param':
                    received.add(value[0])
                self.packet.emit(kind, value, now)
            if link.online(now):
                # 一轮结束后留出响应时间，只补读尚未收到的项。
                if not pending and retries and now >= next_request:
                    pending = [k for k in KEYS if k not in received]
                    retries -= 1
                if pending and now >= next_request:
                    key = pending.pop(0)
                    if link.ardupilot and key.endswith('_REV'):
                        key += 'ERSED'
                    parser.param_request_read_send(*link.target, key.encode(), -1,
                                                   force_mavlink1=True)
                    next_request = now + (.035 if pending else .8)
            state = link.status(now)
            if state != previous:
                self.status.emit(state)
                previous = state
