"""仅离线回放及模拟消息，不枚举或打开串口。"""
import math
import unittest
from unittest.mock import patch
from link import mav, LinkState, decode


def packed(message, system=1, component=1):
    sender = mav.MAVLink(None, srcSystem=system, srcComponent=component)
    return mav.MAVLink(None).parse_char(message.pack(sender))


class Monitoring(unittest.TestCase):
    def test_wrap_poles_rotation_and_gap(self):
        from rotation import Track, separation
        for axis in (0,2):
            frames = [[0,0,0,0],[.1,0,0,0]]
            frames[0][axis+1],frames[1][axis+1] = 179,-179
            tr=Track()
            tr.sync(frames)
            self.assertEqual(tr.rows[1][axis+1],181)
            self.assertFalse(tr.jumps)
        for sign in (1,-1):
            tr=Track()
            frames = [[0,0,89*sign,0],[.1,40,90*sign,40*sign],[.2,180,89*sign,180],[4,0,0,0]]
            tr.sync(frames[:2])
            tr.sync(frames)
            self.assertEqual(tr.rows[2][1:],[0,91*sign,0])
            self.assertEqual(tr.rows[-1],frames[-1])
            self.assertFalse(tr.jumps)
            for a,b in zip(frames,tr.rows):
                self.assertLess(separation(a[1:],b[1:]),1e-4)
        tr=Track()
        tr.sync([[0,0,0,0],[.04,0,0,180]])
        self.assertEqual(tr.jumps,[(.04,180)])

    def test_live_model_and_stale_command(self):
        from tracking import Axis,command
        from analysis_rc import calibration
        rec = dict(times=[.1],rows=[[2000,1000]])
        cal = [calibration({},i)[0] for i in (1,2)]
        self.assertEqual(command(rec,.1,cal),(30,-30))
        self.assertIsNone(command(rec,.7,cal))
        m=Axis()
        angle,p,_,_,_=m.step(15,(9,1.5,3))
        self.assertEqual(p,9*(15-angle))
        for i in range(900):
            m.step(15,(9,1.5,3))
        self.assertAlmostEqual(m.angle,15,delta=.5)

    def test_measured_pwm_from_same_source_only(self):
        from replay import Replay
        log = Replay()
        link = LinkState()
        accepted = []
        for time, msg in log.packets:
            item = link.accept(msg, time)
            if item and item[0] == 'pwm':
                accepted.append(item[1])
        self.assertEqual(len(accepted), 579)
        self.assertTrue(all(row == [1000]*4+[0]*4 for row in accepted))
        msg = mav.MAVLink_servo_output_raw_message(0, 0, *[1510]*8)
        self.assertIsNone(link.accept(packed(msg, system=77), 30))
        other = mav.MAVLink_servo_output_raw_message(0, 1, *[1200]*8)
        self.assertIsNone(decode(other))

    def test_board_record_has_distinct_clocks_and_explicit_hil(self):
        from replay import board_record
        from records import validate
        with patch('link.serial.Serial', side_effect=AssertionError('离线归档不得打开串口')):
            rec = validate(board_record())
        self.assertEqual(len(rec['rows']), 296)
        self.assertEqual(len(rec['streams']['pwm']), 579)
        self.assertEqual(len(rec['streams']['hb']), 30)
        self.assertEqual(rec['streams']['hb'][0], [.828, 1, 1, 113, 3])
        self.assertEqual(rec['times'][0], .843)
        self.assertFalse(rec['params'])
        self.assertNotIn('highres',rec['streams'])
        self.assertIn('HIL', rec['source'])
        self.assertIn('589', ' '.join(rec['events']))

    def test_scaled_imu_and_attitude_units_are_distinct(self):
        kind, row = decode(packed(mav.MAVLink_scaled_imu_message(
            10, 0, 0, -1000, 1000, 0, -500, 0, 0, 0)))
        self.assertEqual(kind, 'scaled')
        self.assertAlmostEqual(row[0], 57.2957795, places=6)
        self.assertAlmostEqual(row[2], -28.6478898, places=6)
        self.assertAlmostEqual(row[5], -9.80665)
        kind, values = decode(packed(mav.MAVLink_attitude_message(
            55, math.pi/2, -math.pi/6, 0, 1, 2, 3)))
        self.assertEqual(kind, 'attitude')
        self.assertAlmostEqual(values[0], 90, places=4)
        self.assertAlmostEqual(values[1], -30, places=4)
        self.assertEqual(len(values), 3)

    def test_updated_axes_only_and_never_merge_different_imus(self):
        def imu(flags, instance=0):
            return packed(mav.MAVLink_highres_imu_message(
                12000, 1, 2, -9.8, math.pi, float('nan'), 1, *([0.0]*7), flags, instance))
        kind, row = decode(imu(0b011111))
        self.assertEqual(kind, 'highres')
        self.assertAlmostEqual(row[0], 180, places=4)
        self.assertEqual(row[1:3], [None, None])
        self.assertAlmostEqual(row[5], -9.8, places=4)
        self.assertIsNone(decode(imu(0)))
        self.assertIsNone(decode(imu(0x3f, instance=1)))

    def test_sensor_only_experiment_preserves_axes_and_rejects_bad_tracks(self):
        import records
        r = records.new_record('模拟 · 无接收机')
        r['streams'] = {'hb': [[0, 1, 1, 113, 3]], 'scaled': [[.1, 0, 0, None, 0, 0, 9.8]]}
        self.assertIs(records.validate(r), r)
        for altered in ({'hb': r['streams']['hb']}, {'pwm': [[0, 5, 6]]},
                        {'hb': r['streams']['hb'], 'pwm': [[0]+[65536]*8]},
                        {'hb': r['streams']['hb'], 'scaled': [[2]+[0]*6, [1]+[0]*6]},
                        {'hb': r['streams']['hb'], 'attitude': [[.1, 0, float('nan'), 0]]},
                        {'hb': [[0, 1, 1, 0, 3], [1, 2, 1, 0, 3]], 'scaled': r['streams']['scaled']}):
            with self.assertRaises(ValueError):
                records.validate(dict(r, streams=altered))
        with self.assertRaises(ValueError):
            records.validate(dict(records.example(), streams=r['streams']))

