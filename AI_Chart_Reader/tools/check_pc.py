"""First step of the setup: can this PC run the AI Chart Reader? Uses only what comes with Python.

--python   only says (exit code 0 or 1) whether the Python that runs this file is a fitting one.
Without it, everything that would stop the setup half-way is looked at, and each problem is said with what to do.
"""
import shutil
import sys
import sysconfig
from pathlib import Path

HOME = Path(__file__).resolve().parents[1]
OLDEST, NEWEST = (3, 11), (3, 14)          # the picture reader has no files for Python 3.15 yet (checked 29 Dec 2026)
LONGEST_FOLDER = 100                        # the packages add up to 125 letters, and Windows stops at 260 with room to spare
FREE_MB = 900
NEEDED = ('engine/main.py', 'engine/app.py', 'engine/vision/reader.py', 'engine/vision/candles.py', 'engine/viewer.html',
          'extension/manifest.json', 'extension/background.js', 'extension/content.js', 'extension/popup.html',
          'extension/lib/overlay.js', 'requirements.txt', 'tests/chartgen.py', 'tools/check_install.py',
          'tools/native_host.bat', 'tools/register_native_host.py', 'START_CHART_READER.bat')


def python_problem(version=sys.version_info, platform=None):
    v, platform = tuple(version[:2]), platform or sysconfig.get_platform()
    if not OLDEST <= v <= NEWEST:
        return f'Python {v[0]}.{v[1]} does not fit: the Chart Reader needs Python 3.11, 3.12, 3.13 or 3.14.'
    if platform != 'win-amd64':
        return f'This Python is not the normal 64-bit one ({platform}): install the 64-bit Python 3.11.'
    return None


def missing_files(home=HOME):
    return [f for f in NEEDED if not (home / f).is_file()]


def missing_windows_files():
    import ctypes
    out = []
    for name in ('msvcp140.dll', 'msvcp140_1.dll'):
        try:
            ctypes.WinDLL(name)
        except OSError:
            out.append(name)
    return out


def problems(home=HOME):
    out = []
    p = python_problem()
    if p:
        out.append(p)
    gone = missing_files(home)
    if gone:
        out.append(f'The folder is not complete, {len(gone)} file(s) are missing (for example {gone[0]}). Extract the whole ZIP '
                   'first (right-click it, Extract All), or copy the whole AI_Chart_Reader folder again.')
    if len(str(home)) > LONGEST_FOLDER:
        out.append(f'The folder name is too long for Windows ({len(str(home))} letters, at most {LONGEST_FOLDER}). Move the '
                   r'AI_Chart_Reader folder to a short place such as C:\AI_Chart_Reader and run the setup there.')
    try:
        free = shutil.disk_usage(home).free // 1_000_000
        if free < FREE_MB and not (home / '.venv').is_dir():
            out.append(f'Only {free} MB are free on this drive; the packages need about {FREE_MB} MB.')
    except OSError:
        pass
    if sys.platform == 'win32' and missing_windows_files():
        out.append("Microsoft's Visual C++ library is missing; the picture reader needs it. Install it with this command, or "
                   'from https://aka.ms/vs/17/release/vc_redist.x64.exe, then run the setup again:\n'
                   '       winget install -e --id Microsoft.VCRedist.2015+.x64')
    return out


def main(argv):
    if '--python' in argv:
        return 1 if python_problem() else 0
    print(f'Using Python {sys.version.split()[0]}, {sys.executable}')
    found = problems()
    for p in found:
        print(' PROBLEM: ' + p)
    if not found:
        print('This PC is ready: Python, files, folder, disk space and the Visual C++ library are fine.')
    return 1 if found else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
