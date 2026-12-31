"""使用实采报文、手算边界和人工生成的飞控输入检查离线诊断。"""
import math
import unittest


class BoardAnalysis(unittest.TestCase):
    def test_time_cursor_never_borrows_future_or_expired_signals(self):
        from telemetry import at_time
        from replay import board_record, gap_record
        data = board_record()
        self.assertIsNone(at_time(data, 0)['pwm'])
        self.assertIsNone(at_time(data, .835)['rc'])
        view = at_time(data, 5)
        self.assertEqual(view['rc'][2], 1066)
        self.assertEqual(view['pwm'][:4], [1000]*4)
        self.assertIsNone(view['highres'])
        self.assertIn('HIL', view['mode'])
        self.assertIn('已上锁', view['mode'])
        paused = at_time(gap_record(), 13.8)
        for key in ('pwm', 'rc', 'hb'):
            self.assertIsNone(paused[key])
        self.assertIn('心跳过期', paused['mode'])
        self.assertNotIn('已上锁', paused['mode'])

    def test_static_check_needs_a_continuous_window_and_reports_bias(self):
        from telemetry import still_check
        rows = [[i/10, .25, -1.5, .05, 0, 0, -9.80665] for i in range(31)]
        self.assertEqual(still_check(rows, 1, 1).level, 'insufficient')
        answer = still_check(rows, 3, 1)
        self.assertEqual(answer.level, 'bias')
        self.assertEqual(answer.mean, (.25, -1.5, .05))
        self.assertIn('Y', answer.note)
        self.assertAlmostEqual(answer.gravity, 9.80665)
        self.assertEqual(still_check(rows, 3, 1.5).level, 'steady')
        self.assertEqual(still_check(rows[:16]+rows[25:], 3, 1).level, 'insufficient')
        self.assertEqual(still_check(rows, 4, 1).level, 'insufficient')
        rows[18][2] = None
        self.assertEqual(still_check(rows, 3, 1).level, 'insufficient')

    def test_movement_is_not_reported_as_a_sensor_bias(self):
        from telemetry import still_check
        rows = [[i/25, 10, 0, 0, 0, 0, -9.80665] for i in range(51)]
        self.assertEqual(still_check(rows, 2).level, 'motion')
        for row in rows:
            row[1] = .5
        rows[25][6] = -13
        self.assertEqual(still_check(rows, 2).level, 'motion')
        rows[25][6] = -9.80665
        for i, row in enumerate(rows):
            row[1] = 2 if i%2 else -2
        self.assertEqual(still_check(rows, 2).level, 'motion')

    def test_separate_synthetic_trace_can_reproduce_alarms(self):
        from monitor_demo import sensor_example
        from records import validate
        from telemetry import at_time, still_check
        rec = validate(sensor_example())
        self.assertIn('合成', rec['source'])
        self.assertEqual(rec['rows'], [])
        rows = rec['streams']['scaled']
        self.assertEqual(still_check(rows, 3).level, 'steady')
        self.assertEqual(still_check(rows, 5).level, 'motion')
        self.assertEqual(still_check(rows, 11).level, 'bias')
        self.assertIsNone(at_time(rec, 15.5)['hb'])
        self.assertEqual(still_check(rows, 19).level, 'steady')
        self.assertGreater(at_time(rec, 18.1)['pwm'][2], 2000)
        self.assertGreater(abs(at_time(rec, 5)['attitude'][0]), 10)

    def test_output_counts_do_not_call_zero_a_fault(self):
        from telemetry import pwm_summary
        from replay import board_record
        from monitor_demo import sensor_example
        actual = pwm_summary(board_record()['streams']['pwm'])
        self.assertEqual(len(actual),8)
        self.assertEqual((actual[0].low, actual[0].high, actual[0].count), (1000, 1000, 579))
        self.assertIsNone(actual[7].low)
        self.assertEqual(actual[7].zeros, 579)
        self.assertFalse(any(row.outside for row in actual))
        spike = pwm_summary(sensor_example()['streams']['pwm'])[2]
        self.assertEqual(spike.outside, 13)
        self.assertEqual(spike.first, 18.0)

    def test_alarm_navigation_points_to_observable_events(self):
        from monitor_demo import sensor_example
        from replay import board_record
        from telemetry import alarm_events, at_time
        self.assertEqual(alarm_events(board_record()), [])
        rec = sensor_example()
        notices = alarm_events(rec)
        self.assertEqual([n.kind for n in notices], ['bias','heartbeat','pwm'])
        self.assertAlmostEqual(notices[0].time,10,delta=.25)
        self.assertIn('心跳过期',at_time(rec,notices[1].time)['mode'])
        self.assertEqual(notices[-1].time, 18)
        self.assertEqual([n.kind for n in alarm_events(rec,threshold=3)],['heartbeat','pwm'])

    def test_hardware_report_uses_only_observed_streams(self):
        from telemetry_report import render_watch
        from replay import board_record
        from monitor_demo import sensor_example
        rec = board_record()
        rec['source'] = '<img src=x>HIL 台架'
        html = render_watch(rec, time=10, threshold=1, sensor='scaled')
        for phrase in ('579', '296','1000','OUT8','记录未包含 SCALED_IMU','HIL','已上锁','物理引脚'):
            self.assertIn(phrase, html)
        for absent in ('6.29°','PID','<img','<script','实测零偏'):
            self.assertNotIn(absent,html)
        synthetic = render_watch(sensor_example(), time=11, threshold=1, sensor='scaled')
        for phrase in ('合成','Y 轴','2.29','心跳过期','OUT3','2150'):
            self.assertIn(phrase,synthetic)
        self.assertNotIn('296 帧',synthetic)

    def test_raw_recording_retains_imu_and_rejects_broken_frames(self):
        import io
        import json
        from capture_passive import TYPES
        from replay import packets, demo_frames
        self.assertTrue({'SCALED_IMU','HIGHRES_IMU','ATTITUDE','SERVO_OUTPUT_RAW'} <= TYPES)
        t, raw = next(demo_frames())
        valid = json.dumps([t,raw])+'\n'
        for second in ([t-1,raw], [t, raw+raw], [t, raw[:-2]], [t, raw[:-2]+('ff' if raw[-2:]!='ff' else '00')],
                       [t,3], [float('nan'),raw], [t,'00'*1000]):
            with self.assertRaisesRegex(ValueError,'第 2 行'):
                list(packets(io.StringIO(valid+json.dumps(second))))

    def test_report_preserves_capture_origin_and_filter_counts(self):
        from telemetry_report import render_watch
        from replay import board_record, import_capture, CAPTURE
        from records import validate
        for rec in [board_record(), import_capture(CAPTURE)]:
            html = render_watch(validate(rec), time=5,threshold=1,sensor='scaled')
            for part in (CAPTURE.name, '原始 920 条', '接纳 905 条', '排除 15 条', '>1002<'):
                self.assertIn(part,html[:html.index('<table')],part)
            rec['archive']['file'] = '<img src=x>'
            self.assertNotIn('<img src=x>', render_watch(rec,time=5,threshold=1,sensor='scaled'))
            rec['archive']['accepted'] = 921
            with self.assertRaises(ValueError):
                validate(rec)
