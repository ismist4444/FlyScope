"""用当前记录重算并生成可离线打印的报告。模块不依赖 Qt 或串口。"""
from html import escape
from analysis_rc import NAMES, calibration, normalized, trial_calibration, review, exp4_enabled
from control import experiment, response, interpret, metrics
from plot_math import vertices, axis_ticks
from timing import reception_summary

STYLE = """
* { box-sizing:border-box }
body { background:#e8eff2; font:14px/1.6 "Microsoft YaHei UI",sans-serif; color:#183449; margin:0 }
section { background:white; max-width:920px; margin:30px auto; padding:40px; border-top:5px solid #10857e }
header { display:flex; justify-content:space-between; border-bottom:1px solid #d6e1e5; padding-bottom:10px }
b, strong { color:#00756c }
h1 { margin:22px 0 8px; font-size:25px }
h2 { margin:18px 0 8px; font-size:17px }
p { margin:6px 0; overflow-wrap:anywhere }
.small { color:#516b77; font-size:13px }
aside { margin:12px 0; background:#edf8f6; padding:8px 14px; border-left:3px solid #00756c }
table { width:100%; border-collapse:collapse; font-size:13px; text-align:left; margin:8px 0 }
td, th { padding:6px; border-bottom:1px solid #d6e1e5 }
th { background:#f2f5f8 }
.warn { color:#aa4616; font-weight:bold }
svg { width:100%; height:auto; display:block; font-size:13px }
@page { size:A4; margin:15mm }
@media print { body { background:white; font-size:14px } section { margin:0; padding:0 }
section+section { break-before:page } h1 { margin-top:12px } table,.small { font-size:12.5px }
td,th {padding:5px} svg, tr, aside {break-inside:avoid} }
"""


def chart(axis, curves, unit, *, whole_us=False):
    """用静态折线展示数据，曲线在缺测处断开，颜色与软件一致。"""
    values = [y for _, ys in curves for y in ys if y is not None]
    if not values:
        return '<p>没有有效样本可绘制。</p>'
    low, high = min(values), max(values)
    if whole_us:
        pad = max(2, round((high-low)*.09))
        low, high = max(0, low-pad), high+pad
    elif low == high:
        low -= 1
        high += 1
    x0, x1 = axis[0], axis[-1]

    def px(x):
        return 68 + 680*(x-x0)/(x1-x0 or 1)

    def py(y):
        return 184 - 137*(y-low)/(high-low)

    elements = ['<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 800 214" fill="#526c80">',
                f'<text x="8" y="18">{escape(unit)}</text>']
    for y, label in axis_ticks(low, high, frames=whole_us):
        elements.append(f'<path d="M68 {py(y)} h680" stroke="#dce5ea"/>')
        elements.append(f'<text x="60" y="{py(y)+4}" text-anchor="end">{label}</text>')
    for x, label in axis_ticks(x0, x1, isinstance(axis, range)):
        elements.append(f'<text x="{px(x)}" y="206" text-anchor="middle">{label}</text>')
    for k, (name, ys) in enumerate(curves):
        color = ('#007c75', '#bf5c1c', '#526bc5')[k]
        elements.append(f'<text x="{270+k*165}" y="18" fill="{color}">━ {escape(name)}</text>')
        path = []
        for j, action in vertices(axis, ys, 680):
            if action == 'dot':
                elements.append(f'<circle cx="{px(axis[j])}" cy="{py(ys[j])}" r="3" fill="{color}"/>')
            else:
                command = 'M' if action == 'move' else 'L'
                path.append(f'{command}{px(axis[j]):.2f},{py(ys[j]):.2f}')
        elements.append(f'<path d="{" ".join(path)}" fill="none" stroke="{color}" stroke-width="1.8"/>')
    return ''.join(elements)+'</svg>'


def table(headers, rows):
    head = ''.join(f'<th>{escape(s)}</th>' for s in headers)
    body = []
    for row in rows:
        cells = ''.join(f'<td>{escape(str(s))}</td>' for s in row)
        highlight = 'warn' if '需复核' in row else ''
        body.append(f'<tr class="{highlight}">{cells}</tr>')
    return f'<table><thead><tr>{head}</tr></thead><tbody>{"".join(body)}</tbody></table>'


