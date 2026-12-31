"""独立软件自检。所有数值均合成，不读串口，不写串口，不拼接到实采记录。"""
from math import sin, cos, pi, radians
from link import decode, mav
from records import new_record


def sensor_example():
    rec = new_record('合成自检 · 非实测')
    rec['events'] = [
        '此文件的心跳、姿态、六轴和输出均为合成值，仅用于验证软件。',
        '0～4 s 静置，4～8 s 转动，8～12 s 叠加 Y 轴偏置。',
        '12～16 s 暂停生成，恢复后在 18 s 注入 OUT3 超出参考范围的上报值。']
    streams = rec['streams'] = {'hb': [], 'scaled': [], 'pwm': [], 'attitude': []}
    for i in range(501):
        t = i/25
        if 12 <= t < 16:
            continue
        if i % 25 == 0:
            streams['hb'].append([t, 1, 1, mav.MAV_MODE_FLAG_HIL_ENABLED, 3])
        # 俯仰和横滚用平滑的往返运动。将欧拉角变化率投影到机体系。
        w = pi/2
        phase = (t-4)*w if 4 <= t < 8 else 0
        roll = radians(20)*(1-cos(phase))
        pitch = radians(-12)*(1-cos(phase))
        dr = radians(20)*w*sin(phase)
        dp = radians(-12)*w*sin(phase)
        gyro = [dr, dp*cos(roll), -dp*sin(roll)]
        if 8 <= t < 12:
            gyro[1] += .04
        acc = [sin(pitch), -sin(roll)*cos(pitch), -cos(roll)*cos(pitch)]
        imu = mav.MAVLink_scaled_imu_message(i*40, *(round(x*1000) for x in acc+gyro), 0, 0, 0)
        streams['scaled'].append([t, *decode(imu)[1]])
        angles = mav.MAVLink_attitude_message(i*40, roll, pitch, 0, *gyro)
        streams['attitude'].append([t, *decode(angles)[1]])
        shift = round(190*sin(phase))
        out3 = 2150 if 18 <= t < 18.5 else 1500-shift
        streams['pwm'].append([t, 1500+shift, 1500-shift, out3, 1500+shift, 0, 0, 0, 0])
    return rec
