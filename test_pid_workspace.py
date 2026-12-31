import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch
from main import QApplication, Window
from test_board_pid import Wire,base
from board_pid import Session
from pid_summary import history,report,telemetry

class PIDWorkspace(unittest.TestCase):
    def test_history_verified_restore_filter_unconfirmed(self):
        with TemporaryDirectory() as d:
            w=Wire()
            old=base(w)
            s=Session(w)
            s.identify()
            s.apply(old,'MC_ROLLRATE_P',.149,d)
            s.restore(base(w),{'MC_ROLLRATE_P':old['values']['MC_ROLLRATE_P']},d)
            events,bad=history(d,old['device'])
            self.assertEqual(bad,0)
            self.assertEqual([e[2] for e in events],['复原','写入'])
            self.assertEqual(events[1][4:7],['0.15','0.149','0.149'])
            self.assertFalse(history(d,base(Wire(3))['device'])[0])
            w.failure='reject'
            with self.assertRaises(ValueError):
                s.apply(old,'MC_PITCH_P',.25,d)
            (Path(d)/'history/PID_before_bad.json').write_text('[]')
            events,bad=history(d)
            self.assertEqual(bad,1)
            self.assertEqual(events[0][6],'未确认')

    def test_overview_report_and_ab(self):
        app=QApplication.instance() or QApplication([])
        with TemporaryDirectory() as d,patch('board_pid_page.folder',return_value=Path(d)),patch('main.list_ports.comports',return_value=[]):
            w=Window()
            self.assertIs(w.tabs.currentWidget(),w.device)
            self.assertTrue(w.tabs.isTabVisible(w.tabs.indexOf(w.mag)))
            self.assertFalse(w.read_pid_btn.isEnabled())
            w.load_monitor('tilt')
            w.tabs.setCurrentWidget(w.device)
            self.assertEqual(w.metrics[0].text(),'930')
            self.assertIn('ID 1/1',telemetry(w.rec)[0])
            w.duel.mode.setCurrentIndex(1)
            w.duel.capture()
            w.duel.pick(80)
            w.duel.signal.setCurrentIndex(3)
            self.assertEqual(w.duel.plot.cursor,80)
            self.assertAlmostEqual(w.duel.plot.series[0][1][80],-77.76738,places=4)
            self.assertTrue(all(x==0 for x in w.duel.plot.series[1][1]))
            self.assertEqual(w.duel.plot.series[0][1][50],0)
            w.duel.signal.setCurrentIndex(0)
            self.assertEqual(len(w.duel.plot.series),3)
            w.duel.groups[0][0].setValue(33)
            w.rec['source']='<script>bad()</script>'
            w.tabs.setCurrentWidget(w.summary)
            html=report(w,[],0)
            self.assertNotIn('<script>',html)
            self.assertEqual(html.count('<svg'),2)
            self.assertNotIn('<td>33.0</td>',html)
            event=['time','PX4 1.7.3 · uid:EXAMPLE','写入','MC_ROLL_P','7','6','6','-14%']
            masked=report(w,[event],0)
            self.assertNotIn('uid:EXAMPLE',masked)
            self.assertIn('设备 1',masked)
            self.assertIn('uid:EXAMPLE',event[1])
            w.load_sample(1)
            self.assertIn('尚未完成 A/B',report(w,[],0))
            w.tabs.setCurrentWidget(w.summary)
            output=Path(d)/'out.html'
            with patch('pid_summary.QFileDialog.getSaveFileName',return_value=(str(output),'')):
                w.summary.export.click()
            self.assertIn('暂无可核对',output.read_text(encoding='utf8'))
            w.close()
