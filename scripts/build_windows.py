"""Build the public, source-based Windows kit or a local onedir application."""
from __future__ import annotations

import argparse
import hashlib
from pathlib import Path
import sysconfig
import runpy
import struct
import subprocess
import sys
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parents[1]
DIST = ROOT / "dist"
VERSION = runpy.run_path(str(ROOT / "flyscope_version.py"))["VERSION"]
SCRIPT = "scripts/build_windows.py"


def supported():
    return (sys.platform == "win32" and sys.implementation.name == "cpython"
            and sys.version_info[:2] == (3, 12) and struct.calcsize("P") == 8
            and sysconfig.get_platform() == "win-amd64")


def launcher(action):
    # Keep the launcher ASCII and use relative paths under the unpacked directory.
    lines = r"""@echo off
setlocal
cd /d "%~dp0" || exit /b 1
set "PYTHONHOME="
set "PYTHONPATH="
set "PYTHONUTF8=1"
if exist ".venv\Scripts\python.exe" (
    ".venv\Scripts\python.exe" -I scripts\build_windows.py --check >nul 2>&1
    if not errorlevel 1 goto ready
    echo The existing .venv is not usable. Extract a fresh copy to a writable folder.
    goto failed
)
py -3.12 -I scripts\build_windows.py --check >nul 2>&1
if not errorlevel 1 (
    py -3.12 -I -m venv .venv
    if errorlevel 1 goto failed
    goto ready
)
python -I scripts\build_windows.py --check >nul 2>&1
if not errorlevel 1 (
    python -I -m venv .venv
    if errorlevel 1 goto failed
    goto ready
)
echo Install CPython 3.12 x64 for Windows with pip and py, then run this file again.
echo https://www.python.org/downloads/windows/
goto failed
:ready
set "FLYSCOPE_ACTION=ACTION_NAME"
if /i "%~1"=="--smoke" set "FLYSCOPE_ACTION=--test-launch"
".venv\Scripts\python.exe" -I -X utf8 scripts\build_windows.py %FLYSCOPE_ACTION%
if not errorlevel 1 exit /b 0
:failed
echo FlyScope could not start or build. See docs\Build.md for troubleshooting.
pause
exit /b 1
"""
    return lines.replace("ACTION_NAME", action).replace("\n", "\r\n").encode("ascii")


def bootstrap(build, smoke=False):
    """Invoked only by the two Windows launchers in the source ZIP."""
    if not supported() or Path(sys.prefix).resolve() != ROOT / ".venv":
        raise RuntimeError("Use the included .cmd launcher with CPython 3.12 x64.")
    requirements = ROOT / "requirements.txt"
    token = hashlib.sha256(requirements.read_bytes()).hexdigest()
    marker = ROOT / ".venv" / "flyscope-ready.txt"
    py = [sys.executable, "-X", "utf8"]
    if not marker.exists() or marker.read_text(encoding="ascii") != token:
        print("Installing the required Python wheels into .venv. Internet required.", flush=True)
        subprocess.run([*py, "-I", "-m", "pip", "--disable-pip-version-check", "install",
                        "--only-binary=:all:", "-r", str(requirements)], cwd=ROOT, check=True)
        subprocess.run([*py, "-I", "-m", "pip", "check"], cwd=ROOT, check=True)
        marker.write_text(token, encoding="ascii")
    command = [SCRIPT, "--exe"] if build else ["main.py"]
    if smoke:
        command.append("--smoke")
    subprocess.run([*py, *command], cwd=ROOT, check=True)


def public_data():
    return [ROOT / "data" / name for name in (
        "after.json", "ArduCopter-tilt.json", "attitude-jump.json", "before.json",
        "FlyScope.ico", "hil-demo.jsonl", "mag-turn.json", "rc_capture.csv",
        "rc-left.json", "rc-right.json", "RGB-demo.json",
    )]


