"""仅模拟串口和 Qt 回放，不触碰真实硬件。"""
import os
from unittest import TestCase
from unittest.mock import patch, MagicMock
from types import SimpleNamespace
from PySide6.QtCore import Qt
import records
from main import Window,QApplication


class RGBDesk(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app=QApplication.instance() or QApplication([])

    def setUp(self):
        with patch('main.list_ports.comports',return_value=[]):
            self.w=Window()
        self.w.setAttribute(Qt.WA_DontShowOnScreen)
        self.w.show()
        self.app.processEvents()

    def tearDown(self):
        self.w.dirty=False
        self.w.close()

    @patch.dict(os.environ, FLYSCOPE_RGB_SERIAL='SIMULATED-USB-01')
    def test_rgb_click_is_explicit(self):
        w=self.w
        with patch('main.RGBReader') as thread, patch('main.list_ports.comports',return_value=[]):
            w.rgb_btn.click()
            thread.assert_not_called()
            self.assertIn('未找到',w.state.text())
        p=SimpleNamespace(device='COM14',serial_number='SIMULATED-USB-01',vid=0x483,pid=0x5740)
        fake=MagicMock()
        fake.outcome='已恢复'
        fake.unverified=False
        from main import QMessageBox
        with patch('main.list_ports.comports',return_value=[p]),patch('main.RGBReader',return_value=fake),patch.object(QMessageBox,'warning',return_value=QMessageBox.No) as confirm:
            w.rgb_btn.click()
            fake.start.assert_not_called()
            confirm.return_value=QMessageBox.Yes
            w.rgb_btn.click()
            fake.start.assert_called_once()
            self.assertIs(w.tabs.currentWidget(),w.monitor)
            self.assertFalse(w.rgb_btn.isEnabled())
            w.receive('hb',[1,1,81,3],0)
            w.receive('rc',[1500,1500,1066,1500,1499,1000,1000,1000],.1)
            w.receive('rgb','green',.12)
            w.receive('attitude',[5,0,20],.2)
            w.monitor.live_tick()
            self.assertIn('绿',w.monitor.lamp.text())
            w.monitor.rgb_stop.click()
            fake.requestInterruption.assert_called_once()
            w.disconnected()
        self.assertEqual(records.validate(w.snapshot())['rgb'],[[.12,'green']])
        self.assertTrue(w.rgb_btn.isEnabled())

    def test_replay_is_passive_and_tracks_actual_sent_frames(self):
        w=self.w
        r=records.new_record('RGB 测试')
        r['streams']={'hb':[[0,1,1,81,3]],'attitude':[[0,0,0,0],[2,0,0,0]]}
        r['rgb']=[[.5,'red'],[1.3,'off']]
        with patch('link.serial.Serial') as port:
            w.install(records.validate(r))
            m=w.monitor
            w.tabs.setCurrentWidget(m)
            m.seek(.1)
            self.assertNotIn('红',m.lamp.text())
            m.seek(.6)
            self.assertIn('红',m.lamp.text())
            m.seek(1.5)
            self.assertIn('熄',m.lamp.text())
            self.assertFalse(m.rgb_stop.isVisible())
            port.assert_not_called()
        from telemetry_report import render_watch
        html=render_watch(r,time=.7,threshold=1,sensor='raw')
        self.assertIn('红 1 次',html)
        self.assertIn('未记录灯控恢复',html)
        for events in [[[0,'invalid']],[[2,'red'],[1,'off']],[[float('nan'),'blue']]]:
            with self.assertRaises(ValueError):
                records.validate(dict(r,rgb=events))

    @patch.dict(os.environ)
    def test_device_filter_requires_usb_identity(self):
        from rgb_bridge import course_port
        d=SimpleNamespace(device='COM14',serial_number='SIMULATED-USB-01',vid=0x483,pid=0x5740)
        os.environ.pop('FLYSCOPE_RGB_SERIAL',None)
        self.assertIsNone(course_port([d]))
        for bad in ('', '  ', '0', '0000'):
            os.environ['FLYSCOPE_RGB_SERIAL']=d.serial_number=bad
            self.assertIsNone(course_port([d]))
        os.environ['FLYSCOPE_RGB_SERIAL']=d.serial_number='SIMULATED-USB-01'
        self.assertEqual(course_port([d]),'COM14')
        self.assertIsNone(course_port([d,d]))
        d.pid=0x5741
        self.assertIsNone(course_port([d]))
        d.pid=0x5740
        d.serial_number='other'
        self.assertIsNone(course_port([d]))

    def test_worker_never_opens_a_replaced_port(self):
        from rgb_bridge import RGBReader
        job=RGBReader('COM14')
        with patch('rgb_bridge.serial.Serial') as serial,patch('rgb_bridge.list_ports.comports',return_value=[]):
            job.run()
        serial.assert_not_called()
        self.assertIn('未启动',job.outcome)

    def test_real_driver_generates_only_led_writes(self):
        import io
        from rgb_bridge import MonitorBench
        from pymavlink.dialects.v20 import ardupilotmega as mav
        f=io.BytesIO()
        job=MagicMock()
        bench=MonitorBench(f,job)
        bench.color('green')
        cmd=mav.MAVLink(None).parse_char(f.getvalue())
        self.assertEqual(cmd.get_type(),'LED_CONTROL')
        self.assertEqual(list(cmd.custom_bytes[:3]),[0,255,0])
        self.assertEqual(job.packet.emit.call_args.args[:2],('rgb','green'))

    def test_demo_excerpt_contains_only_relative_samples(self):
        w=self.w
        w.rgb_sample.trigger()
        r=w.rec
        self.assertEqual(len(r['rows']),418)
        self.assertEqual(len(r['params']),40)
        self.assertEqual(r['events'],[])
        self.assertNotIn('archive',r)
        self.assertTrue(139 <= r['times'][0] <= 141)
        self.assertEqual(r['rgb'][-1][1],'release')
        self.assertGreaterEqual(r['rgb'][-1][0]-r['rgb'][-2][0],8)
        m=w.monitor
        self.assertEqual(m.channel.currentIndex(),4)
        self.assertEqual(m.signal.currentIndex(),4)
        for expected in ['绿','绿','红','红','红','绿','蓝']:
            m.rgb_next.click()
            self.assertIn(expected,m.lamp.text())
        m.rgb_again.click()
        self.assertAlmostEqual(m.now,140,delta=.002)

    def test_interrupted_while_waiting_does_not_write_override(self):
        from rgb_bridge import MonitorBench
        import io
        fake=MagicMock()
        fake.isInterruptionRequested.return_value=True
        bench=MonitorBench(io.BytesIO(),fake)
        self.assertTrue(bench.stopping())
        self.assertFalse(bench.attempted)
