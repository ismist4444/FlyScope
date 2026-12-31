# <img src="docs/images/flyscope.svg" width="38" height="38" alt=""> FlyScope

**用同一段 Pixhawk 输入比较两组 PID，暂停在任意一帧，看清 P、I、D 各自做了什么。**

[下载 Windows x64 启动包](https://github.com/ismist4444/FlyScope/releases/latest) · [使用手册](docs/UserGuide.md) · [构建说明](docs/Build.md) · [代码结构](docs/Architecture.md) · [English](README_EN.md)

![两组 PID 跟踪同一个 15° 目标，橙色的 A 组超调更小](docs/images/step.png)

## 三分钟看懂 D 项

1. 在 Windows x64 上安装 [Python 3.12 x64](https://www.python.org/downloads/windows/)，保留 pip 和 Python Launcher。下载并解压 `FlyScope-v1.0.0-Windows-x64.zip`，双击 `Start-FlyScope.cmd`。首次运行会联网安装依赖，之后可离线使用。实验无需飞控。
2. 打开 **抗扰 A/B**，选择 **同一阶跃 +15°**，点 **启动阶跃**。两组的 Kp 都是 9，Ki 都是 1.5。只有 Kd 不同，A 为 3，B 为 0。
3. 暂停并拖到 **0.80 秒**。把左下角的 **角度响应** 切换为 **D 微分项**。A 还没到达目标，P 项仍在推它向前，D 项已经在减速。
4. 把 B 的 Kd 也改为 3，点 **同输入重算**。两条曲线应当重合。现在可以只改一个增益，重新检验你的判断。

| 10 秒模型结果 | 超调量 | 稳定时间 | 均方根误差 |
| --- | ---: | ---: | ---: |
| A · Kd = 3 | 1.08° | 5.06 s | 2.52° |
| B · Kd = 0 | 10.21° | 6.37 s | 3.43° |

为什么差了这么多？模型按 [D = −Kd × 角速度](control.py) 计算。0.80 秒时，A 的角度约为 5.94°，P、I、D 分别约为 +81.5、+5.8、−77.8，总输出只剩 +9.6。B 没有这项阻尼。稳定时间从第 0.50 秒的阶跃算起，要求误差进入 ±0.5° 后保持至结束且至少持续 1 秒。这些数值只适用于随附的单轴教学模型。

| 查看同一帧的微分贡献 | 在独立的 10° 俯仰实验里逐步验算 |
| --- | --- |
| ![定位至 0.80 秒的微分项曲线](docs/images/derivative.png) | ![俯仰闭环的逐帧公式和输出](docs/images/pitch.png) |

## 用一段实测记录做两次实验

打开 **实验样本 → 实板 · 倾斜与磁场**，保留默认回放位置。样本保留了台架实测的相对时间和数值，已移除设备身份与现场日志。

| 抬过机头，哪组先回到水平？ | 转动机架，磁场模长有多稳定？ |
| --- | --- |
| 在 **抗扰 A/B → 实物抗扰动** 选择俯仰，点 **采样并注入**。把约 22.5° 的实测倾角交给两个独立模型，观察回正过程。实物只提供起点，后续运动由模型计算。 | 在 **磁场拟合** 点击 **拟合当前记录**。用留出数据检验椭球拟合，示例中磁场模长的变异系数从 8.83% 降至 4.31%。这个指标只评价模长一致性。 |
| ![同一实测倾角初始化两组模型](docs/images/disturbance.png) | ![三轴磁场分布与留出数据检验](docs/images/mag.png) |

## 连接 Pixhawk

启动时加载离线记录，串口保持关闭。连接实板时请使用**已上锁、拆桨、断开电机与动力电源的 USB 台架**，关闭占用同一串口的软件。飞控型号、端口号和固件是三个不同的信息，换板后请重新读取。

| 入口 | 能观察或操作的内容 |
| --- | --- |
| 设备总览、姿态监测 | 看心跳和各类帧数。默认显示相对偏航，原始数据保留。CH 显示遥控输入，OUT 显示飞控上报的输出指令。 |
| 实时 PID 对照 | 并排查看摇杆目标、飞控估计姿态和本地闭环响应。调整模型增益只影响模型。 |
| 飞控 PID 参数 | 读取三轴角度环 P 和角速度环 P/I/D，共 12 项。可以保存草稿，按项确认实写，检查回读，并按本机备份复原。 |
| 历史与报告 | 按设备回顾修改与复原，导出包含曲线和实验结果的 HTML 报告。分享前检查采集内容与设备信息。 |

![回放 Pixhawk 姿态、角速度以及遥控通道](docs/images/attitude.png)

### 已验证的范围

| 开发期台架 | 验证结果与边界 |
| --- | --- |
| PX4 1.7.3 | 读取 12 项，单项 `MC_ROLLRATE_P` 从 0.150 改为 0.149 后恢复到 0.150，12 项回读一致。未验证断电持久化。 |
| ArduCopter 3.6.7 | 台架验证过遥测、姿态、磁场与 RGB 联动。PID 写入仅用模拟报文测试。公开版默认关闭硬件灯控。 |

**实写会改变飞控配置。** 教学模型的增益不可直接用于实机。写入和复原都可能被断电中断，交还设备前请重启并复读。旧版 ArduPilot 临时订阅和 RGB 联动也会改变设置，操作前请阅读[使用手册](docs/UserGuide.md)。本项目未做带动力飞行验证。

## 从源码开始

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r requirements.txt
.\.venv\Scripts\python.exe -X utf8 main.py
```

发布附件包含源码、示例和启动脚本。需要本机 EXE 时使用 `Build-EXE.cmd`。GitHub 自动生成的源码包按上面的命令运行。详见[环境、测试和打包](docs/Build.md)。

想看上面两条曲线如何生成，可以从 [duel.py](duel.py) 的 `simulate_pair` 开始，顺着 [tracking.py](tracking.py) 的 `Axis.step` 读到 [control.py](control.py) 的 `PID.update`。更多入口见[代码结构](docs/Architecture.md)。

## 项目与许可

使用 Python、PySide6、pymavlink 和 NumPy 开发。开发与测试使用了 Codex 辅助，应用图标在 Figma 中设计。独立教学项目，与 Pixhawk、PX4 和 ArduPilot 项目无官方隶属关系。

FlyScope 原创内容采用 [MIT + NO CLAUDE 1.0](LICENSE)，属于包含 Anthropic 排除条款的源码可用许可。第三方组件各自遵循其原许可。详见[第三方声明](THIRD_PARTY_NOTICES.md)和[版本记录](CHANGELOG.md)。
