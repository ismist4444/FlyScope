"""教学模型，角度单位为度，时间单位为秒。"""
from dataclasses import dataclass

DT = .01


def limit(x, bound):
    return min(bound, max(-bound, x))


@dataclass
class PID:
    kp: float
    ki: float
    kd: float
    integral: float = 0

    def update(self, error, rate):
        self.integral = limit(self.integral + error*DT, 40)
        # 对测量值求导，避免设定值阶跃引发微分冲击
        self.p = self.kp * error
        self.i = self.ki * self.integral
        self.d = -self.kd * rate
        self.raw = self.p + self.i + self.d
        return limit(self.raw, 450)


def simulate(gains, recovery=False, reset=False, *, tilt=-85.74, hold=10):
    pid = PID(*gains)
    if recovery:
        # 保持倾斜时目标为 0°，误差为 -tilt。解除约束时统一回到水平静止。
        for _ in range(round(hold/DT)):
            pid.update(-tilt, 0)
        if reset:
            pid.integral = 0
    angle = rate = 0
    trace = {}
    for i in range(1201):
        target = 0 if recovery or i < 50 else 10
        previous_I = pid.integral
        u = pid.update(target-angle, rate)
        # 等效俯仰力矩与阻尼，惯量已折算进系数
        acceleration = 1.8*u - 1.2*rate
        # 这一帧的输出作用于下一步。I 是累计误差，KiI 才是它对输出的贡献。
        row = dict(t=i*DT, pitch=angle, rate=rate, target=target, error=target-angle,
                   previous_I=previous_I, acceleration=acceleration,
                   I=pid.integral, P=pid.p, KiI=pid.i, D=pid.d, raw=pid.raw, u=u,
                   M1=1500+u, M2=1500-u, M3=1500+u, M4=1500-u)
        for name, value in row.items():
            trace.setdefault(name, []).append(value)
        rate += acceleration*DT
        angle += rate*DT
    return trace


def explain_step(trace, index, gains):
    """逐项读取已绘制的轨迹，包括更新前的积分，避免根据限幅结果倒推。"""
    r = {key: values[index] for key, values in trace.items()}
    kp, ki, kd = gains
    sections = [
        ('01　当前误差与累计误差', [
            f"目标 {r['target']:g}° − 俯仰角 ({r['pitch']:z.4f}°) = {r['error']:z.4f}°。",
            f"I = {r['previous_I']:z.4f} + ({r['error']:z.4f}) × {DT:g}，限在 ±40 后为 {r['I']:z.4f} °·s。"]),
        ('02　比例、积分与微分', [
            f"P = {kp:g} × ({r['error']:z.4f}) = {r['P']:z.4f}　│　Ki·I = {ki:g} × ({r['I']:z.4f}) = {r['KiI']:z.4f}",
            f"D = −{kd:g} × ({r['rate']:z.4f}) = {r['D']:z.4f}，使用测得的角速度。"]),
        ('03　输出与混控', [
            f"三项之和 {r['raw']:z.4f}，限在 ±450 后 u = {r['u']:z.4f}。",
            f"M1、M3 = 1500 + u = {r['M1']:.2f}　│　M2、M4 = 1500 − u = {r['M2']:.2f}"])]
    if index+1 < len(trace['t']):
        following = [f"角加速度 = 1.8 × u − 1.2 × 角速度 = {r['acceleration']:z.4f} °/s²。",
                     f"先更新角速度到 {trace['rate'][index+1]:z.4f} °/s，再更新俯仰角到 {trace['pitch'][index+1]:z.4f}°。"]
    else:
        following = ['这里是记录末帧，没有下一帧可以核对。']
    sections.append(('04　下一帧', following))
    return sections



@dataclass(frozen=True)
class Response:
    peak: float              # 阶跃为超调比例，扶正为最大绝对偏离角
    peak_at: int             # 全部 *_at 及 first_* 都是从 0 开始的采样下标
    settled_at: int | None
    tail_error: float
    first_clipped: int | None
    first_integral_limit: int | None


def response(trace, recovery):
    """只看有效实验段。保留极值及对应下标，让图和结论可以互相查证。"""
    start = 0 if recovery else 50
    angles = trace['pitch'][start:]
    target = trace['target'][-1]
    errors = [abs(target-x) for x in angles]
    if recovery:
        peak = max(errors)
        peak_at = start + errors.index(peak)
    else:
        peak = max(0, max(angles)-target) / target
        peak_at = start + angles.index(max(angles))

    # 进入误差带之后必须一直保持到观察末尾，且覆盖至少 100 个间隔。
    last_out = max((i for i, e in enumerate(errors) if e > .5), default=-1)
    entered = last_out + 1
    settled = len(errors)-1-entered >= round(1/DT)
    mean_error = sum(errors[-100:])/min(100, len(errors))
    clipped = next((j for j, x in enumerate(trace['raw']) if abs(x) > 450), None)
    reached = next((j for j, x in enumerate(trace['I']) if abs(x) >= 40), None)
    return Response(peak, peak_at, start+entered if settled else None,
                    mean_error, clipped, reached)


def metrics(trace, recovery):
    stats = response(trace, recovery)
    start = 0 if recovery else 50
    duration = ('观察期内未稳定' if stats.settled_at is None else
                f'调节时间 {(stats.settled_at-start)*DT:.2f} s')
    peak = (f'最大偏离  {stats.peak:.2f}°' if recovery else f'超调  {stats.peak:.1%}')
    return f'{peak}　·　{duration}　·　末秒平均绝对误差  {stats.tail_error:.3f}°'

def experiment(cfg):
    """界面和报告共用相同的对照条件，返回 (组名，增益，时序) 列表。"""
    gains = cfg['gains']
    if cfg['recovery']:
        history = dict(tilt=cfg.get('tilt', -85.74), hold=cfg.get('hold', 10))
        return [('保留积分', gains, simulate(gains, True, **history)),
                ('清除积分', gains, simulate(gains, True, True, **history))]
    cases = [('当前', gains, simulate(gains))]
    reference = cfg.get('reference')
    if reference:
        cases.append(('对照', reference, simulate(reference)))
    return cases


def interpret(a, b, recovery):
    """只比较模型中可复核的量。电机指令均为教学模型输出。"""
    stats = response(a, recovery)
    if recovery:
        difference = a['M1'][0] - a['M2'][0]
        result = f'保留组首帧 M1−M2 = {difference:+.2f}，清零后为 0'
    elif b:
        change = 100 * (stats.peak - response(b, False).peak)
        sign = '增加' if change > 0 else '减少'
        result = ('超调差小于 0.05 个百分点' if abs(change) < .05 else
                  f'相对对照组，超调{sign} {abs(change):.1f} 个百分点')
    else:
        result = '调节时间从 0.50 s 的阶跃时刻算起，游标显示绝对时间'
    if stats.first_integral_limit is not None:
        result += '    ·    积分状态触及 ±40 °·s'
    if stats.first_clipped is not None:
        result += f'    ·    首次输出限幅 {a["t"][stats.first_clipped]:.2f} s'
    return result
