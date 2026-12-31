# Third-party components

FlyScope's Windows release kit contains project source, documentation, public examples, launcher scripts and license notices. It obtains third-party packages at installation time. Neither CPython nor vendor wheels, Qt libraries, aircraft firmware or ground station binaries are bundled in this kit. The project's [LICENSE](LICENSE) covers FlyScope code. Third-party components retain their respective terms.

## Python environment

[requirements.txt](requirements.txt) pins the direct dependencies. The package manager resolves transitive dependencies for the platform. Run `python -m pip list` inside the environment to check the installed versions.

| Component | Project and terms |
| --- | --- |
| CPython 3.12 | [Python license and bundled software notices](https://docs.python.org/3.12/license.html) |
| PySide6 Essentials and Shiboken6 | [Qt for Python licenses](https://doc.qt.io/qtforpython-6/licenses.html) · [Source](https://code.qt.io/cgit/pyside/pyside-setup.git/) · The open-source bindings offer LGPLv3, GPLv2 or GPLv3 alternatives. Qt modules, plugins and bundled third-party code carry their own notices. |
| Qt 6 | [Qt licensing](https://doc.qt.io/qt-6/licensing.html) · [Qt sources](https://download.qt.io/archive/qt/) |
| pymavlink | [Source](https://github.com/ArduPilot/pymavlink) · [LGPLv3 and generated-code exception](licenses/pymavlink-COPYING.txt). The exception for generated code does not cover the entire library. |
| pySerial | [BSD license](https://github.com/pyserial/pyserial/blob/v3.5/LICENSE.txt) · Copyright Chris Liechti and contributors |
| NumPy | [Source](https://github.com/numpy/numpy) · [BSD license and notices for the Windows wheel](licenses/numpy.txt) |
| fastcrc | [Source](https://github.com/overcat/fastcrc) · [MIT](licenses/fastcrc.txt) |
| lxml | [Source](https://github.com/lxml/lxml) · [BSD license](licenses/lxml.txt) · Native dependencies have separate terms. |
| PyInstaller | [Licensing](https://pyinstaller.org/en/stable/license.html) · [License text and bootloader exception](licenses/PyInstaller.txt). Used for optional local builds. |

The license texts in this repository are reference copies from the tested Python packages. For a local installation, consult the notices in the installed packages as well. Qt's LGPLv3 terms are available from the [Free Software Foundation](https://www.gnu.org/licenses/lgpl-3.0.html).

## Local builds

The optional `--exe` command assembles a new distribution on your machine. Its dependency set depends on your Python installation and platform. Before redistributing that build, review the actual files, including the interpreter, Qt plugins, compiler runtimes and native libraries. Supply the applicable license texts and corresponding sources or other required materials for the exact versions distributed. The notices for the source kit alone do not document a custom binary distribution.

See [Build.md](docs/Build.md) for commands to install or replace dependencies and rebuild the local application.
