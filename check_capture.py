"""不访问串口，模拟串口分块到达，验证重建报文可离线解析。"""
from collections import Counter
from link import mav, decode
from replay import demo_frames


def verify():
    frames = list(demo_frames())
    raw = b''.join(bytes.fromhex(h) for t, h in frames)
    for size in (1, 17, 4096):
        parser = mav.MAVLink(None)
        counts = Counter()
        rc = []
        for i in range(0, len(raw), size):
            for msg in parser.parse_buffer(raw[i:i+size]) or []:
                counts[msg.get_type()] += 1
                item = decode(msg)
                if item and item[0] == 'rc':
                    rc.append(item[1])
        assert counts == {'HEARTBEAT':30, 'RC_CHANNELS':301, 'SERVO_OUTPUT_RAW':589}
        assert len(rc) == 301 and all(row[:5] == [1477,1505,1066,1463,999] for row in rc)
        print(size, counts)


if __name__ == '__main__':
    verify()
