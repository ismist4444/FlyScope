import unittest
from tempfile import TemporaryDirectory
from pathlib import Path
from unittest.mock import patch
from PySide6.QtCore import Qt
from PySide6.QtWidgets import QApplication
from main import Window
from link import mav, Reader, decode
from analysis_rc import calibration, normalized, diagnose
from control import simulate, metrics
import records


class Algorithms(unittest.TestCase):
    def test_trim(self):
        rec = records.example()
        cal, _ = calibration(rec['params'], 4)
        xs = [row[3] for row in rec['rows']]
        self.assertEqual(len(xs), 1035)
        self.assertAlmostEqual(normalized(xs[0], 4, cal), -23/486)
        self.assertIn('-33', diagnose(xs, 4, cal, 300, True, 5)[1])
        self.assertEqual(normalized(1485, 4, cal), 0)
        self.assertEqual(normalized(2100, 4, cal), 1)

    def test_throttle(self):
        cal, _ = calibration({}, 3)
        self.assertEqual([normalized(x, 3, cal) for x in (990, 1010, 2000)], [0, 0, 1])

    def test_switch(self):
        cal, _ = calibration({}, 5)
        self.assertEqual([normalized(x, 5, cal) for x in (999,1499,1500,1999)], [-1,0,0,1])
        self.assertIn('静置时跨越', str(diagnose([1499,1500]*10, 5, cal, 20, False, 5)))

    def test_conditions(self):
        cal, _ = calibration({}, 1)
        self.assertIn('跳过', str(diagnose([1500]*20,1,cal,0,False,5)))
        self.assertIn('无响应', str(diagnose([1500]*20,1,cal,10,True,5)))
        self.assertIn('波动超过', str(diagnose([1490,1510]*10,1,cal,20,False,5)))

    def test_reset(self):
        a = simulate([9,1.5,3], True)
        self.assertEqual([a[k][0] for k in ('M1','M2','M3','M4')], [1560,1440]*2)
        self.assertEqual(max(simulate([9,1.5,3], True, True)['pitch']), 0)
        self.assertEqual(simulate([9,0,3], True)['pitch'], simulate([9,0,3], True, True)['pitch'])

    def test_step(self):
        data = simulate([9,1.5,3])
        self.assertAlmostEqual(data['pitch'][51], .016227)
        self.assertIn('2.80 s', metrics(data, False))
        self.assertIn('未稳定', metrics(simulate([0,0,0]), False))

    def test_records(self):
        with TemporaryDirectory(dir='.') as folder:
            path = Path(folder)/'test.json'
            rec = records.example()
            records.save(path, rec)
            self.assertEqual(records.load(path), rec)
            with self.assertRaises(FileExistsError):
                records.save(path, rec)
            for bad in ({'times': []}, {'rows': [[999]*7]}, {'config': {}}, {'params': {'x': float('nan')}}):
                with self.assertRaises((KeyError, ValueError)):
                    records.validate(dict(rec, **bad))

    def test_invalid_channels(self):
        msg = mav.MAVLink_rc_channels_message(0, 4, *([1500]*3+[65535]*15), 50)
        self.assertEqual(decode(msg)[1], [1500]*3+[None]*5)


class FakePort:
    def __init__(self, v1):
        self.in_waiting = 1
        self.sent = []
        src = mav.MAVLink(None, srcSystem=1, srcComponent=1)
        msgs = [mav.MAVLink_heartbeat_message(2,12,0,0,3,3),
                mav.MAVLink_param_value_message(b'RC4_TRIM',1462,9,40,0),
                mav.MAVLink_rc_channels_message(0,8,*([1499]*18),100)]
        self.frames = [b''.join(m.pack(src, force_mavlink1=v1) for m in msgs), b'', b'']

    def read(self, size):
        if not self.frames:
            raise OSError('模拟拔线')
        return self.frames.pop(0)

    def write(self, data):
        self.sent.append(mav.MAVLink(None).parse_char(data).get_type())

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass


