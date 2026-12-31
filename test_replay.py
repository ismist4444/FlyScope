import unittest
from unittest.mock import patch


class ReplayTests(unittest.TestCase):
    def test_real_capture_counts_are_separate_from_packets_after_heartbeat(self):
        from replay import Replay
        with patch('link.serial.Serial',side_effect=AssertionError('离线演示不应打开串口')):
            session = Replay()
            session.seek(.75)
            self.assertEqual(session.counts['RC_CHANNELS'], 2)
            self.assertIsNone(session.last_rc)
            self.assertIn('等待',session.status)
            session.seek(30)
            self.assertEqual(session.counts['HEARTBEAT'],30)
            self.assertEqual(session.counts['RC_CHANNELS'],301)
            self.assertEqual(session.counts['SERVO_OUTPUT_RAW'],589)
            self.assertEqual(session.accepted,296)
            self.assertEqual(session.last_rc[:5],[1477,1505,1066,1463,999])
            self.assertIn('心跳正常',session.status)


    def test_simulated_gap_can_be_replayed_and_rewound(self):
        from replay import Replay
        demo = Replay()
        demo.seek(9.9, interrupt=True)
        self.assertIn('接收中', demo.status)
        demo.seek(12.4, interrupt=True)
        self.assertIn('遥控数据缺失', demo.status)
        demo.seek(13.5, interrupt=True)
        self.assertIn('心跳超时', demo.status)
        demo.seek(14.6, interrupt=True)
        self.assertIn('心跳超时', demo.status)
        demo.seek(15, interrupt=True)
        self.assertIn('接收中', demo.status)
        demo.seek(30, interrupt=True)
        self.assertEqual(demo.skipped,124)
        self.assertEqual(demo.accepted,256)
        demo.seek(13.5, interrupt=False)
        self.assertIn('接收中', demo.status)
        demo.seek(30, interrupt=False)
        self.assertEqual(demo.skipped,0)
        self.assertEqual(demo.accepted,296)

    def test_damaged_demo_asset_does_not_prevent_program_start(self):
        from pathlib import Path
        from tempfile import NamedTemporaryFile
        from main import Window, QApplication
        app = QApplication.instance() or QApplication([])
        with NamedTemporaryFile('w', dir='.', encoding='utf8', delete=False) as f:
            f.write('[0.2,"fe0000"]')
            path = Path(f.name)
        try:
            with patch('replay.CAPTURE',path):
                w = Window()
                self.assertFalse(w.demo_link.isEnabled())
                self.assertEqual(len(w.rec['rows']),1035)
                w.close()
        finally:
            path.unlink()

    def test_failed_bench_run_does_not_export_previous_sample(self):
        from bench_check import is_new_capture
        import records
        old = records.example()
        self.assertFalse(is_new_capture(old, old))
        current = records.new_record('COM12 / 115200')
        self.assertFalse(is_new_capture(old, current))
        current['rows'].append([1500]*8)
        current['times'].append(.5)
        self.assertTrue(is_new_capture(old, current))
