# 从一张曲线读到源码

FlyScope 把一段输入交给本地模型，也可以把实测数据放在曲线旁边对比。模型、监测和实板参数各有自己的状态。先从可复算的数值入手，再看界面和串口。

## 为什么两条曲线会分开

1. [duel_page.py](../duel_page.py) 的 `DuelPage.capture` 生成目标序列，或者从回放位置取倾角和遥控片段。阶跃的前 50 帧为 0°，接下来 951 帧为 15°。点“同输入重算”会复用锁存的输入。
2. [duel.py](../duel.py) 的 `simulate_pair` 为两组各建一个 `Axis`。两组共享初始角度和目标序列，角速度、积分和闭环反馈分别更新。
3. [tracking.py](../tracking.py) 的 `Axis.step` 保存本帧角度，调用 [control.py](../control.py) 的 `PID.update`，再推进到下一个时刻。因此曲线的第 k 帧展示的是更新前的角度与本帧产生的控制量。
4. `simulate_pair` 从相同的时刻计算超调量、稳定时间和均方根误差。[test_duel.py](../test_duel.py) 提供回归用例。

### 每 10 ms 的更新

角度单位为度，角速度单位为度每秒。下面的 I 表示累计误差，Ki × I 才是积分项对本帧的贡献。

```text
error = target - angle
I     = clamp(I + error × 0.01, -40, 40)
u     = clamp(Kp × error + Ki × I - Kd × rate, -450, 450)
rate  = rate + (1.8 × u - 1.2 × rate) × 0.01
angle = angle + rate × 0.01
```

最后一行使用刚更新的角速度。阻尼和增益系数定义了一个简化的单轴模型。D 作用在测量值上，目标阶跃本身不会产生微分冲击。[lab.py](../lab.py) 的俯仰实验另有 10° 阶跃和积分保留实验，逐帧解说由 `control.explain_step` 读取实际轨迹生成。

在已安装依赖的项目环境里可以直接复算首页的实验。

```python
from duel import simulate_pair

targets = [0.0] * 50 + [15.0] * 951
for run in simulate_pair(targets, 0.0, [(9, 1.5, 3), (9, 1.5, 0)], change=50):
    print(run.peak, run.settled, run.rms)
    print(run.terms[80])  # angle, P, Ki*I, D, u
```

## 从串口到回放

| 责任 | 阅读入口 |
| --- | --- |
| 页面切换、实验加载和设备操作 | [main.py](../main.py) 组织多个页面，[widgets.py](../widgets.py) 负责公用绘图控件。 |
| 解析与记录 | [link.py](../link.py) 解码 MAVLink，[records.py](../records.py) 和 [telemetry.py](../telemetry.py) 处理记录与按时刻查询。可用 [check_capture.py](../check_capture.py) 比较三种分块下的解析结果。 |
| 观测与目标 | [monitor_page.py](../monitor_page.py) 展示姿态与通道，[rotation.py](../rotation.py) 处理旋转，[analysis_rc.py](../analysis_rc.py) 处理遥控归一化。模型取目标时会检查样本是否过期。 |
| 磁场 | [ellipsoid.py](../ellipsoid.py) 每五帧留出一帧，用其余样本估计中心和变换矩阵。留出集用于检查模长离散程度，未做绝对航向标定。 |
| 报告 | [pid_summary.py](../pid_summary.py) 汇总实验与本地参数记录。设备别名只在本次报告内有效，原始本地备份仍含设备信息。 |

## 实板写入的边界

[board_pid_page.py](../board_pid_page.py) 负责编辑、差异和确认。[board_pid.py](../board_pid.py) 的 `Session` 使用独立串口会话，按固件映射三轴的角度 P 与角速度 P/I/D。仿真页没有把模型增益发送给飞控的入口。

- `apply` 检查设备身份、固件、机型、上锁状态和 12 项原值。核验本地备份、更新恢复记录，复查心跳与原值，写入历史后才发送单项参数。
- 收到相符的参数回执后，再读该项并复查整组。历史中的 `verified` 只在验证成功后置为真。回执超时不能断言设备没有收到写入。
- `restore` 重新比较已确认的差异，逐项走同一条写入流程。它可能中断，恢复前后均需核对真实读数。测试见 [test_board_pid.py](../test_board_pid.py)。
- [apm_streams.py](../apm_streams.py) 和 [rgb_bridge.py](../rgb_bridge.py) 独立处理旧版订阅与灯控。临时改动也需恢复，详见[使用手册](UserGuide.md)。

## 数据与构建

[公开样本](../data) 与用户本地录制分开。通信断流样本以相对时刻和数值存储，[replay.py](../replay.py) 在内存重建教学帧。[发行脚本](../scripts/build_windows.py) 只复制列出的样本。运行与回归命令见[构建说明](Build.md)。
