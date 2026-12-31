"""以手算或已知边界验证俯仰实验。无需启动 Qt。"""
import unittest
from control import simulate, metrics


class Response(unittest.TestCase):
    def test_one_second_requires_101_endpoints(self):
        trace = simulate([0, 0, 0], recovery=True)
        # 最后 100 个点均为 0，第一点到末点仅 0.99 秒。
        trace['pitch'][-101] = 1
        self.assertIn('未稳定', metrics(trace, True))
        trace['pitch'][-101] = 0
        trace['pitch'][-102] = 1
        self.assertIn('11.00 s', metrics(trace, True))

    def test_step_pid_terms_explain_the_first_motor_command(self):
        t = simulate([9, 1.5, 3])
        self.assertEqual(t['P'][50], 90)
        self.assertAlmostEqual(t['KiI'][50], .15)
        self.assertEqual(t['D'][50], 0)
        self.assertAlmostEqual(t['u'][50], 90.15)
        self.assertAlmostEqual(t['M1'][50], 1590.15)
        self.assertAlmostEqual(t['rate'][51], 1.6227)
        self.assertAlmostEqual(t['D'][51], -4.8681)

    def test_half_second_of_tilt_can_reverse_first_pair(self):
        # 受限在 +12°，零度目标产生 -12° 误差，半秒恰为 -6 度秒。
        a = simulate([9, 1.5, 3], True, tilt=12, hold=.5)
        b = simulate([9, 1.5, 3], True, True, tilt=12, hold=.5)
        self.assertAlmostEqual(a['I'][0], -6)
        self.assertAlmostEqual(a['M1'][0], 1491)
        self.assertAlmostEqual(a['M2'][0], 1509)
        self.assertEqual(b['M1'][0], 1500)
        self.assertEqual(b['M2'][0], 1500)
        self.assertEqual(a['pitch'][0], b['pitch'][0])

    def test_actuator_limit_is_not_the_integral_limit(self):
        from control import response
        trace = simulate([50, 0, 0])
        self.assertEqual(trace['raw'][50], 500)
        self.assertEqual(trace['u'][50], 450)
        stats = response(trace, False)
        self.assertEqual(stats.first_clipped, 50)
        self.assertEqual(stats.first_integral_limit, None)
        restored = response(simulate([9, 1.5, 3], True), True)
        self.assertIsNone(restored.first_clipped)
        self.assertEqual(restored.first_integral_limit, 0)
        self.assertAlmostEqual(restored.peak, 6.29, places=2)
        self.assertIsNone(restored.settled_at)

    def test_unsettled_only_describes_this_observation(self):
        self.assertIn('观察期内未稳定', metrics(simulate([0,0,0]), False))
        self.assertIn('调节时间 2.80 s', metrics(simulate([9,1.5,3]), False))
        self.assertIn('调节时间 0.00 s', metrics(simulate([9,1.5,3], True, True), True))
