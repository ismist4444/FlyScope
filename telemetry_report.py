"""单独导出飞控输入与输出报告，内容只取当前记录。"""
from html import escape
from report import STYLE, chart, table
from telemetry import at_time, alarm_events, pwm_summary, still_check, time_bounds


def values(row, unit='', limit=3):
    if not row:
        return '无有效数据'
    return ' / '.join('—' if x is None else f'{x:z.2f}' if isinstance(x, float) else str(x)
                      for x in row[:limit])+unit


def render_watch(rec, *, time, threshold, sensor, view=0, channel=0):
    streams = rec.get('streams', {})
    begin, end = time_bounds(rec)
    snap = at_time(rec, time)
    imu = streams.get(sensor, [])
    pulses = streams.get('pwm', [])
    result = still_check(imu, time, threshold)
    chip = sensor.upper()+'_IMU'
    counts = (f"心跳 {len(streams.get('hb', []))}　·　遥控 {len(rec['rows'])}　·　"
              f"输出 {len(pulses)}　·　{chip} {len(imu)}　·　姿态 {len(streams.get('attitude', []))}")
    info = result.note if imu else f'记录未包含 {chip}，不估计零偏。'
    if result.mean:
        info += f'　窗口 {result.count} 帧，XYZ 均值 {values(result.mean)} °/s，平均模长 {result.gravity:.2f} m/s²。'
    if view == 4:
        axis = rec['times'] or []
        curves = [(f'CH{channel+1}', [r[channel] for r in rec['rows']])] if axis else []
    elif view == 0:
        axis = [r[0] for r in pulses]
        curves = [(f'OUT{channel+1}', [r[channel+1] for r in pulses])]
    else:
        frames = streams.get('attitude', []) if view == 3 else imu
        axis = [r[0] for r in frames]
        names = ['横滚', '俯仰', '偏航'] if view == 3 else ['X', 'Y', 'Z']
        curves = [(name, [r[i] for r in frames]) for i, name in enumerate(names, 4 if view == 2 else 1)]
    title = ('输出上报 μs', '角速度 °/s', '加速度 m/s²', '姿态 °', '遥控输入 μs')[view]
    graph = chart(axis, curves, title+'  /  时间 s', whole_us=view in (0, 4))
    stats = []
    for i, item in enumerate(pwm_summary(pulses)):
        current = snap['pwm'][i] if snap['pwm'] else '—'
        span = f'{item.low}～{item.high}' if item.count else '—'
        first = '—' if item.first is None else f'{item.first:.3f}'
        stats.append([f'OUT{i+1}', current, span, item.zeros, item.outside, first])
    summary = (table(['通道', '游标值', '全段非零范围', '零值帧数', '超参考帧数', '首次超参考 / s'], stats)
               if pulses else '<p>未收到第 0 组 SERVO_OUTPUT_RAW。</p>')
    warnings = '　·　'.join(f'{n.time:.3f} s {n.text}' for n in alarm_events(rec, threshold, sensor))
    prearm = [line for line in rec['events'] if line.startswith('PreArm:')]
    if prearm:
        warnings += f' 记录含 {len(prearm)} 项飞控预检提示，请查阅设备与记录。'
        if any('Accel calibration' in line for line in prearm):
            warnings += '飞控提示加速度计待校准，姿态仅供观察相对变化。'
    synthetic = rec['source'].startswith('合成')
    origin = ('合成软件自检，数据由电脑生成。' if synthetic
              else '上报值不证明物理引脚电平或执行器动作。')
    status = '合成心跳，非实测' if synthetic and snap['hb'] else snap['mode']
    provenance = ''
    if archive := rec.get('archive'):
        total, accepted = archive['total'], archive['accepted']
        provenance = (f'<p class="small">{escape(archive["file"])}　·　原始 {total} 条　·　接纳 {accepted} 条　·　'
                      f'排除 {total-accepted} 条<br>按首个飞控心跳、同源设备和支持的报文类型筛选。排除数不代表无线丢包。</p>')
    rgb=''
    if events := rec.get('rgb'):
        names={'blue':'蓝','green':'绿','red':'红'}
        pulses_sent=[(t,c) for t,c in events if c in names]
        text='　·　'.join(f'{names[c]} {sum(name==c for _,name in pulses_sent)} 次' for c in names)
        restored='已读回灯控恢复' if events[-1][1]=='release' else '未记录灯控恢复'
        rgb=(f'<h2>CH5 与 RGB 联动</h2><p>亮灯指令　{text}　·　{restored}</p>'
             '<p class="small">计数来自上位机发出的指令，实际灯色需现场观察。回放不操作设备。</p>')
    return f"""<!doctype html><html lang="zh-CN"><meta charset="utf-8">
    <title>FlyScope · 飞控监测报告</title><style>{STYLE}
    h1{{overflow-wrap:anywhere}} @media print{{h2{{margin-top:10px}} td,th{{padding:4px}}}}
    </style><body><section><header><b>FlyScope　/　Pixhawk 飞控监测</b>只读记录</header>
    <h1>{escape(rec['source'])}</h1>
    <p>主机时间 {begin:.3f}～{end:.3f} s　·　游标 {time:.3f} s　·　{status}</p>
    {provenance}<p class="small">接纳帧数　{counts}</p>
    <h2>游标处的输入与姿态</h2>
    <p>CH1～5　{values(snap['rc'], ' μs', 5)}　　横滚 / 俯仰 / 偏航　{values(snap['attitude'], '°')}</p>
    <p>{info}</p>{graph}{rgb}
    <h2>前八路输出　/　单位 μs</h2>{summary}
    <p class="small">零值单列。非零值以 1000～2000 μs 为课堂参考区间。{origin}</p>
    <aside>全段首次提示　{warnings or '所选数据未触发提示，缺测项目未判定。'}</aside>
    <p class="small">心跳超过 3 s 视为过期。静置检查取约 2 s，按每轴均值绝对值 &gt; {threshold:g} °/s 筛查，每约 0.2 s 检查一次。
    结果需结合实际放置状态复核。HIL 下传感器和姿态可能来自仿真。</p>
    </section></body></html>"""
