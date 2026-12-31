"""横向复查、实验导出与数据边界。"""
import unittest
import records
import analysis_rc as rc


class Review(unittest.TestCase):
    def test_real_input_summary_respects_scope_and_old_trim(self):
        reports = rc.review(records.example())
        self.assertEqual(len(reports), 8)
        yaw = reports[3]
        self.assertEqual(yaw.delta, -33)
        self.assertEqual(yaw.status, '需复核')
        self.assertEqual(yaw.center,1462)
        self.assertIn('超出死区', ' '.join(yaw.notes))
        right = rc.review(records.sample(1))
        self.assertEqual(right[0].status, '已检查')
        self.assertEqual(right[1].status, '已检查')
        self.assertEqual(right[2].status, '仅静置')
        self.assertIsNone(right[2].coverage)
        self.assertEqual(right[4].status, '仅静置')
        self.assertIsNone(right[4].delta)

    def test_gaps_do_not_shift_window_and_missing_params_are_labeled(self):
        rec = records.sample(2)
        rec['config'].update(rest_start=568, rest=31)
        rec['rows'][0][4] = None
        rec['params'].pop('RC3_MIN')
        reports = rc.review(rec)
        self.assertEqual(reports[4].center, 1499)
        self.assertEqual(reports[4].status, '有缺值')
        self.assertEqual(reports[2].status, '参考值')
        rec['rows'][579][4] = None
        broken = rc.review(rec)[4]
        self.assertIsNone(broken.center)
        self.assertIn('缺值', str(broken.notes))
        for row in rec['rows']:
            row[4] = None
        absent = rc.review(rec)[4]
        self.assertEqual(absent.status, '无数据')
        self.assertIsNone(absent.minimum)

    def test_export_report_keeps_assumptions_and_original_signals_separate(self):
        from report import render
        rec = records.example()
        rec['source'] = '<img src="fake">模拟样本'
        html = render(rec)
        self.assertIn('CH4', html)
        self.assertIn('-33', html)
        self.assertIn('-0.0473', html)
        self.assertIn('+0.0000', html)
        self.assertIn('无时间戳', html)
        self.assertIn('单轴教学模型', html)
        self.assertIn('6.29°', html)
        self.assertIn('1560', html)
        self.assertIn('&lt;img', html)
        self.assertNotIn('<img src="fake"', html)
        self.assertNotIn('<script', html)
        self.assertEqual(rec['params']['RC4_TRIM'], 1495)
        self.assertEqual(html.count('<svg'),2)

    def test_report_explains_why_signals_differ_and_preserves_simulation_labels(self):
        from report import render
        import faults
        rec = records.example()
        html = render(rec)
        self.assertIn('差值 -33', html)
        self.assertIn('1.07 s', html)
        self.assertIn('120.00', html)
        _, injected = faults.inject(faults.CASES[3], 6)
        injected['config'].update(gains=[9,1.5,0], reference=[9,1.5,3], recovery=False)
        demo = render(injected)
        self.assertIn('模拟', demo)
        self.assertIn('68.1%', demo)
        self.assertIn('7.2%', demo)
        self.assertIn('60.9 个百分点', demo)
        self.assertIn('Exp4 启用', demo)

    def test_switch_counts_distinguish_the_window_from_the_whole_record(self):
        import faults
        original, demo = faults.inject(faults.CASES[3], 6)
        notes = ' '.join(rc.review(demo)[4].notes)
        self.assertIn('静置段跨越 99 次', notes)
        self.assertIn('全段跨越 102 次', notes)
        self.assertIn('静置段跨越 0 次', ' '.join(rc.review(original)[4].notes))
        demo['config'].update(rest=0)
        self.assertNotIn('静置段跨越', ' '.join(rc.review(demo)[4].notes))

    def test_classroom_example_runs_without_third_party_packages(self):
        from pathlib import Path
        import subprocess
        import sys
        file = Path(__file__).with_name('walkthrough.py')
        result = subprocess.run([sys.executable, '-S', '-X', 'utf8', str(file)],
                                capture_output=True, encoding='utf8', timeout=15)
        self.assertEqual(result.returncode, 0, result.stderr)
        for expected in ['-0.0473', '1485', '静置段跨越 99 次', '全段跨越 102 次',
                         '90.1500', '1.6227', '7.2%', '68.1%']:
            self.assertIn(expected, result.stdout)

    def test_time_gap_pauses_rest_and_never_counts_an_unobserved_transition(self):
        rec = records.sample(2)
        rec['rows'] = [[1500]*4+[1499 if i < 10 else 1500]+[1500]*3 for i in range(20)]
        rec['config'].update(rest=20, swept=False, swept_channels=[])
        rec['times'] = [i if i < 10 else i+1 for i in range(20)]
        self.assertIn('静置段跨越 1 次', ' '.join(rc.review(rec)[4].notes))
        rec['times'] = [i if i < 10 else i+2 for i in range(20)]
        yaw, switch = rc.review(rec)[3:5]
        self.assertIsNone(yaw.center)
        self.assertIsNone(switch.sigma)
        self.assertIn('接收间隔超过 2 s', ' '.join(yaw.notes))
        self.assertIn('全段跨越 0 次', ' '.join(switch.notes))
        self.assertNotIn('静置时跨越', ' '.join(switch.notes))
        rec['config'].update(rest_start=10, rest=10)
        self.assertEqual(rc.review(rec)[4].center, 1500)

    def test_report_keeps_isolated_samples_and_breaks_long_time_gaps(self):
        from report import render
        rec = records.sample(1)
        rec['rows'] = [[x]+[1500]*7 for x in [999, 1499, 1999, None, 1500, 1500]]
        rec['times'] = [1, 1.1, 5.1, 5.2, 5.3, 5.4]
        rec['config'].update(rest=0)
        rec['cursor'] = 2
        front = render(rec).split('</section>')[0]
        self.assertIn('最长间隔 4.000 s', front)
        self.assertIn('超过 2 s 的间隔 1 处', front)
        self.assertIn('<circle', front, '孤立在断流和缺值之间的第 3 帧必须能看到')
        import re
        trace = re.search(r'<path d="([^"]+)" fill="none"', front)[1]
        self.assertEqual(trace.count('L'), 2, '只能连接第 1、2 帧和第 5、6 帧')