def input_page(rec):
    c = rec['config']
    rows, ts = rec['rows'], rec['times']
    start = c.get('rest_start', 0)
    end = start + c['rest']
    span = f'第 {start+1}～{end} 帧' if c['rest'] else '未指定'
    ch = c['channel']
    i = rec.get('cursor', 0)
    cal, quality = calibration(rec['params'], ch)
    trial = trial_calibration(ch, cal, c['trim'], c['dz'])
    x = rows[i][ch-1]
    label = '无时间戳，按样本序号显示' if ts is None else f'主机接收时间 {ts[0]:.3f}～{ts[-1]:.3f} s'
    results = review(rec)
    items = []
    for item in results:
        limits = f'{item.minimum}～{item.maximum}' if item.minimum is not None else '—'
        gears = ' / '.join(f'{s:g}' for s in item.gears)
        items.append([f'CH{item.ch} {NAMES[item.ch-1]}', limits,
                      '—' if item.center is None else f'{item.center:g}',
                      '—' if item.delta is None else f'{item.delta:+g}',
                      '—' if item.sigma is None else f'{item.sigma:.2f}',
                      f'{item.coverage:.1%}' if item.coverage is not None else gears or '—',
                      item.status])
    summary = table(['通道','全程范围','静置中值','偏差','标准差','行程 / 档位','检查范围'], items)
    axis = range(1, len(rows)+1) if ts is None else ts
    signal = chart(axis, [('原始 PWM', [row[ch-1] for row in rows])],
                   'μs  /  样本序号' if ts is None else 'μs  /  接收时间 s')
    test = '本帧无有效数据'
    if x is not None:
        original = normalized(x, ch, cal)
        new = f'{normalized(x, ch, trial):+.4f}' if trial else '试算参数越界'
        test = f'{x} μs　原指令 {original:+.4f}　试算 {new}'
        if ch == 5:
            test += '　Exp4 '+('启用' if exp4_enabled(x) else '未启用')
    notes = '。'.join(results[ch-1].notes)
    picked = results[ch-1]
    if picked.delta is not None:
        explanation = (f'静置中值 {picked.center:g} 减校准中位 {cal[1]:g}，差值 {picked.delta:+g} μs。'
                       f'偏差绝对值与死区 {cal[3]:g} μs 比较，等于边界时指令仍为零。')
    elif ch == 5:
        explanation = '逻辑档位按相邻档位的中点划分。Exp4 使能条件单独比较原始脉宽是否达到 1500 μs。'
    elif ch == 3:
        explanation = '油门从下限开始扣除死区，按剩余行程映射到 0～1，反向通道再镜像。'
    else:
        explanation = '请核对通道映射和静置条件。存在缺测或未指定操作时，仅报告可以验证的部分。'
    return f"""
    <section><header><b>FlyScope　/　输入分析</b>01　·　遥控器</header>
    <h1>{escape(rec['source'])}</h1>
    <p>{len(rows)} 帧　·　{label}　·　记录建立 {escape(rec['created'][:19].replace('T',' '))}</p>
    {f'<p class="small">{reception_summary(ts)}</p>' if ts is not None else ''}
    <p class="small">静置窗口 {span}　·　抖动阈值 {c['noise']} μs　·　表中脉宽单位为 μs</p>
    {summary}
    <p class="small">行程仅统计已确认扫杆的通道。表中“—”表示该项不适用或数据不足。参考值不能代替实板校准。</p>
    <h2>CH{ch}　{NAMES[ch-1]}　/　全程波形</h2>{signal}
    <aside>第 {i+1} 帧　{test}</aside>
    <p>{escape(notes)}</p>
    <h2>判断依据</h2><p>{explanation}</p>
    <p class="small">{quality}　·　原参数 MIN / TRIM / MAX / DZ / REV　{' / '.join(f'{v:g}' for v in cal)}<br>
    试算中位 {c['trim']}，死区 {c['dz']}。油门不使用中位，三档开关不使用死区。本地试算未修改记录的原始读数。</p></section>"""


def model_page(cfg):
    recovery = cfg['recovery']
    cases = experiment(cfg)
    a = cases[0][2]
    b = cases[1][2] if len(cases) > 1 else None
    description = (f"保持 {cfg.get('tilt', -85.74):g}° 共 {cfg.get('hold', 10):g} s 后扶正，初始角度和角速度均为零。"
                   if recovery else '0.50 s 时目标从 0° 变为 10°，调节时间从目标变化起算。')
    axis = cases[0][2]['t']
    curves = [(name, trace['pitch']) for name, _, trace in cases]
    curves.append(('目标', cases[0][2]['target']))
    graph = chart(axis, curves, '俯仰角 °  /  时间 s')
    responses = []
    commands = []
    i = cfg.get('lab_cursor', 0 if recovery else 50)
    for name, params, trace in cases:
        responses.append([name, ' / '.join(f'{v:g}' for v in params), metrics(trace, recovery)])
        for index in sorted({0 if recovery else 50, i}):
            commands.append([name, f'{axis[index]:.2f}']+
                            [f'{trace[k][index]:z.2f}' for k in ('P','KiI','D','u','M1','M2','M3','M4')])
    summary = table(['组别', 'Kp / Ki / Kd', '响应指标'], responses)
    motor_table = table(['组别','时间 s','P','Ki·I','D','输出','M1','M2','M3','M4'], commands)
    return f"""
    <section><header><b>FlyScope　/　控制实验</b>02　·　独立仿真</header>
    <h1>单轴教学模型　/　{'重新启用' if recovery else '目标阶跃'}</h1>
    <p>{description}</p>{graph}{summary}
    <p>{interpret(a,b,recovery)}。{cases[0][0]}组的{'最大绝对偏离' if recovery else '最高角度'}出现在 {axis[response(a,recovery).peak_at]:.2f} s。</p>
    <p class="small">误差进入 ±0.5° 后须保持至最后且至少持续 1 秒。末秒误差取最后 100 个采样值的绝对误差均值。</p>
    <h2>起点与游标处的控制分量</h2>{motor_table}
    <p class="small">每 0.01 s 更新一次。P、Ki·I、D 相加后限幅至 ±450。第一、三路为 1500 加输出，第二、四路为 1500 减输出。</p>
    <aside>模型独立生成曲线，没有读取上一页的摇杆作为输入。未取得同步姿态与目标角时，不能据此判定实际翻滚的原因。</aside>
    <h2>复查路径</h2>
    <p>在 FlyScope 打开配套 JSON 可重算。输入判断见 analysis_rc.inspect_channel，积分与四路输出见 control.PID.update 和 simulate，稳定时间见 control.response。</p></section>"""


def render(rec):
    head = '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>FlyScope 实验复查</title>'
    return head+'<style>'+STYLE+'</style><body>'+input_page(rec)+model_page(rec['config'])+'</body></html>'
