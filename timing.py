"""时间都是电脑接收时间。实时提示、离线判断和折线断开使用同一阈值。"""
from itertools import pairwise

RC_TIMEOUT = 2


def gap_indices(times):
    """返回每个长间隔之后的第一条记录的下标。无时间戳就不作推断。"""
    if times is None or isinstance(times, range):
        return set()
    return {i for i, (a, b) in enumerate(pairwise(times), 1) if b-a > RC_TIMEOUT}


def reception_summary(times):
    if times is None:
        return '无时间戳，按样本序号显示。演示速度不能用来推算接收频率。'
    if len(times) < 2:
        return '不足两帧，无法统计接收间隔。'
    duration = times[-1]-times[0]
    speed = f'{(len(times)-1)/duration:.2f} 帧/s' if duration else '速率无法计算'
    longest = max(b-a for a, b in pairwise(times))
    equal = sum(a == b for a, b in pairwise(times))
    return (f'主机平均接收 {speed}　·　同时间戳 {equal} 对　·　最长间隔 {longest:.3f} s'
            f'　·　超过 {RC_TIMEOUT} s 的间隔 {len(gap_indices(times))} 处')
