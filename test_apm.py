import unittest
from unittest.mock import MagicMock
from apm_streams import Subscriptions
from link import LinkState,mav


def packet(msg,sysid=1):
    return mav.MAVLink(None).parse_char(msg.pack(mav.MAVLink(None,srcSystem=sysid,srcComponent=1)))


class ArduPilotTests(unittest.TestCase):
    def test_subscription_cleanup_on_interruption(self):
        from link import Reader
        from test_flyscope import FakePort
        port=FakePort(True)
        src=mav.MAVLink(None,srcSystem=1,srcComponent=1)
        events=[mav.MAVLink_heartbeat_message(2,3,81,0,3,3),
                mav.MAVLink_param_value_message(b'SR0_RC_CHAN',0,9,1,0)]
        port.frames=[b''.join(e.pack(src) for e in events)]
        with self.assertRaises(OSError):
            Reader('TEST',115200,apm_usb=True).listen(port)
        self.assertEqual(port.sent.count('REQUEST_DATA_STREAM'),2)
        self.assertEqual(port.sent[-1],'REQUEST_DATA_STREAM')
        self.assertEqual(set(port.sent),{'PARAM_REQUEST_READ','REQUEST_DATA_STREAM'})

    def test_reverse_mapping(self):
        link=LinkState()
        link.accept(packet(mav.MAVLink_heartbeat_message(2,3,81,0,3,3)),0)
        for raw, expected in [(1,-1),(0,1)]:
            msg=packet(mav.MAVLink_param_value_message(b'RC4_REVERSED',raw,9,40,0))
            self.assertEqual(link.accept(msg,.1),('param',('RC4_REV',expected)))

    def test_armed_and_hil_are_independent_of_stabilization(self):
        from telemetry import at_time, HIL_ENABLED
        self.assertEqual(HIL_ENABLED,mav.MAV_MODE_FLAG_HIL_ENABLED)
        for flags,expected in [(81,False),(113,True),(32,True),(16,False)]:
            rec={'streams':{'hb':[[0,1,1,flags,3]]}}
            self.assertEqual('未置 HIL 标志' in at_time(rec,0)['mode'],not expected)

    def test_tilt_sample(self):
        from records import load, DATA
        from telemetry import at_time, imu_source
        r=load(DATA/'ArduCopter-tilt.json')
        self.assertEqual(imu_source(r),'raw')
        self.assertEqual(len(r['rows']),930)
        self.assertLess(at_time(r,44.5)['attitude'][0],-10)
        self.assertGreater(at_time(r,64)['attitude'][1],20)
        self.assertIn('未置 HIL',at_time(r,64)['mode'])
        self.assertEqual(r['events'],[])
        self.assertNotIn('archive',r)

    def test_source_and_units(self):
        link=LinkState()
        raw=packet(mav.MAVLink_raw_imu_message(1,0,0,-1000,1000,0,0,0,0,0))
        self.assertIsNone(link.accept(raw,0))
        link.accept(packet(mav.MAVLink_heartbeat_message(2,3,81,0,3,3)),0)
        kind,row=link.accept(raw,.1)
        self.assertEqual(kind,'raw')
        self.assertAlmostEqual(row[0],57.29578,places=4)
        self.assertAlmostEqual(row[5],-9.80665)
        other=LinkState()
        other.accept(packet(mav.MAVLink_heartbeat_message(2,12,81,0,3,3)),0)
        self.assertIsNone(other.accept(raw,.1))

    def test_only_restore_zero_rate_groups(self):
        tx=MagicMock()
        sub=Subscriptions(tx,(1,1))
        sub.query()
        for name,v,sysid in [(b'SR0_EXTRA1',0,2),(b'SR0_RAW_SENS',10,1),(b'SR0_RC_CHAN',0,1),(b'SR0_RC_CHAN',0,1)]:
            sub.accept(packet(mav.MAVLink_param_value_message(name,v,9,10,0),sysid))
        sub.close()
        self.assertEqual([call.args for call in tx.request_data_stream_send.call_args_list],[(1,1,3,10,1),(1,1,3,0,0)])

    def test_dual_rc_does_not_double_count(self):
        link=LinkState()
        link.accept(packet(mav.MAVLink_heartbeat_message(2,3,81,0,3,3)),0)
        a=packet(mav.MAVLink_rc_channels_raw_message(9,0,*([1500]*8),0))
        b=packet(mav.MAVLink_rc_channels_message(9,16,*([1500]*18),0))
        self.assertIsNotNone(link.accept(a,.1))
        self.assertIsNone(link.accept(b,.101))
