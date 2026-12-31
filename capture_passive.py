"""被动采集指定课程板的广播帧，保留原报文以便离线测试解析器。"""
from datetime import datetime
from pathlib import Path
from time import monotonic
import json

import serial
from serial.tools import list_ports
from pymavlink.dialects.v20 import common as mav

TYPES = {'HEARTBEAT', 'RC_CHANNELS', 'RC_CHANNELS_RAW', 'ATTITUDE', 'HIGHRES_IMU', 'SCALED_IMU',
         'ATTITUDE_TARGET', 'SERVO_OUTPUT_RAW', 'ACTUATOR_CONTROL_TARGET'}


def capture(port, duration):
    if not any(p.device == port and p.vid == 0x26ac and p.pid == 0x11 for p in list_ports.comports()):
        raise ValueError('未找到课程板')
    parser = mav.MAVLink(None)
    parser.robust_parsing = True
    path = Path('sessions') / datetime.now().strftime('passive_%Y%m%d_%H%M%S.jsonl')
    path.parent.mkdir(exist_ok=True)
    with serial.Serial(port, 115200, timeout=.1) as stream, path.open('x', encoding='utf8') as f:
        print(path, flush=True)
        start = monotonic()
        while monotonic()-start < duration:
            data = stream.read(max(1, min(stream.in_waiting, 4096)))
            t = round(monotonic()-start, 6)
            for msg in parser.parse_buffer(data) or []:
                if msg.get_type() in TYPES:
                    f.write(json.dumps([t, msg.get_msgbuf().hex()])+'\n')


if __name__ == '__main__':
    import argparse
    cli = argparse.ArgumentParser(description='实板被动录制，请明确指定课程板端口')
    cli.add_argument('port')
    cli.add_argument('--seconds', type=int, default=30)
    options = cli.parse_args()
    if not 1 <= options.seconds <= 3600:
        cli.error('采集时长应为 1～3600 秒')
    capture(options.port, options.seconds)