def kit():
    """No interpreter, vendor wheels, private sessions, IDE settings or build outputs."""
    name = f"FlyScope-v{VERSION}-Windows-x64"
    target = DIST / f"{name}.zip"
    paths = [ROOT / p for p in ("LICENSE", "THIRD_PARTY_NOTICES.md", "requirements.txt",
                                "README.md", "README_EN.md", "CHANGELOG.md",
                                "docs/UserGuide.md", "docs/Build.md", "docs/Architecture.md", SCRIPT)]
    paths.extend(ROOT / "docs/images" / name for name in (
        "flyscope.svg", "flyscope-small.svg", "attitude.png", "derivative.png",
        "disturbance.png", "mag.png", "pitch.png", "step.png"))
    paths.extend(sorted((ROOT / "licenses").glob("*.txt")))
    paths.extend(p for p in sorted(ROOT.glob("*.py")) if p.name != "bench_apm.py")
    paths.extend(sorted((ROOT / "rgb_bench").glob("*.py")))
    paths.extend(public_data())
    for p in paths:
        if not p.is_file() or p.resolve() != p or p.is_symlink():
            raise ValueError(f"Missing or linked input: {p}")
    with tempfile.TemporaryDirectory(dir=DIST) as tmp:
        staging = Path(tmp) / target.name
        with zipfile.ZipFile(staging, "w", zipfile.ZIP_DEFLATED, compresslevel=7) as z:
            for p in paths:
                z.write(p, "FlyScope/" + p.relative_to(ROOT).as_posix())
            z.writestr("FlyScope/Start-FlyScope.cmd", launcher("--launch"))
            z.writestr("FlyScope/Build-EXE.cmd", launcher("--local-build"))
        with zipfile.ZipFile(staging) as z:
            if z.testzip() is not None:
                raise ValueError("ZIP integrity check failed")
        staging.replace(target)
    digest = hashlib.sha256(target.read_bytes()).hexdigest()
    target.with_suffix(".sha256").write_text(f"{digest}  {target.name}\n", encoding="ascii")
    print(target, digest)


def local_exe():
    """Create an onedir build for the current user. Never add this build to the kit."""
    if not supported():
        raise RuntimeError("Local EXE builds require 64-bit CPython 3.12 on Windows x64.")
    work = ROOT / "build"
    work.mkdir(exist_ok=True)
    v = tuple(map(int, VERSION.split("."))) + (0,)
    meta = work / "version.txt"
    meta.write_text(f"""VSVersionInfo(
        ffi=FixedFileInfo(filevers={v},prodvers={v},mask=63,flags=0,OS=0x40004,fileType=1,subtype=0,date=(0,0)),
        kids=[StringFileInfo([StringTable('040904B0',[
            StringStruct('FileDescription','FlyScope - Pixhawk PID Lab'),
            StringStruct('FileVersion','{VERSION}'),StringStruct('ProductName','FlyScope'),
            StringStruct('ProductVersion','{VERSION}'),StringStruct('OriginalFilename','FlyScope.exe')
        ])]),VarFileInfo([VarStruct('Translation',[1033,1200])])])""", encoding="utf-8")
    inputs = [*public_data(), ROOT / "docs/UserGuide.md", ROOT / "LICENSE",
              ROOT / "THIRD_PARTY_NOTICES.md", *sorted((ROOT / "licenses").glob("*.txt"))]
    flags = []
    for item in inputs:
        flags.extend(["--add-data", f"{item};{item.parent.relative_to(ROOT)}"])
    subprocess.run([sys.executable, "-m", "PyInstaller", "--windowed", "--onedir",
                    "--name", "FlyScope", "--distpath", str(DIST), "--workpath", str(work),
                    "--version-file", str(meta), "--specpath", str(work / "spec"),
                    "--icon", str(ROOT / "data/FlyScope.ico"), "--noupx",
                    "--log-level", "WARN", *flags, str(ROOT / "main.py")], cwd=ROOT, check=True)
    print(DIST / "FlyScope/FlyScope.exe")


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    group = parser.add_mutually_exclusive_group()
    group.add_argument("--exe", action="store_true", help="make a local Windows EXE")
    for option in ("--check", "--launch", "--local-build", "--test-launch"):
        group.add_argument(option, action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args()
    if args.check:
        sys.exit(0 if supported() else 1)
    if args.launch or args.local_build or args.test_launch:
        bootstrap(args.local_build, args.test_launch)
    else:
        DIST.mkdir(exist_ok=True)
        local_exe() if args.exe else kit()