from PySide6.QtCore import Qt
from main import Window, QApplication


class HardwareScreen(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.ports = patch('main.list_ports.comports', return_value=[])
        self.ports.start()
        self.w = Window()
        self.w.setAttribute(Qt.WA_DontShowOnScreen)
        self.w.show()
        self.app.processEvents()

    def tearDown(self):
        self.w.dirty = False
        self.w.close()
        self.ports.stop()


    def test_watch_is_recorded_without_an_rc_receiver(self):
        from test_flyscope import FakePort
        from records import validate
        port = FakePort(False)
        src = mav.MAVLink(None, srcSystem=1, srcComponent=1)
        events = [mav.MAVLink_heartbeat_message(2,12,0,0,3,3),
                  mav.MAVLink_scaled_imu_message(11, 0, 0, -1000, 100, 0, 0, 0, 0, 0),
                  mav.MAVLink_attitude_message(11,0,0,0,0,0,0),
                  mav.MAVLink_servo_output_raw_message(10, 0, *[1210]*8)]
        port.frames = [b''.join(item.pack(src) for item in events)]
        w = self.w
        w.ports.addItem('模拟', 'TEST')
        w.ports.setCurrentIndex(0)
        with patch('link.serial.Serial',return_value=port):
            w.connect_btn.click()
            self.assertTrue(w.worker.wait(2000))
            self.app.processEvents()
        r = validate(w.snapshot())
        self.assertEqual(r['rows'], [])
        self.assertAlmostEqual(r['streams']['scaled'][0][1], 5.72958, places=4)
        self.assertEqual(r['streams']['pwm'][0][1:], [1210]*8)
        self.assertEqual(r['streams']['attitude'][0][1:], [0,0,0])
        self.assertEqual(port.sent, ['PARAM_REQUEST_READ'])
        self.assertTrue(w.save_btn.isEnabled())
        self.assertTrue(w.dirty)
        self.assertFalse(w.explain_btn.isEnabled())

    def test_channel_bank_replay(self):
        w=self.w
        w.load_monitor('rgb')
        m=w.monitor
        self.assertTrue(m.rc_tab.isChecked())
        self.assertTrue(all(b.isVisible() for b in m.inputs))
        self.assertFalse(m.outputs[0].isVisible())
        ratios=[]
        for t,value in [(140,999),(161,1499),(168,1999)]:
            m.seek(t)
            self.assertIn(str(value),m.inputs[4].text())
            ratios.append(m.inputs[4].ratio)
        self.assertTrue(ratios[0]<ratios[1]<ratios[2])
        m.signal.setCurrentIndex(3)
        cursor=m.now
        m.out_tab.click()
        self.assertTrue(m.outputs[0].isVisible())
        self.assertFalse(m.inputs[0].isVisible())
        self.assertEqual(m.key,'attitude')
        m.outputs[3].click()
        self.assertIn('OUT4',m.current.text())
        m.rc_tab.click()
        m.inputs[4].click()
        self.assertEqual(m.key,'rc')
        self.assertTrue(m.inputs[4].isChecked())
        self.assertIn('1999',m.current.text())
        self.assertEqual(m.now,cursor)
        m.out_tab.click()
        w.load_monitor('mag')
        self.assertTrue(m.rc_tab.isChecked())

    def test_channel_bank_live(self):
        import records
        m=self.w.monitor
        self.w.tabs.setCurrentWidget(m)
        rec=records.new_record('通道测试')
        rec['params'].update(RC1_MIN=900,RC1_MAX=2100)
        m.install(rec)
        m.out_tab.click()
        m.set_live(True,True)
        try:
            self.assertTrue(m.rc_tab.isChecked())
            rec['times'].append(.1)
            rec['rows'].append([1200,1500,1000,1500,999,2000,None,1500])
            m.note_packet(.1)
            m.live_tick()
            self.assertAlmostEqual(m.inputs[0].ratio,.25)
            self.assertIsNone(m.inputs[6].ratio)
            m.inputs[0].click()
            m.note_packet(2.5)
            m.live_tick()
            self.assertIn('已过期',m.output_count.text())
            self.assertIn('—',m.inputs[0].text())
            self.assertIsNone(m.inputs[0].ratio)
            rec['times'].append(3)
            rec['rows'].append([2250]*8)
            m.note_packet(3)
            m.live_tick()
            self.assertEqual(m.inputs[0].ratio,1)
            self.assertIn('2250',m.current.text())
        finally:
            m.set_live(False,True)

    def test_board_page_compares_real_input_and_output_without_inventing_an_imu(self):
        w = self.w
        w.tabs.setCurrentWidget(w.monitor)
        panel = w.monitor
        self.assertIn('没有飞控遥测', panel.mode.text())
        panel.measured.click()
        self.assertIs(w.tabs.currentWidget(), panel)
        self.assertIn('HIL', panel.mode.text())
        self.assertIn('已上锁', panel.mode.text())
        self.assertIn('实采', w.source.text())
        self.assertIn('579', panel.summary.text())
        self.assertIn('1000', panel.outputs[0].text())
        self.assertIn('0', panel.outputs[7].text())
        self.assertIn('记录未包含', panel.stationary.text())
        self.assertIsNone(panel.pose.angles)
        panel.signal.setCurrentIndex(4)
        self.assertIn('296', panel.summary.text())
        panel.outputs[2].click()
        self.assertEqual(panel.signal.currentIndex(), 0)
        self.assertIn('OUT3', panel.current.text())
        self.assertFalse(panel.next_alert.isEnabled())

    def test_alert_jump_uses_clock_for_the_gap_and_pauses_playback(self):
        w = self.w
        m = w.monitor
        w.tabs.setCurrentWidget(m)
        m.synthetic.click()
        self.assertNotIn(' ·   0 点', w.source.text())
        self.assertEqual(m.signal.currentIndex(),1)
        self.assertTrue(m.next_alert.isEnabled())
        m.play.click()
        self.assertTrue(m.timer.isActive())
        m.next_alert.click()
        self.assertFalse(m.timer.isActive())
        self.assertIn('Y 轴', m.notice.text())
        self.assertAlmostEqual(m.now, 10, delta=.25)
        m.next_alert.click()
        self.assertIn('心跳过期', m.mode.text())
        self.assertIn('—',m.outputs[0].text())
        self.assertIsNone(m.pose.angles)
        m.next_alert.click()
        self.assertIn('OUT3', m.notice.text())
        self.assertTrue(m.out_tab.isChecked())
        self.assertTrue(m.outputs[2].isVisible())
        self.assertIn('2150', m.current.text())
        m.play.click()
        w.tabs.setCurrentWidget(w.rc)
        self.assertFalse(m.timer.isActive())

    def test_duel_and_magnet(self):
        w=self.w
        w.load_monitor('mag')
        d=w.duel
        w.tabs.setCurrentWidget(d)
        d.go.click()
        self.assertAlmostEqual(d.initial,22.49,places=2)
        self.assertGreater(d.runs[1].peak,d.runs[0].peak)
        w.monitor.seek(45)
        d.groups[1][2].setValue(3)
        d.replay.click()
        self.assertEqual(d.runs[0].angles,d.runs[1].angles)
        self.assertAlmostEqual(d.initial,22.49,places=2)
        d.axis.setCurrentIndex(0)
        d.go.click()
        self.assertLess(d.initial,-15)
        d.mode.setCurrentIndex(1)
        d.go.click()
        self.assertEqual(d.target[49:51],[0,15])
        d.mode.setCurrentIndex(2)
        d.go.click()
        self.assertEqual(len(d.target),1001)
        w.tabs.setCurrentWidget(w.mag)
        w.mag.compute()
        self.assertEqual(w.mag.result.n,5273)
        self.assertGreaterEqual(w.mag.result.coverage,85)
        self.assertLess(w.mag.result.after,5)
        self.assertFalse(w.mag.grab().isNull())
        w.load_monitor('jump')
        w.tabs.setCurrentWidget(w.mag)
        w.mag.compute()
        self.assertIsNone(w.mag.result)
        self.assertFalse(w.mag.export.isEnabled())

    def test_auto_capture_once(self):
        w=self.w
        w.load_monitor('mag')
        d=w.duel
        w.tabs.setCurrentWidget(d)
        with patch.object(w.monitor,'live',True),patch.object(d,'now') as now:
            now.return_value=36
            d.preview_input()
            d.auto.click()
            for j in range(15):
                now.return_value=36+j*.1
                d.preview_input()
            self.assertTrue(d.target)
            self.assertFalse(d.auto.isChecked())
            locked=d.initial
            now.return_value=45
            d.preview_input()
            self.assertEqual(d.initial,locked)

    def test_recorded_jump_and_tracking(self):
        w=self.w
        w.load_monitor('jump')
        m=w.monitor
        self.assertAlmostEqual(m.track.jumps[0][0],65.937)
        m.seek(0)
        m.turn.click()
        self.assertAlmostEqual(m.pose.angles[2],-31.1,delta=.05)
        m.yaw_mode.setCurrentIndex(0)
        self.assertAlmostEqual(m.pose.angles[2],145.64,places=2)
        self.assertIn('-370',m.magnet.text())
        q=w.tracking
        w.tabs.setCurrentWidget(q)
        q.mode.setCurrentIndex(1)
        with patch.object(q,'clock') as clock:
            for ms in (500,1000,1800,2450,2650):
                clock.elapsed.return_value=ms
                q.tick()
            self.assertEqual(q.bodies[0].angles,[0,15,0])
            self.assertIsNone(q.bodies[1].angles)
            self.assertGreater(q.bodies[2].angles[1],0)
            self.assertLess(q.bodies[2].angles[1],15)
            clock.elapsed.return_value=4120
            q.tick()
            self.assertTrue(q.history)

    def test_all_attitude_samples_default_relative_and_save_raw(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        import records
        w,m = self.w,self.w.monitor
        with TemporaryDirectory() as folder:
            for sample,expected in [('tilt',-2.1),('jump',-31.1),('mag',1.9),('rgb',0)]:
                w.load_monitor(sample)
                original = [row[:] for row in w.rec['streams']['attitude']]
                self.assertEqual(m.yaw_mode.currentText(),'相对偏航')
                self.assertAlmostEqual(m.pose.angles[2],expected,delta=.06)
                m.signal.setCurrentIndex(3)
                self.assertEqual(m.plot.series[2][1][0],0)
                m.zero_yaw.click()
                self.assertAlmostEqual(m.pose.angles[2],0)
                path = Path(folder)/(sample+'.json')
                records.save(path,w.snapshot())
                saved = records.load(path)
                self.assertEqual(saved['streams']['attitude'],original)
                m.yaw_mode.setCurrentIndex(0)
                self.assertEqual(m.plot.series[2][1],[row[3] for row in original])
                w.install(saved)
                self.assertAlmostEqual(m.pose.angles[2],expected,delta=.06)
                m.yaw_mode.setCurrentIndex(0)

    def test_return_from_full_rotation(self):
        from records import new_record
        from plot_math import vertices
        from rotation import principal
        self.assertAlmostEqual(principal(-720.87),-.87)
        m=self.w.monitor
        self.w.tabs.setCurrentWidget(m)
        r=new_record('全圈回放')
        rows=[[0,0,0,0],[.1,90,0,0],[.2,179,0,0],[.3,-90,0,0],
              [.4,.87,0,0],[.5,.87,0,90],[.6,.87,0,179],[.7,.87,0,-90],[.8,.87,-1.01,2.46]]
        r['streams']={'attitude':rows}
        m.install(r)
        m.set_live(True,True)
        m.note_packet(.8)
        m.live_tick()
        self.assertEqual(m.pose.angles,[.87,-1.01,2.46])
        self.assertEqual([s[-1] for _,s in m.plot.series],m.pose.angles)
        self.assertTrue(m.plot.wrap_angles)
        m.set_live(False,True)
        m.yaw_mode.setCurrentIndex(2)
        self.assertAlmostEqual(m.pose.angles[0],360.87)
        self.assertAlmostEqual(m.pose.angles[2],362.46)
        self.assertFalse(m.plot.wrap_angles)
        m.zero_yaw.click()
        self.assertEqual(m.pose.angles,[.87,-1.01,0])
        m.yaw_mode.setCurrentIndex(0)
        self.assertEqual(m.pose.angles,rows[-1][1:])
        self.assertEqual(list(vertices(range(4),[178,179,-179,-178],100,True)),
                         [(0,'move'),(1,'line'),(2,'move'),(3,'line')])

    def test_yaw_reference_live_and_replay(self):
        from records import new_record
        m = self.w.monitor
        self.w.tabs.setCurrentWidget(m)
        rec = new_record('test')
        rows = [[0, 0, 0, None], [.1, 3, 4, 179], [.2, 5, 6, -179]]
        rec['streams'] = {'attitude': rows}
        m.install(rec)
        m.yaw_mode.setCurrentIndex(0)
        m.set_live(True, True)
        self.assertEqual(m.yaw_mode.currentText(),'相对偏航')
        m.note_packet(.2)
        m.live_tick()
        self.assertEqual(m.pose.angles, [5, 6, 2])
        self.assertEqual(m.plot.series[2][1], [None, 0, 2])
        m.zero_yaw.click()
        self.assertEqual(m.pose.angles, [5, 6, 0])
        self.assertIn('0.00', m.current.text())
        m.set_live(False, True)
        self.assertEqual(m.plot.series[2][1], [None, -2, 0])
        m.seek(.1)
        self.assertEqual(m.pose.angles, [3, 4, -2])
        m.yaw_mode.setCurrentIndex(0)
        self.assertEqual(m.pose.angles[2], 179)
        self.assertEqual(rows[2][3], -179)
        m.seek(0)
        self.assertFalse(m.zero_yaw.isEnabled())

    def test_pose_follows_attitude_only_and_falls_back_to_genuine_rc(self):
        w = self.w
        m = w.monitor
        w.tabs.setCurrentWidget(m)
        m.measured.click()
        self.assertIsNone(m.pose.angles)
        self.assertEqual(m.pose.inputs[:5], [1477, 1505, 1066, 1463, 999])
        m.synthetic.click()
        m.seek(5)
        self.assertIsNone(m.pose.inputs)
        self.assertAlmostEqual(m.pose.angles[0], 20)
        self.assertAlmostEqual(m.pose.angles[1], -12)
        self.assertIn('20.0', m.orientation.text())
        self.assertFalse(m.pose.grab().isNull())
        m.seek(15.5)
        self.assertIsNone(m.pose.angles)
        self.assertNotIn('20.0', m.orientation.text())

    def test_offline_watch_settings_and_data_survive_reopen(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        w = self.w
        m = w.monitor
        w.tabs.setCurrentWidget(m)
        m.synthetic.click()
        m.threshold.setValue(2.5)
        m.seek(11)
        m.outputs[5].click()
        with TemporaryDirectory(dir='.') as temp, patch('main.QMessageBox.warning') as warning:
            path = str(Path(temp)/'监测记录.json')
            with patch('main.QFileDialog.getSaveFileName', return_value=(path,'')):
                w.save_btn.click()
            w.load_sample(0)
            with patch('main.QFileDialog.getOpenFileName', return_value=(path,'')):
                w.open_btn.click()
            warning.assert_not_called()
        self.assertIs(w.tabs.currentWidget(), m)
        self.assertIn('合成', w.source.text())
        self.assertEqual(m.threshold.value(),2.5)
        self.assertEqual(m.channel.currentIndex(),5)
        self.assertAlmostEqual(m.now,11, places=3)
        self.assertEqual(len(m.alerts),2)
        self.assertEqual(len(w.rec['streams']['attitude']),401)

    def test_live_telemetry_binds_to_new_record_and_cannot_load_examples(self):
        import records
        from unittest.mock import MagicMock
        w = self.w
        m = w.monitor
        w.ports.addItem('模拟', 'TEST')
        w.ports.setCurrentIndex(0)
        with patch('main.Reader', return_value=MagicMock()):
            w.connect_btn.click()
        try:
            w.tabs.setCurrentWidget(m)
            self.assertFalse(m.synthetic.isEnabled())
            self.assertFalse(m.measured.isEnabled())
            self.assertFalse(m.play.isEnabled())
            w.receive('hb', [1,1,113,3], .1)
            w.receive('pwm', [1732]*4+[0]*4, .2)
            w.receive('highres', [.2,.1,.1,0,0,-9.8], .2)
            m.live_tick()
            self.assertIn('HIL',m.mode.text())
            self.assertIn('1732',m.outputs[0].text())
            self.assertIn('HIGHRES_IMU',m.imu.currentText())
            self.assertIn('0.20',m.current.text())
            self.assertEqual(len(m.plot.x), 1)
            self.assertIsNotNone(records.validate(w.snapshot()))
        finally:
            w.disconnected()
        self.assertTrue(m.synthetic.isEnabled())
        self.assertTrue(m.play.isEnabled())
        self.assertIn('1732',m.outputs[0].text())
        self.assertTrue(w.save_btn.isEnabled())

    def test_monitor_report_follows_signal_and_protects_existing_file(self):
        from pathlib import Path
        from tempfile import TemporaryDirectory
        w = self.w
        m = w.monitor
        w.tabs.setCurrentWidget(m)
        m.measured.click()
        m.outputs[2].click()
        m.seek(5)
        with TemporaryDirectory(dir='.') as tmp, patch('main.QMessageBox.warning') as warning:
            path = Path(tmp)/'实测.html'
            with patch('main.QFileDialog.getSaveFileName',return_value=(str(path),'')):
                m.export_btn.click()
                report = path.read_text(encoding='utf8')
                self.assertIn('━ OUT3',report)
                self.assertIn('游标 5.000 s',report)
                self.assertIn('遥控 296',report)
                self.assertNotIn('PID',report)
                m.synthetic.click()
                m.export_btn.click()
            self.assertEqual(report,path.read_text(encoding='utf8'))
            warning.assert_called_once()

    def test_repeated_timestamp_keeps_the_original_alert_channel(self):
        m = self.w.monitor
        self.w.tabs.setCurrentWidget(m)
        m.synthetic.click()
        frames = self.w.rec['streams']['pwm']
        first_bad = next(i for i, r in enumerate(frames) if r[3] == 2150)
        frames.insert(first_bad+1, [frames[first_bad][0]]+[1500]*8)
        m.install(self.w.rec)
        m.seek(17.5)
        m.jump()
        self.assertEqual(m.channel.currentIndex(), 2)
        self.assertIn('2150', m.notice.text())
        self.assertIn('1500', m.current.text())

    def test_auto_view_is_ready_when_recording_ends_on_device_tab(self):
        from unittest.mock import MagicMock
        w = self.w
        m = w.monitor
        w.tabs.setCurrentWidget(w.device)
        w.ports.addItem('模拟', 'TEST')
        w.ports.setCurrentIndex(0)
        with patch('main.Reader', return_value=MagicMock()):
            w.connect_btn.click()
        try:
            w.receive('hb', [1,1,113,3], .1)
            w.receive('highres', [.2,0,0,0,0,9.81], .2)
        finally:
            w.disconnected()
        self.assertEqual(m.sensor, 'highres')
        self.assertEqual(m.signal.currentIndex(), 1)
        self.assertIn('0.20', m.current.text())
        self.assertIn('遥测 2 帧', w.details.text())

    def test_startup_uses_saved_pixhawk_frames_not_a_live_or_simulated_board(self):
        w, m = self.w, self.w.monitor
        with patch('main.Reader') as reader:
            w.open_startup()
            reader.assert_not_called()
        self.assertIs(w.tabs.currentWidget(),m)
        self.assertIn('回放', m.mode.text())
        self.assertIn('HIL', m.mode.text())
        self.assertIn('离线', w.source.text())
        from flyscope_version import VERSION
        self.assertTrue(w.windowTitle().startswith(f'FlyScope {VERSION} '))
        self.assertEqual(len(w.rec['rows']), 296)
        m.synthetic.click()
        self.assertIn('合成',m.mode.text())
        self.assertNotIn('ID 1/1',m.mode.text())
        self.assertIn('非实测',w.source.text())

    def test_ch5_reference_distinguishes_color_mapping_from_feedback(self):
        w, m = self.w, self.w.monitor
        w.open_startup()
        self.assertIn('蓝',m.color_hint.text())
        self.assertIn('无灯光回传', m.color_hint.text())
        w.load_sample(2)
        w.tabs.setCurrentWidget(m)
        for i, name in [(2,'紫'),(570,'青'),(601,'蓝')]:
            m.seek(w.rec['times'][i])
            self.assertIn(name,m.color_hint.text())
        m.synthetic.click()
        self.assertFalse(m.color_hint.isVisible())

    def test_steady_pwm_uses_whole_microseconds_and_does_not_clip_channel(self):
        m = self.w.monitor
        self.w.open_startup()
        self.app.processEvents()
        m.plot.grab()
        self.assertEqual(m.plot.bounds,(998,1002))
        self.assertGreaterEqual(m.channel.minimumWidth(), m.channel.fontMetrics().horizontalAdvance('OUT8')+40)
        m.outputs[7].click()
        m.plot.grab()
        self.assertEqual(m.plot.bounds[0],0)

    def test_opens_original_jsonl_directly_without_a_receiver_or_serial(self):
        from replay import CAPTURE, board_record
        expected = board_record()
        self.w.load_sample(0)
        with patch('main.QFileDialog.getOpenFileName', return_value=(str(CAPTURE),'')), \
             patch('main.QMessageBox.warning') as warning, patch('link.serial.Serial') as port:
            self.w.open_btn.click()
        port.assert_not_called()
        warning.assert_not_called()
        self.assertIs(self.w.tabs.currentWidget(), self.w.monitor)
        for key in ('rows','times','streams'):
            self.assertEqual(self.w.rec[key],expected[key])
        self.assertIn('920',' '.join(self.w.rec['events']))
        self.assertIn('原始报文',self.w.source.text())

    def test_ch5_only_monitor_keeps_its_cursor_in_saved_experiment(self):
        import records
        w = self.w
        w.load_sample(2)
        w.tabs.setCurrentWidget(w.monitor)
        w.monitor.channel.setCurrentIndex(4)
        w.monitor.seek(w.rec['times'][570])
        snap = records.validate(w.snapshot())
        self.assertTrue(snap['config']['monitor']['active'])
        w.install(snap)
        self.assertIn('青',w.monitor.color_hint.text())
        self.assertEqual(w.monitor.channel.currentIndex(),4)
