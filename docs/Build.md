# Windows 运行与构建

推荐使用 Windows 10/11 x64 和 [CPython 3.12 x64](https://www.python.org/downloads/windows/)，安装时启用 pip 和 Python Launcher。用 `py -3.12 --version` 检查版本。若只安装了 `python` 命令，将下文的 `py -3.12` 替换为 `python`。

## 使用发布包

1. 下载 `FlyScope-v1.0.0-Windows-x64.zip` 和配套的 `.sha256`。在 PowerShell 中执行 `Get-FileHash .\FlyScope-v1.0.0-Windows-x64.zip -Algorithm SHA256`，对比两份摘要。
2. 完整解压至可写目录，进入 `FlyScope` 子目录。双击 `Start-FlyScope.cmd`。脚本先找现成的 Python 3.12 x64，再创建项目专用的 `.venv`。首次运行会联网下载并安装 Python 依赖，使用 pip 当前配置的软件源。Python 本体需自行安装。
3. 依赖校验完成后启动桌面程序。再次打开同一目录时，脚本会复用已有环境。可断网运行离线实验。改变 `requirements.txt` 后会再次安装和校验依赖。
4. 如需在本机生成 EXE，双击 `Build-EXE.cmd`，完成后运行 `dist\FlyScope\FlyScope.exe`。保留其旁边的 `_internal` 目录。启动、测试和构建均无需连接飞控。

发布附件是带启动脚本的源码包。GitHub 的自动源码归档可通过下方命令运行。两个批处理文件由打包脚本生成。

在解压目录中运行 `.\Start-FlyScope.cmd --smoke` 可检查安装和启动。检查完成后程序会自动退出。

## 从源码运行

在仓库根目录打开 PowerShell。无需激活虚拟环境或更改执行策略。

```powershell
py -3.12 -m venv .venv
.\.venv\Scripts\python.exe -m pip install --only-binary=:all: -r requirements.txt
.\.venv\Scripts\python.exe -m pip check
.\.venv\Scripts\python.exe -X utf8 main.py
```

## 离线回归

```powershell
.\.venv\Scripts\python.exe -B -X utf8 -m unittest discover
.\.venv\Scripts\python.exe -B -X utf8 rgb_bench/test_rgb.py
.\.venv\Scripts\python.exe -B -X utf8 main.py --smoke
```

最后一条命令会加载随附样本，检查界面和报告，再自动退出。用 `$LASTEXITCODE` 核对返回值，0 表示测试通过。模拟报文测试不能验证具体固件的写入行为。

## 生成附件和本机程序

```powershell
py -3.12 scripts/build_windows.py
.\.venv\Scripts\python.exe scripts/build_windows.py --exe
.\dist\FlyScope\FlyScope.exe --smoke
```

第一条命令只用 Python 标准库，在 `dist` 中生成轻量 ZIP 和 SHA-256 清单。发布前在干净的源码检出目录执行，复查根目录 Python 文件与样本目录。版本号来自 `flyscope_version.py`。脚本只选择列出的样本和文档，不打包本机虚拟环境、原始采集目录或参数备份。

第二条命令使用 PyInstaller 构建本机目录版，输出到 `dist\FlyScope`。第三条命令检查构建产物。该目录包含本机解释器和原生依赖，重新分发前需另行审查许可和对应源码。参见[第三方组件](../THIRD_PARTY_NOTICES.md)。

## 常见问题

| 现象 | 处理 |
| --- | --- |
| 找不到合适的 Python | 确认安装的是 3.12 x64，重新打开终端检查 `py -3.12 --version`。 |
| pip 找不到匹配的安装包 | 核对解释器、网络和软件源。脚本只安装预编译 wheel，镜像需包含对应版本的 Windows x64 文件。 |
| 移动程序目录后无法启动 | Python 虚拟环境依赖创建时的路径。重新解压到新的可写目录，再执行启动脚本。 |
| 已有本机构建目录 | 关闭正在运行的 EXE，保留所需旧版本，再按 PyInstaller 提示处理。 |

## 无网络的实验室

先在有网络的 Windows x64 电脑上用相同版本的 Python 下载依赖。

```powershell
py -3.12 -m pip download --only-binary=:all: -r requirements.txt -d wheels
```

把源码和 `wheels` 一同复制到已安装 Python 3.12 x64 的目标机器。先按上文创建虚拟环境，再运行以下命令。

```powershell
.\.venv\Scripts\python.exe -m pip install --no-index --find-links wheels -r requirements.txt
.\.venv\Scripts\python.exe -X utf8 main.py
```
