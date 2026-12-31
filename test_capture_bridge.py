"""对照同一批原始报文的两条处理路径。全程使用内存流，不查找或打开设备。"""
from collections import Counter
from io import StringIO
import json
from pathlib import Path
import unittest
from unittest.mock import patch
from link import Reader, mav
from replay import import_capture, CAPTURE, demo_frames


class RecordedPort:
    def __init__(self, frames):
        self.frames = iter(frames)
        self.sent = []
        self.time = 0
        self.in_waiting = 4096

    def read(self, size):
        try:
            self.time, data = next(self.frames)
        except StopIteration:
            raise EOFError('录制结束') from None
        return bytes.fromhex(data)

    def write(self, data):
        self.sent.append(mav.MAVLink(None).parse_char(data))
        return len(data)


def via_reader(frames):
    port = RecordedPort(frames)
    reader = Reader('TEST', 115200)
    received = []
    reader.packet.connect(lambda name, value, t: received.append((t, name, value)))
    with patch('link.time.monotonic', side_effect=lambda: port.time):
        try:
            reader.listen(port)
        except EOFError:
            pass
    return received, port.sent


class CaptureBridge(unittest.TestCase):
    def test_px4_primary_magnetic_updates_match_import(self):
        src=mav.MAVLink(None,srcSystem=1,srcComponent=1)
        other=mav.MAVLink(None,srcSystem=2,srcComponent=1)
        def imu(flags, instance=0, x=-.25):
            return mav.MAVLink_highres_imu_message(123,0,0,-9.8,0,0,0,x,.125,.375,0,0,0,0,flags,instance)
        hb=mav.MAVLink_heartbeat_message(2,12,81,0,3,3)
        items=[imu(7167),hb,imu(7167),imu(448),imu(63),imu(64),imu(448,1),
               imu(448,x=float('nan')),imu(448)]
        frames=[(i/10,msg.pack(other if i==8 else src).hex()) for i,msg in enumerate(items)]
        expected=[[.2,-250,125,375],[.3,-250,125,375]]
        received,_=via_reader(frames)
        self.assertEqual([[t,*v] for t,k,v in received if k=='mag'],expected)
        with patch.object(Path,'open',return_value=StringIO(''.join(json.dumps(f)+'\n' for f in frames))):
            data=import_capture('px4.jsonl')
        self.assertEqual(data['streams']['mag'],expected)
        self.assertEqual(len(data['streams']['highres']),2)

    def test_ardupilot_primary_raw_not_mixed_with_highres(self):
        src=mav.MAVLink(None,srcSystem=1,srcComponent=1)
        items=[mav.MAVLink_heartbeat_message(2,3,81,0,3,3),
               mav.MAVLink_highres_imu_message(123,0,0,-9.8,0,0,0,.5,.3,.1,0,0,0,0,7167,0),
               mav.MAVLink_raw_imu_message(1,0,0,-1000,0,0,0,-310,-42,400)]
        received,_=via_reader([(i/10,msg.pack(src).hex()) for i,msg in enumerate(items)])
        self.assertEqual([v for t,k,v in received if k=='mag'],[[-310,-42,400]])

    def test_replaying_920_frames_through_reader_matches_import(self):
        frames = list(demo_frames())
        with patch('link.serial.Serial', side_effect=AssertionError('禁止打开串口')):
            result, sent = via_reader(frames)
            record = import_capture(CAPTURE)
        self.assertEqual(Counter(k for t, k, v in result), {'hb':30, 'rc':296, 'pwm':579})
        self.assertEqual([(t,v) for t,k,v in result if k=='rc'], list(zip(record['times'],record['rows'])))
        for key, stream in record['streams'].items():
            self.assertEqual([[t,*v] for t,k,v in result if k==key],stream)
        self.assertEqual({p.get_type() for p in sent},{'PARAM_REQUEST_READ'})
        self.assertEqual({(p.target_system,p.target_component) for p in sent},{(1,1)})
        self.assertEqual(len({p.param_id for p in sent}),40)

    def test_sensor_archive_with_mixed_sources_and_timestamps(self):
        src = mav.MAVLink(None,srcSystem=12,srcComponent=1)
        other = mav.MAVLink(None,srcSystem=13,srcComponent=1)
        hb = mav.MAVLink_heartbeat_message(2,12,0,0,3,3)
        imu = mav.MAVLink_highres_imu_message(123,0,0,-9.8,0,.01,0,*([0.0]*7),63,0)
        att = mav.MAVLink_attitude_message(34,.2,.3,0,0,0,0)
        param = mav.MAVLink_param_value_message(b'RC4_TRIM',1462,9,40,0)
        frames = [(t,m.pack(sender).hex()) for t,m,sender in [
            (0,imu,src),(.1,hb,src),(.1,hb,other),(.15,imu,other),(.2,imu,src),
            (.2,att,src),(.3,param,src)]]
        contents = ''.join(json.dumps(f)+'\n' for f in frames)
        with patch.object(Path, 'open', return_value=StringIO(contents)):
            data = import_capture('test.jsonl')
        self.assertEqual(data['params'],{'RC4_TRIM':1462})
        self.assertFalse(data['rows'])
        self.assertEqual(set(data['streams']),{'hb','highres','attitude'})
        self.assertEqual(data['streams']['hb'],[[.1,12,1,0,3]])
        self.assertEqual(len(data['streams']['highres']),1)
        self.assertAlmostEqual(data['streams']['highres'][0][2],.572958,places=5)
        self.assertEqual(data['streams']['attitude'][0][0],.2)
        frames_received, sent = via_reader(frames)
        self.assertEqual([k for t,k,v in frames_received],['hb','highres','attitude','param'])
        self.assertEqual({p.get_type() for p in sent},{'PARAM_REQUEST_READ'})
