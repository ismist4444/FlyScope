# <img src="docs/images/flyscope.svg" width="38" height="38" alt=""> FlyScope

**An interactive PID control lab for Pixhawk. Replay one input through two controllers, pause the response and inspect the terms that shaped it.**

[Windows x64 kit](https://github.com/ismist4444/FlyScope/releases/latest) · [中文](README.md) · [Build guide (Chinese)](docs/Build.md) · [Source map (Chinese)](docs/Architecture.md)

![Two simulated responses to a 15° step in FlyScope](docs/images/step.png)

## Try a controlled experiment

The interface is in Chinese. The labels below match the controls in the app. No flight controller is required.

1. Install [CPython 3.12 x64](https://www.python.org/downloads/windows/) on Windows with pip and the Python launcher. Extract `FlyScope-v1.0.0-Windows-x64.zip` and open `Start-FlyScope.cmd`. The first run downloads dependencies into a local virtual environment. Subsequent runs can work offline.
2. Open **抗扰 A/B**, choose **同一阶跃 +15°** and click **启动阶跃**. Both models use Kp = 9 and Ki = 1.5. A uses Kd = 3 and B uses Kd = 0.
3. Pause at **0.80 s** and switch **角度响应** to **D 微分项**. A has only reached 5.94°, yet its derivative term is already slowing the rotation. The model uses **D = −Kd × angular rate**. The three contributions are approximately +81.5, +5.8 and −77.8, giving a net command of +9.6.
4. Set Kd to 3 for B, then click **同输入重算**. The two traces should coincide.

| Model | Overshoot | Settling time | RMS error |
| --- | ---: | ---: | ---: |
| A · Kd = 3 | 1.08° | 5.06 s | 2.52° |
| B · Kd = 0 | 10.21° | 6.37 s | 3.43° |

Settling time starts at the step at 0.50 s. The error must stay within ±0.5° until the end of the run for at least one second. All results describe the bundled single-axis model.

| Inspect the derivative at 0.80 s | Explore a separate 10° pitch step |
| --- | --- |
| ![Derivative contribution](docs/images/derivative.png) | ![Frame-by-frame pitch experiment](docs/images/pitch.png) |

## Use a recorded bench input

Open **实验样本 → 实板 · 倾斜与磁场** and keep the initial playback position. Public samples retain relative time and measured values, with device identifiers and local logs removed.

- **抗扰 A/B → 实物抗扰动 → 采样并注入** initializes both pitch models with the same measured tilt of about 22.5°. Both recoveries are simulated.
- **磁场拟合 → 拟合当前记录** fits an ellipsoid to three-axis magnetometer readings. On this sample, held-out field magnitude variation falls from 8.83% to 4.31%. This measures consistency of field strength. Heading accuracy requires a separate reference.

| Disturbance recovery | Magnetometer fit |
| --- | --- |
| ![Response to a captured tilt](docs/images/disturbance.png) | ![Magnetic field samples and validation](docs/images/mag.png) |

## Hardware scope

FlyScope starts with an offline recording and leaves the serial port closed. **Use a disarmed, USB-only bench with propellers removed, motors disconnected and no propulsion battery.** Re-read the board after changing devices. Model gains belong to a teaching model and must never be copied to an aircraft.

- **姿态监测** displays attitude, input channels (CH) and reported actuator commands (OUT). **实时 PID 对照** separates the commanded angle, the board's estimate and a local model response.
- **飞控 PID 参数** handles the outer-loop P and inner-loop P/I/D on three axes. A confirmed write changes real hardware. Backups and operation history are kept locally. An interrupted restore may be incomplete. Reboot and re-read before returning a shared board.
- On a **PX4 1.7.3** bench, the development build read 12 gains, changed `MC_ROLLRATE_P` from 0.150 to 0.149, restored 0.150 and verified all 12 by readback. Persistence across power cycles was not tested.
- On **ArduCopter 3.6.7**, bench checks covered telemetry, attitude, magnetometer and RGB. PID writes were tested with simulated messages only. Optional legacy stream subscriptions and RGB control temporarily change parameters. Hardware RGB is disabled by default.

No powered flight testing has been performed. Review the [user guide](docs/UserGuide.md) before hardware use. Check recordings and reports for sensitive information before sharing.

## Run from a checkout

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r requirements.txt
.\.venv\Scripts\python.exe -X utf8 main.py
```

The Windows kit includes source, examples and launch scripts. Run `Build-EXE.cmd` for a local executable. From a source checkout, use `.\.venv\Scripts\python.exe scripts/build_windows.py --exe`.

Follow [simulate_pair](duel.py) → [Axis.step](tracking.py) → [PID.update](control.py) to reproduce the first experiment. See [the changelog](CHANGELOG.md) and [third-party notices](THIRD_PARTY_NOTICES.md).

FlyScope is an independent educational project, unaffiliated with Pixhawk, PX4 or ArduPilot. Development and testing were assisted by Codex. The icon was designed in Figma. Original work is available under [MIT + NO CLAUDE 1.0](LICENSE), a source-available license with an Anthropic exclusion. Third-party components keep their own licenses.
