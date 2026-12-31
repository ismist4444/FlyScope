"""桌面验收。按用户真实选择与图表结果核对实验行为。"""
from pathlib import Path
import unittest
from unittest.mock import patch
from PySide6.QtCore import Qt, QPoint
from PySide6.QtWidgets import QApplication
from PySide6.QtTest import QTest
from main import Window


class Experiments(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.w = Window()
        self.w.setAttribute(Qt.WA_DontShowOnScreen)
        self.w.steps.setAttribute(Qt.WA_DontShowOnScreen)
        self.w.show()
        self.lab = self.w.lab
        self.w.tabs.setCurrentWidget(self.lab)
        self.app.processEvents()

    def tearDown(self):
        self.w.dirty = False
        self.w.close()

    def test_teacher_can_inspect_the_first_step_and_jump_to_peak(self):
        lab = self.lab
        lab.mode.setCurrentIndex(0)
        lab.start_btn.click()
        self.assertIn('90.15', lab.equation.text())
        self.assertIn('1590.15', lab.motors.text())
        lab.peak_btn.click()
        self.assertIn('1.90 s', lab.position.text())
        lab.settle_btn.click()
        self.assertIn('3.30 s', lab.position.text())

    def test_tilt_and_controller_view_survive_save_and_reopen(self):
        import tempfile
        lab = self.lab
        lab.tilt.setValue(12)
        lab.hold.setValue(.50)
        lab.view.setCurrentIndex(4)
        lab.start_btn.click()
        self.assertIn('1491.00', lab.motors.text())
        lab.cursor.setValue(207)
        with tempfile.NamedTemporaryFile(dir='.', suffix='.json', delete=True) as target:
            path = target.name + '.copy'
            try:
                with patch('main.QFileDialog.getSaveFileName', return_value=(path,'')):
                    self.w.save_btn.click()
                self.w.load_sample(2)
                self.assertEqual(lab.tilt.value(), -85.74)
                with patch('main.QFileDialog.getOpenFileName', return_value=(path,'')):
                    self.w.open_btn.click()
                self.assertEqual(lab.view.currentIndex(), 4)
                self.assertEqual(lab.cursor.value(), 207)
                lab.start_btn.click()
                self.assertIn('1491.00', lab.motors.text())
            finally:
                Path(path).unlink(missing_ok=True)

    def test_step_has_two_comparable_sets_of_gains(self):
        lab = self.lab
        lab.mode.setCurrentIndex(0)
        lab.pin.click()
        lab.gains[2].setValue(0)
        self.assertIn('68.1%', lab.result.text())
        self.assertIn('7.2%', lab.result.text())
        self.assertEqual(len(lab.graph.series), 3)
        self.assertIn('超调增加 60.9', lab.detail.text())
        lab.unpin.click()
        self.assertNotIn('7.2%', lab.result.text())
        lab.gains[0].setValue(50)
        lab.view.setCurrentIndex(5)
        self.assertIn('限幅', lab.detail.text())
        lab.clip_btn.click()
        self.assertIn('450.00', lab.equation.text())

    def test_clicking_plot_selects_an_existing_sample(self):
        lab = self.lab
        graph = lab.graph
        QTest.mouseClick(graph, Qt.LeftButton, pos=QPoint(graph.width()-18, graph.height()//2))
        self.assertIn('12.00 s', lab.position.text())
        self.w.tabs.setCurrentWidget(self.w.rc)
        self.w.load_sample(2)
        self.app.processEvents()
        self.w.play.click()
        QTest.mouseClick(self.w.plot, Qt.LeftButton, pos=QPoint(12, 65))
        self.assertFalse(self.w.playing)
        self.assertEqual(self.w.slider.value(), 0)
        self.assertIn('s', self.w.position.text())

    def test_long_record_cursor_can_advance_faster_than_20hz(self):
        # 运行时本机已有基准约 380 ms/帧，门槛留给普通 Windows 笔记本。
        import time
        import records
        w = self.w
        w.tabs.setCurrentWidget(w.rc)
        rec = records.sample(2)
        rec['rows'] = rec['rows'] * 100
        rec['times'] = None
        w.install(rec)
        self.app.processEvents()
        start = time.perf_counter()
        for index in range(10001, 10005):
            w.slider.setValue(index)
            self.app.processEvents()
        delay = (time.perf_counter()-start)/4
        self.assertLess(delay, .05, f'游标每帧耗时 {delay*1000:.1f} ms')
        self.assertEqual(w.slider.value(), 10004)

    def test_large_log_can_open_without_losing_an_isolated_peak(self):
        import records
        import time
        w = self.w
        w.tabs.setCurrentWidget(w.rc)
        data = records.example()
        data['rows'] = [[1500]*8 for _ in range(500000)]
        pattern = [row[3] for row in records.example()['rows']]
        for i, row in enumerate(data['rows']):
            row[3] = pattern[i % len(pattern)]
        data['rows'][250012][3] = 1999
        start = time.perf_counter()
        w.install(data)
        self.app.processEvents()
        delay = time.perf_counter()-start
        self.assertIn('1999', w.stats.text())
        self.assertLess(delay, .60)
        # 图上方中间应有一条向上的青色峰值，不能在取样时漏掉。
        image = w.plot.grab().toImage()
        region = [image.pixelColor(x,y) for x in range(image.width()//2, image.width()//2+80)
                  for y in range(image.height()//3, image.height()//2)]
        self.assertTrue(any(c.green()-c.red() > 40 for c in region))




    def test_trial_for_each_channel_survives_round_trip(self):
        import records
        w = self.w
        w.tabs.setCurrentWidget(w.rc)
        w.trim.setValue(1464)
        w.dz.setValue(14)
        w.channels[0].click()
        w.trim.setValue(1470)
        w.channels[3].click()
        self.assertEqual((w.trim.value(), w.dz.value()), (1464, 14))
        snapshot = records.validate(w.snapshot())
        self.assertEqual(snapshot['params']['RC4_TRIM'], 1495)
        w.load_sample(2)
        w.install(snapshot)
        w.channels[0].click()
        self.assertEqual(w.trim.value(), 1470)
        w.channels[3].click()
        w.revert.click()
        w.channels[0].click()
        self.assertEqual(w.trim.value(), 1470)
        w.channels[3].click()
        self.assertEqual(w.trim.value(), 1495)

    def test_select_middle_gear_window_by_cursor(self):
        w = self.w
        w.load_sample(2)
        w.choose(5)
        w.slider.setValue(568)
        w.start_here.click()
        w.rest.setValue(31)
        self.assertIn('中值 1499', w.notes.text())
        self.assertIn('569', w.notes.text())
        self.assertNotIn('静置时跨越', w.notes.text())
        self.assertIn('标准差 0.00', w.notes.text())
        snapshot = w.snapshot()
        w.load_sample(0)
        w.install(snapshot)
        self.assertEqual(w.begin.value(), 569)
        w.begin.setValue(568)
        self.assertIn('静置时跨越', w.notes.text())
        w.begin.setValue(995)
        self.assertIn('不足', w.notes.text())

    def test_window_zoom_respects_real_frame_indices(self):
        w = self.w
        w.load_sample(2)
        w.choose(5)
        w.begin.setValue(569)
        w.rest.setValue(31)
        w.zoom.click()
        self.assertTrue(w.zoom.isChecked())
        self.assertEqual(w.slider.value(), 568)
        self.assertEqual(w.slider.minimum(),568)
        self.assertEqual(w.slider.maximum(),598)
        self.assertEqual(len(w.plot.x),31)
        QTest.mouseClick(w.plot, Qt.LeftButton, pos=QPoint(w.plot.width()-2, 60))
        self.assertEqual(w.slider.value(),598)
        w.zoom.click()
        self.assertEqual(w.slider.value(),598)
        self.assertEqual(len(w.plot.x),1000)
        w.zoom.click()
        w.begin.setValue(995)
        self.assertFalse(w.zoom.isChecked())
        self.assertEqual(w.slider.maximum(),999)

    def test_local_trial_chart_does_not_change_measured_values(self):
        w = self.w
        w.tabs.setCurrentWidget(w.rc)
        w.zoom.click()
        w.display.setCurrentIndex(1)
        original, trial = [ys for _, ys in w.plot.series]
        self.assertAlmostEqual(original[0], -23/486)
        self.assertEqual(trial[0], 0)
        w.revert.click()
        self.assertEqual(w.plot.series[0][1], w.plot.series[1][1])
        self.assertEqual(w.rec['rows'][0][3], 1462)
        w.fault.kind.setCurrentIndex(3)
        w.fault.inspect.click()
        w.display.setCurrentIndex(1)
        w.zoom.click()
        self.assertEqual(w.plot.series[0][1][4:6], [0,0])
        self.assertEqual(w.plot.series[1][1][4:6], [0,1])

    def test_axis_labels_for_small_commands_and_discrete_frames(self):
        from widgets import axis_ticks
        y = [s for _,s in axis_ticks(-.14733, .1)]
        self.assertEqual(len(set(y)), 5)
        self.assertNotIn('-0.0', y)
        self.assertEqual([s for _,s in axis_ticks(569,599,frames=True)],
                         ['569','576','584','592','599'])
        self.assertEqual(len(axis_ticks(1,1,frames=True)), 1)
        self.assertEqual(len(axis_ticks(1,2,frames=True)), 2)

    def test_summary_follows_switched_sample_and_links_back_to_signal(self):
        w = self.w
        page = w.review
        w.tabs.setCurrentWidget(page)
        self.assertEqual(page.table.rowCount(), 8)
        page.table.selectRow(3)
        self.assertIn('-33', page.notes.text())
        page.open_channel.click()
        self.assertIs(w.tabs.currentWidget(), w.rc)
        self.assertEqual(w.ch, 4)
        w.load_sample(1)
        w.tabs.setCurrentWidget(page)
        page.table.selectRow(1)
        self.assertIn('+2', page.notes.text())
        page.table.selectRow(2)
        self.assertIn('跳过', page.notes.text())

    def test_export_targets_the_selected_channel_and_is_create_only(self):
        import tempfile
        page = self.w.review
        self.w.tabs.setCurrentWidget(page)
        page.table.selectRow(1)
        with tempfile.NamedTemporaryFile(dir='.', delete=True) as tmp:
            target = Path(tmp.name+'.html')
            try:
                with patch('review_page.QFileDialog.getSaveFileName', return_value=(str(target),'')):
                    page.export_btn.click()
                    contents = target.read_text(encoding='utf8')
                    self.assertIn('CH2　俯仰', contents)
                    self.assertIn('保留积分', contents)
                    page.table.selectRow(3)
                    with patch('review_page.QMessageBox.warning') as warning:
                        page.export_btn.click()
                        self.assertTrue(warning.called)
                    self.assertEqual(target.read_text(encoding='utf8'), contents)
            finally:
                target.unlink(missing_ok=True)

    def test_guide_opens_the_chapter_for_the_active_page(self):
        w = self.w
        with patch('main.QDialog.show'):
            for page, chapter in ((w.lab,'俯仰闭环'),(w.fault,'故障注入'),(w.review,'实验复查')):
                w.tabs.setCurrentWidget(page)
                w.help_btn.click()
                self.assertEqual(w.guide_body.textCursor().selectedText(),chapter)

    def test_small_teaching_screen_can_reach_controls(self):
        w = self.w
        w.resize(850, 520)
        self.app.processEvents()
        self.assertLessEqual(w.width(), 850)
        self.assertLessEqual(w.height(), 520)
        for tab in range(w.tabs.count()):
            w.tabs.setCurrentIndex(tab)
            self.app.processEvents()
            area = w.centralWidget()
            self.assertTrue(area.verticalScrollBar().maximum() > 0)

    def test_model_and_injected_data_always_identify_their_source(self):
        w = self.w
        self.assertIn('仿真', w.source.text())
        self.assertNotIn('校准前', w.source.text())
        self.assertFalse(w.windowIcon().isNull())
        w.tabs.setCurrentWidget(w.fault)
        self.assertIn('副本', w.source.text())
        w.fault.inspect.click()
        self.assertIn('模拟', w.source.text())
        w.load_sample(1)
        self.assertIn('实板', w.source.text())

    def test_still_window_is_marked_and_clipped_without_data_loss(self):
        w = self.w
        w.load_sample(1)
        self.assertEqual(w.plot.window_range, (0,49))
        w.rest.setValue(0)
        self.assertIsNone(w.plot.window_range)
        w.rest.setValue(20)
        w.begin.setValue(25)
        self.assertEqual(w.plot.window_range, (24,43))
        w.zoom.click()
        self.assertIsNone(w.plot.window_range)
        self.assertEqual(w.channels[0].accessibleName(), 'CH1 横滚 1477 μs')

    def test_busy_port_preserves_previous_work_and_error_message(self):
        w = self.w
        w.load_sample(2)
        w.choose(4)
        w.trim.setValue(1469)
        w.slider.setValue(598)
        before = w.snapshot()
        w.ports.clear()
        w.ports.addItem('Test', 'SIM')
        w.ports.setCurrentIndex(0)
        with patch('link.serial.Serial', side_effect=OSError('设备被占用')):
            w.connect_btn.click()
            self.assertTrue(w.worker.wait(2000))
        self.app.processEvents()
        self.assertIsNone(w.worker)
        self.assertEqual(len(w.rec['rows']),1000)
        self.assertEqual(w.snapshot(), before)
        self.assertIn('设备被占用', w.log.toPlainText())
        self.assertIn('保留', w.state.text())
        self.assertTrue(w.connect_btn.isEnabled())

    def test_refresh_prefers_px4_and_does_not_guess_unidentified_ports(self):
        from types import SimpleNamespace
        w = self.w
        w.ports.clear()
        bluetooth = SimpleNamespace(device='COM4', description='Bluetooth', vid=None, pid=None)
        px4 = SimpleNamespace(device='COM12', description='PX4 FMU', vid=0x26ac, pid=0x0011)
        with patch('main.list_ports.comports',return_value=[bluetooth,px4]):
            w.scan.click()
            self.assertEqual(w.ports.currentData(),'COM12')
            w.ports.setCurrentIndex(0)
            w.scan.click()
            self.assertEqual(w.ports.currentData(),'COM4')
        w.ports.clear()
        with patch('main.list_ports.comports',return_value=[bluetooth]):
            w.scan.click()
            self.assertIsNone(w.ports.currentData())


    def test_offline_packets_can_demonstrate_timeout_without_owning_device(self):
        w = self.w
        w.tabs.setCurrentWidget(w.device)
        original = w.snapshot()
        with patch('link.serial.Serial', side_effect=AssertionError('不应打开串口')):
            demo = w.demo_link
            demo.gap.click()
            self.assertIn('心跳超时', demo.status.text())
            self.assertIn('124', demo.summary.text())
            demo.interrupt.click()
            self.assertIn('接收中', demo.status.text())
            demo.slider.setValue(demo.slider.maximum())
            self.assertIn('301', demo.summary.text())
            self.assertIn('296', demo.summary.text())
            demo.play.click()
            self.assertTrue(demo.timer.isActive())
            w.tabs.setCurrentWidget(w.rc)
            self.assertFalse(demo.timer.isActive())
        self.assertIsNone(w.worker)
        self.assertEqual(w.snapshot(),original)

    def test_1050x705_shows_full_offline_demo(self):
        from widgets import STYLE
        self.w.setStyleSheet(STYLE)
        self.w.resize(1050,705)
        self.w.tabs.setCurrentWidget(self.w.device)
        self.w.demo_link.gap.click()
        self.app.processEvents()
        self.assertEqual(self.w.centralWidget().verticalScrollBar().maximum(),0)
        self.assertEqual(self.w.centralWidget().horizontalScrollBar().maximum(),0)

    def test_frame_math_uses_the_selected_sample_and_pauses_playback(self):
        w = self.w
        w.tabs.setCurrentWidget(w.rc)
        w.play.click()
        w.explain_btn.click()
        self.assertFalse(w.playing)
        self.assertTrue(w.steps.isVisible())
        text = w.steps.body.toPlainText()
        for expected in ('第 1 帧', 'CH4', '1495 − 10 = 1485', '-23 / 486', '-0.0473',
                         '试算', '1462', '死区内', '0.0000', 'analysis_rc.normalized'):
            self.assertIn(expected, text)
        w.steps.close()
        self.assertEqual(w.rec['params']['RC4_TRIM'], 1495)
        w.trim.setValue(999)
        w.explain_btn.click()
        self.assertIn('试算参数越界', w.steps.body.toPlainText())

    def test_missing_input_does_not_manufacture_a_command(self):
        import records
        w = self.w
        rec = records.example()
        rec['rows'][0][3] = None
        w.install(rec)
        w.tabs.setCurrentWidget(w.rc)
        w.explain_btn.click()
        text = w.steps.body.toPlainText()
        self.assertIn('缺值', text)
        self.assertNotIn('None', text)
        self.assertNotIn('0.0000', text)

    def test_explain_switch_transition_even_when_gear_stays_in_neutral(self):
        w = self.w
        w.tabs.setCurrentWidget(w.fault)
        w.fault.kind.setCurrentIndex(3)
        w.fault.inspect.click()
        w.explain_btn.click()
        text = w.steps.body.toPlainText()
        self.assertIn('第 6 帧', text)
        self.assertIn('1250', text)
        self.assertIn('1750', text)
        self.assertIn('逻辑档位 0', text)
        self.assertIn('1500 ≥ 1500', text)
        self.assertIn('Exp4 启用', text)
        w.steps.close()
        w.slider.setValue(4)
        w.explain_btn.click()
        self.assertIn('1499 < 1500', w.steps.body.toPlainText())
        self.assertIn('Exp4 未启用', w.steps.body.toPlainText())

    def test_explain_throttle_uses_minimum_even_for_reverse(self):
        import records
        w = self.w
        rec = records.sample(2)
        rec['params']['RC3_REV'] = -1
        w.install(rec)
        w.tabs.setCurrentWidget(w.rc)
        w.slider.setValue(999)
        w.explain_btn.click()
        text = w.steps.body.toPlainText()
        self.assertIn('1518', text)
        self.assertIn('1066', text)
        self.assertIn('反向', text)
        self.assertIn('中位不参与', text)
        self.assertIn('0.5211', text)

    def test_one_controller_step_is_explained_from_the_trace(self):
        lab = self.lab
        lab.mode.setCurrentIndex(0)
        lab.start_btn.click()
        lab.explain_btn.click()
        text = self.w.steps.body.toPlainText()
        for phrase in ('单轴教学模型', '0.50 s', '10.0000', '0.1000', '90.0000', '0.1500',
                       '90.1500', '1590.15', '1.6227', '0.0162', 'PID.update'):
            self.assertIn(phrase, text)
        self.w.steps.close()
        lab.cursor.setValue(1200)
        lab.explain_btn.click()
        self.assertIn('记录末帧', self.w.steps.body.toPlainText())

    def test_explain_controller_history_and_selected_reset_group(self):
        lab = self.lab
        lab.tilt.setValue(12)
        lab.hold.setValue(.5)
        lab.start_btn.click()
        lab.explain_btn.click()
        text = self.w.steps.body.toPlainText()
        self.assertIn('保留组', text)
        self.assertIn('12°', text)
        self.assertIn('0.50 s', text)
        self.assertIn('-6.0000', text)
        self.assertIn('1491.00', text)
        self.w.steps.close()
        lab.view.setCurrentIndex(3)
        lab.explain_btn.click()
        reset = self.w.steps.body.toPlainText()
        self.assertIn('清零组', reset)
        self.assertIn('1500.00', reset)
        self.assertNotIn('1491.00', reset)
        with patch('main.QDialog.show'):
            self.w.steps.guide_btn.click()
            self.assertEqual(self.w.guide_body.textCursor().selectedText(), '俯仰闭环')

    def test_review_explains_host_timestamps_without_guessing_lost_packets(self):
        w = self.w
        w.tabs.setCurrentWidget(w.review)
        self.assertIn('无时间戳', w.review.timing.text())
        w.load_sample(1)
        w.tabs.setCurrentWidget(w.review)
        text = w.review.timing.text()
        self.assertIn('同时间戳 174 对', text)
        self.assertIn('最长间隔 0.266 s', text)
        self.assertIn('10.06 帧/s', text)
        self.assertNotIn('丢包', text)
        self.assertIn('超过 2 s 的间隔 0 处', text)

    def test_gap_sample_can_be_inspected_without_changing_replay(self):
        w = self.w
        w.demo_link.gap.click()
        with patch('link.serial.Serial', side_effect=AssertionError('不得开串口')):
            w.sample.menu().actions()[3].trigger()
        self.assertEqual(w.demo_link.slider.value(), 14000)
        self.assertEqual(len(w.rec['rows']), 256)
        self.assertIn('模拟', w.rec['source'])
        self.assertEqual(w.slider.value(), 96)
        self.assertEqual(w.rec['times'][95:97], [9.922, 14.031])
        self.assertIn('接收间隔超过 2 s', w.notes.text())
        self.assertIn('参考值', w.base.text())
        w.tabs.setCurrentWidget(w.review)
        self.assertIn('最长间隔 4.109 s', w.review.timing.text())
        self.assertIn('超过 2 s 的间隔 1 处', w.review.timing.text())
        self.assertIsNone(w.review.reports[4].center)

    def test_replay_gap_is_not_reported_as_a_clean_check_and_has_a_source_chapter(self):
        w = self.w
        w.gap_sample.trigger()
        with patch('main.QDialog.show'):
            w.help_btn.click()
            self.assertEqual(w.guide_body.textCursor().selectedText(), '通信断流')
        w.tabs.setCurrentWidget(w.review)
        self.assertIn('8 路依据不足', w.review.heading.text())
        w.load_sample(1)
        w.tabs.setCurrentWidget(w.review)
        self.assertNotIn('8 路依据不足', w.review.heading.text())
