"""需要实板时才使用的命令行工具。默认启动 FlyScope 不会执行此文件。"""
from datetime import datetime
from pathlib import Path
from main import QApplication, Window, Qt, QTimer, records, list_ports
from link import KEYS


def is_new_capture(old, current):
    """连接失败时，窗口恢复原 rows 对象，不能将它当作本次实测。"""
    return (current['rows'] is not old['rows'] and bool(current['rows'])
            and current['times'] is not None and len(current['times']) == len(current['rows']))


def run(port, duration):
    if not any(p.device == port and p.vid == 0x26ac and p.pid == 0x0011
               for p in list_ports.comports()):
        raise ValueError('没有找到指定的课程板端口')
    if not 1 <= duration <= 3600:
        raise ValueError('采集时长应为 1～3600 秒')
    app = QApplication([])
    w = Window()
    old = w.rec
    w.setAttribute(Qt.WA_DontShowOnScreen)
    w.show()
    w.ports.setCurrentIndex(w.ports.findData(port))
    w.connect_btn.click()
    if not w.worker:
        raise RuntimeError(w.state.text())

    def progress():
        print(w.state.text(), len(w.rec['rows']), '缺少', set(KEYS)-w.rec['params'].keys(), flush=True)

    def stop():
        if w.worker:
            w.connect_btn.click()

    def finish():
        progress()
        if not is_new_capture(old, w.rec):
            print('未产生新记录，跳过保存')
            app.exit(1)
            return
        try:
            path = Path('sessions') / (datetime.now().strftime('RC_%Y%m%d_%H%M%S')+'.json')
            path.parent.mkdir(exist_ok=True)
            w.slider.setValue(0)
            records.save(path, w.snapshot())
            restored = records.load(path)
            assert restored['rows'] == w.rec['rows']
            print(path, '已复读验证', flush=True)
        finally:
            w.dirty = False
            app.quit()

    timer = QTimer()
    timer.timeout.connect(progress)
    timer.start(5000)
    w.worker.finished.connect(lambda: QTimer.singleShot(200, finish))
    QTimer.singleShot(duration*1000, stop)
    return app.exec()


if __name__ == '__main__':
    import argparse
    cli = argparse.ArgumentParser(description='仅用于实板采集，请明确指定串口和秒数')
    cli.add_argument('port')
    cli.add_argument('duration', type=int)
    opts = cli.parse_args()
    raise SystemExit(run(opts.port, opts.duration))
