"""Is the AI Chart Reader completely installed? Run by the setup with the Python in .venv.

Every package of requirements.txt must be there in the tested version and must load, and the picture reader must read a
chart that is drawn here with known prices. Says by name what is missing. --quick: the packages only.
"""
import importlib
import sys
from importlib.metadata import PackageNotFoundError, version
from pathlib import Path

HOME = Path(__file__).resolve().parents[1]
LOAD = ('uvicorn', 'fastapi', 'python_multipart', 'httpx', 'numpy', 'cv2', 'onnxruntime', 'PIL', 'pyclipper', 'shapely', 'yaml',
        'rapidocr_onnxruntime')


def wanted(path=HOME / 'requirements.txt'):
    lines = (l.split('#')[0].strip() for l in path.read_text(encoding='utf-8').splitlines())
    return dict(l.split('==') for l in lines if '==' in l)


def package_problems(want=None):
    out = []
    for name, ver in (want or wanted()).items():
        try:
            got = version(name)
        except PackageNotFoundError:
            out.append(f'{name} {ver} is not installed')
            continue
        if got != ver:
            out.append(f'{name} is version {got}, tested is {ver}')
    return out


def load_problems(names=LOAD):
    out = []
    for name in names:
        try:
            importlib.import_module(name)
        except Exception as exc:
            hint = ''
            if 'DLL load failed' in str(exc):
                hint = " (Microsoft's Visual C++ library may be missing: winget install -e --id Microsoft.VCRedist.2015+.x64)"
            out.append(f'{name} does not load: {type(exc).__name__}: {exc}{hint}'[:400])
    return out


def reading_problem():
    sys.path[:0] = [str(HOME), str(HOME / 'tests')]
    from chartgen import random_candles, render
    from engine.vision.reader import read_picture
    data, truth = render(random_candles(90, seed=4), width=900, height=460)
    got, close = read_picture(data), round(truth['candles'][-1]['c'], 2)
    price, count = (got.get('current_price') or {}).get('value'), (got.get('candles') or {}).get('count', 0)
    if price is None or abs(price - close) > 0.011:
        return f'the picture reader read {price} on the test chart instead of {close} ({got.get("reason") or got.get("status")})'
    if abs(count - len(truth['candles'])) > 1:
        return f'the picture reader counted {count} candles on the test chart instead of {len(truth["candles"])}'
    return None


def main(argv):
    found = package_problems()
    found += load_problems()
    if not found and '--quick' not in argv:
        p = reading_problem()
        if p:
            found.append(p)
    for p in found:
        print(' MISSING OR BROKEN: ' + p)
    if not found:
        print(f'All {len(wanted())} Python packages are installed and load' + ('.' if '--quick' in argv else
              ', and the picture reader read the test chart correctly.'))
    return 1 if found else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