class Desktop(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.app = QApplication.instance() or QApplication([])

    def setUp(self):
        self.w = Window()
        self.w.setAttribute(Qt.WA_DontShowOnScreen)
        self.w.show()
        self.app.processEvents()

    def tearDown(self):
        self.w.dirty = False
        self.w.close()

    def test_link(self):
        w = self.w
        for v1 in [True, False]:
            port = FakePort(v1)
            w.ports.clear()
            w.ports.addItem('TEST','TEST')
            w.ports.setCurrentIndex(0)
            with patch('link.serial.Serial', return_value=port), patch('link.time.monotonic', side_effect=[0,.01,2.5,4]):
                w.connect_device()
                self.assertTrue(w.worker.wait(2000))
            self.app.processEvents()
            self.assertIsNone(w.worker)
            self.assertEqual(w.rec['rows'], [[1499]*8])
            self.assertEqual(w.rec['params']['RC4_TRIM'], 1462)
            self.assertEqual(port.sent, ['PARAM_REQUEST_READ']*2)
            for token in ('心跳超时','遥控数据缺失','模拟拔线','已断开'):
                self.assertIn(token, w.log.toPlainText())
            w.dirty = False

    def test_missing_param(self):
        port = FakePort(False)
        reader = Reader('TEST',115200)
        # 初次缺少 RC1_MIN，随后只补这一项，第二次补读仍失败则停止。
        port.frames.extend([b'']*4)
        with patch('link.KEYS', ['RC4_TRIM','RC1_MIN']), patch(
                'link.time.monotonic', side_effect=[0,.01,.12,.5,1,2,2.5,3]):
            with self.assertRaises(OSError):
                reader.listen(port)
        self.assertEqual(port.sent, ['PARAM_REQUEST_READ']*4)

    def test_samples(self):
        w = self.w
        for i, count in enumerate((1035, 753, 1000)):
            w.sample.menu().actions()[i].trigger()
            self.assertEqual(len(w.rec['rows']), count)
        w.choose(5)
        self.assertTrue(w.swept.isChecked())

    def test_fault_page(self):
        w = self.w
        w.tabs.setCurrentWidget(w.fault)
        for index, note in enumerate(('超出死区', '波动超过', '端点覆盖不足', '跨越 99 次')):
            w.fault.kind.setCurrentIndex(index)
            self.assertIn(note, w.fault.after.text())
        self.assertEqual(w.rec['rows'][5][4], 1499)
        w.fault.inspect.click()
        self.assertEqual(w.ch, 5)
        self.assertEqual(w.slider.value(), 5)
        self.assertIn('·    启用', w.trial.text())
        self.assertEqual(w.rec['rows'][5][4], 1500)
        self.assertTrue(w.rec['source'].startswith('模拟'))

    def test_injection(self):
        from faults import CASES, inject, evidence
        for case in CASES:
            baseline = records.sample(case.sample_id)
            for amount in (case.low, case.initial, case.high):
                original, modified = inject(case, amount)
                records.validate(modified)
                self.assertEqual(original['rows'], baseline['rows'])
                self.assertEqual(original['params'], modified['params'])
                j = case.channel-1
                for i, (a, b) in enumerate(zip(original['rows'], modified['rows'])):
                    self.assertEqual(a[:j]+a[j+1:], b[:j]+b[j+1:])
                    if case != CASES[2]:
                        if i >= original['config']['rest']:
                            self.assertEqual(a, b)
        for amount, expected in [(10,'在死区内'), (11,'超出死区')]:
            _, result = inject(CASES[0], amount)
            self.assertIn(expected, str(evidence(result, CASES[0])))
        _, stuck = inject(CASES[2], 0)
        self.assertIn('无响应', str(evidence(stuck, CASES[2])))

    def test_reopen(self):
        w = self.w
        with TemporaryDirectory(dir='.') as folder:
            path = str(Path(folder)/'play.json')
            w.slider.setValue(512)
            w.lab.view.setCurrentIndex(3)
            w.trim.setValue(1470)
            with patch('main.QFileDialog.getSaveFileName', return_value=(path,'')):
                w.save_file()
            w.demo()
            with patch('main.QFileDialog.getOpenFileName', return_value=(path,'')):
                w.open_file()
            self.assertEqual(w.trim.value(),1470)
            self.assertEqual(w.lab.view.currentIndex(),3)
            self.assertEqual(w.slider.value(),512)

    def test_scope(self):
        w = self.w
        w.choose(6)
        self.assertFalse(w.swept.isChecked())
        self.assertIn('跳过', w.notes.text())
        w.choose(4)
        self.assertTrue(w.swept.isChecked())
        w.swept.setChecked(False)
        w.choose(5)
        w.choose(4)
        self.assertFalse(w.swept.isChecked())

    def test_ui(self):
        w = self.w
        self.assertIn('-0.0473', w.trial.text())
        w.channels[4].click()
        self.assertIn('未启用', w.trial.text())
        w.rec['rows'][0][4] = 1500
        w.frame()
        self.assertNotIn('未启用', w.trial.text())
        w.play.click()
        w.last -= .5
        w.tick()
        self.assertGreaterEqual(w.slider.value(), 15)
        w.play.click()
        w.lab.mode.setCurrentIndex(0)
        self.assertIn('7.2%', w.lab.result.text())
        w.lab.mode.setCurrentIndex(1)
        w.lab.view.setCurrentIndex(3)
        self.assertEqual(len(w.lab.graph.series), 4)
        w.install(records.example())
        self.assertEqual(w.slider.value(), 0)
