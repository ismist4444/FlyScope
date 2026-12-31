# 版本记录

## [1.0.0](https://github.com/ismist4444/FlyScope/releases/tag/v1.0.0)

首个公开版本，面向 Pixhawk 台架与自动控制教学。

- 提供 15° 阶跃、实测倾角和遥控片段三种 A/B 输入，在同一时刻比较两组 PID 分量与响应。
- 支持姿态回放、相对偏航、遥控输入与飞控上报输出切换，附带脱敏记录和离线断流实验。
- 支持 Pixhawk 三轴 PID 读取、草稿、单项确认写入、备份复原、历史与 HTML 报告。硬件验证范围见 [README](README.md)。
- 加入磁场椭球拟合与留出集检查。旧版 ArduCopter RGB 台架需单独配置。
- 随附本地中文手册、新应用图标、Windows 环境启动与本机构建脚本。

原创内容采用 [MITNC-1.0](LICENSE)。依赖及第三方材料见[第三方声明](THIRD_PARTY_NOTICES.md)。
