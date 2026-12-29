"""Makes one ZIP that holds the whole AI Chart Reader for another PC: the program, the extension, the guides and every
Python package for Python 3.11 to 3.14, so its setup needs no internet. Written to out/AI_Chart_Reader_<version>.zip.

Only the files named here go in: never your pictures (data), your .venv or this PC's Engine On file.
"""
import subprocess
import sys
import zipfile
from pathlib import Path

HOME = Path(__file__).resolve().parents[1]
sys.path[:0] = [str(HOME), str(HOME / 'tools')]
from check_install import wanted  # noqa: E402
from check_pc import NEEDED, NEWEST, OLDEST  # noqa: E402
from engine import config  # noqa: E402

FOLDERS = ('engine', 'extension', 'tests', 'tools', 'docs', 'packages')
LEAVE_OUT = {'__pycache__', 'native_host.json', '.DS_Store'}
PYTHONS = [f'{OLDEST[0]}.{m}' for m in range(OLDEST[1], NEWEST[1] + 1)]


def wheel_name(name):
    return name.lower().replace('-', '_').replace('.', '_')


def fits(wheel, python):
    """Does this file work with that Python on 64-bit Windows? (name-version[-build]-python-abi-platform.whl)"""
    tags, abi, platform = wheel.name[:-4].split('-')[-3:]
    minor = int(python.split('.')[1])
    if platform not in ('any', 'win_amd64'):
        return False
    for tag in tags.split('.'):
        if tag in ('py3', 'py2.py3') or tag == f'cp3{minor}':
            return True
        if abi == 'abi3' and tag.startswith('cp3') and int(tag[3:] or 0) <= minor:
            return True
    return False


def absent(folder, python, want):
    have = {}
    for w in folder.glob('*.whl'):
        if fits(w, python):
            have.setdefault(wheel_name(w.name.split('-')[0]), set()).add(w.name.split('-')[1])
    return [f'{n}=={v}' for n, v in want.items() if v not in have.get(wheel_name(n), set())]


def get_packages(folder, want):
    folder.mkdir(exist_ok=True)
    for old in folder.glob('*.whl'):                         # versions no longer in requirements.txt
        if want.get(next((n for n in want if wheel_name(n) == wheel_name(old.name.split('-')[0])), '')) != old.name.split('-')[1]:
            old.unlink()
    for python in PYTHONS:
        need = absent(folder, python, want)
        if not need:
            continue
        print(f'Getting {len(need)} packages for Python {python}...', flush=True)
        cmd = [sys.executable, '-m', 'pip', 'download', '-q', '--disable-pip-version-check', '--use-feature=truststore', '--no-deps',
               '--ignore-requires-python', '--only-binary=:all:', '--platform', 'win_amd64', '--implementation', 'cp',
               '--python-version', python, '-d', str(folder), *need]
        subprocess.run(cmd, check=True)
    return {p: absent(folder, p, want) for p in PYTHONS}


def files(home=HOME):
    for p in sorted(home.iterdir()):
        if p.is_file() and p.suffix in ('.bat', '.md', '.txt', '.pdf') or p.name == '.gitignore':
            yield p
    for name in FOLDERS:
        for p in sorted((home / name).rglob('*')):
            if p.is_file() and not LEAVE_OUT & set(p.relative_to(home).parts) and p.suffix not in ('.pyc', '.part'):
                yield p


def make(out=None):
    want = wanted()
    gaps = {p: g for p, g in get_packages(HOME / 'packages', want).items() if g}
    if gaps:
        print('Not found: ' + '; '.join(f'Python {p}: {", ".join(g)}' for p, g in gaps.items()))
        return None
    out = Path(out or HOME / 'out' / f'AI_Chart_Reader_{config.VERSION}.zip')
    out.parent.mkdir(exist_ok=True)
    part = out.with_suffix('.part')
    with zipfile.ZipFile(part, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as z:
        for p in files():
            z.write(p, Path('AI_Chart_Reader') / p.relative_to(HOME),
                    compress_type=zipfile.ZIP_STORED if p.suffix == '.whl' else zipfile.ZIP_DEFLATED)
    with zipfile.ZipFile(part) as z:
        inside = {n.removeprefix('AI_Chart_Reader/') for n in z.namelist()}
        bad = z.testzip() or next((f for f in NEEDED if f not in inside), None)
    if bad:
        print(f'The ZIP is not complete: {bad}')
        return None
    part.replace(out)
    print(f'Ready: {out}\n{out.stat().st_size / 1e6:.0f} MB, {len(inside)} files, with every package for Python {", ".join(PYTHONS)}.')
    return out


if __name__ == '__main__':
    sys.exit(0 if make() else 1)
