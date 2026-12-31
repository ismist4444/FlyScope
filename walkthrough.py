"""答辩跟读入口。只用 Python 标准库和项目里的计算函数，不开窗口或串口。"""
from analysis_rc import calibration, explain_input, review, trial_calibration
from control import explain_step, metrics, simulate
from faults import CASES, inject
from records import sample


def show(sections):
    for title, lines in sections:
        print(title)
        for line in lines:
            print('   ', line)


def yaw():
    print('\n【实测】为什么偏航回中后仍有指令？')
    record = sample(0)
    x = record['rows'][0][3]                 # 第 1 帧，第 4 路
    cal, quality = calibration(record['params'], 4)
    print(f'CH4 = {x} μs，{quality}')
    trial = trial_calibration(4, cal, trim=1462, dz=10)
    show(explain_input(x, 4, cal, trial))


def switch():
    print('\n【模拟副本】为什么同一段信号出现两种计数？')
    case = next(c for c in CASES if c.key == 'switch')
    original, changed = inject(case, 6)       # 改成 5，再预测一次
    for record in (original, changed):
        print(record['source'])
        for note in review(record)[4].notes:
            print('   ', note)


def pitch():
    print('\n【教学模型】哪一帧的输出改变了下一帧的姿态？')
    gains = [9, 1.5, 3]
    trace = simulate(gains)
    show(explain_step(trace, 50, gains))     # 下标 50 对应 0.50 秒
    print('默认增益   ', metrics(trace, False))
    print('去掉微分   ', metrics(simulate([9, 1.5, 0]), False))


if __name__ == '__main__':
    yaw()
    switch()
    pitch()
