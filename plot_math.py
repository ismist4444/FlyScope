from bisect import bisect_left
from timing import gap_indices


def display_indices(axis, values, width):
    """每列保留首、末、最低和最高点。只影响画图，计算和导出仍取完整记录。"""
    size = len(axis)
    if size <= width * 4 or None in values or axis[0] == axis[-1]:
        return range(size)
    indices = []
    start = 0
    for pixel in range(1, width+1):
        edge = axis[0] + (axis[-1]-axis[0])*pixel/width
        end = size if pixel == width else bisect_left(axis, edge, start)
        if start == end:
            continue
        group = values[start:end]
        bottom = start + group.index(min(group))
        top = start + group.index(max(group))
        indices.extend(sorted({start, bottom, top, end-1}))
        start = end
    return indices


def vertices(axis, values, width, wrap_angles=False):
    """共用画法。先在原始时间轴上找断点，避免把抽稀后的跨度误判为断流。"""
    gaps = gap_indices(axis)
    if wrap_angles:
        # 跨越 ±180° 时两端都保留，但不画穿越整个纵轴的伪跳变。
        gaps.update(i for i in range(1,len(values))
                    if values[i] is not None and values[i-1] is not None
                    and abs(values[i]-values[i-1])>180)
    selected = display_indices(axis, values, width)
    if gaps and len(selected) < len(axis):
        selected = sorted(set(selected) | gaps | {j-1 for j in gaps})
    for i in selected:
        if values[i] is None:
            continue
        start = i == 0 or i in gaps or values[i-1] is None
        end = i+1 == len(values) or i+1 in gaps or values[i+1] is None
        if start and end:
            yield i, 'dot'
        else:
            yield i, 'move' if start else 'line'


def axis_ticks(low, high, frames=False):
    if low == high:
        return [(low, f'{low:g}')]
    if frames:
        points = sorted({round(low+(high-low)*i/4) for i in range(5)})
        return [(x, str(x)) for x in points]
    span = high-low
    precision = 1 if span >= 4 else 2 if span >= .4 else 3
    values = [low+span*i/4 for i in range(5)]
    return [(x, f'{x:z.{precision}f}') for x in values]
