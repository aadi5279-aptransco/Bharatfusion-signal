"""After the app folder is copied to another PC, point the .env lines that name files in the old folder at this folder.

Only the file lines below change, and only when the named file is missing here while a file of the same name sits
in this folder. The saved data folder is set the same way: when the configured one is missing and a folder named
.bharatsignal-insights sits next to the app folder (for example both pasted into D:\\), .env is pointed at it, so the
data need not go on drive C. The Dhan lines are never changed and their values are never printed: only whether
they are filled.
"""
from __future__ import annotations
import sys
from pathlib import Path, PureWindowsPath

FILES = ('INSIGHTS_HOLIDAY_FILE', 'INSIGHTS_SECTOR_MAP_FILE', 'INSIGHTS_LICENSED_DELIVERY_FILE')
DEFAULTS = {'INSIGHTS_HOLIDAY_FILE': 'insights_holidays.json', 'INSIGHTS_SECTOR_MAP_FILE': 'insights_sector_map.json'}
DHAN = ('DHAN_CLIENT_ID', 'DHAN_ACCESS_TOKEN')
DATA, DATA_NAME = 'BHARATSIGNAL_INSIGHTS_HOME', '.bharatsignal-insights'
BOM = b'\xef\xbb\xbf'


def _data(folder, lines, home):
    """Chooses the saved data folder line in place and says what it did."""
    key = lambda l: l.partition('=')[0].strip()
    active = [i for i, l in enumerate(lines) if '=' in l and key(l) == DATA]
    quiet = [i for i, l in enumerate(lines) if l.lstrip().startswith('#') and '=' in l and key(l.lstrip().lstrip('#')) == DATA]
    current = lines[active[-1]].partition('=')[2].strip().strip('"').strip("'") if active else ''
    beside = folder.parent/DATA_NAME
    if current and Path(current).is_dir():
        return f'Saved data folder is fine: {current}'
    if beside.is_dir():
        line = f'{DATA}={beside}'
        if active or quiet:
            lines[(active or quiet)[-1]] = line
        else:
            lines.insert(len(lines) - 1 if lines and lines[-1] == '' else len(lines), line)
        return f'Saved data folder now set to {beside}'
    if current:
        return f'Saved data folder NOT FOUND: {current}. Copy {DATA_NAME} there, or next to this app folder.'
    if active:                                                       # An empty value would make the app use the current folder.
        lines[active[-1]] = f'# {DATA}='
    default = Path(home)/DATA_NAME
    return f'Saved data folder: {default}' + ('' if default.is_dir() else ' (NOT FOUND: the app starts without saved history)')


def point_here(folder, home=None):
    """Rewrites folder/.env in place and returns plain-language lines saying what was done."""
    folder = Path(folder).resolve()
    env, notes = folder/'.env', []
    if not env.exists():
        example = folder/'.env.example'
        if not example.exists():
            raise FileNotFoundError(f'Neither .env nor .env.example is in {folder}')
        env.write_bytes(example.read_bytes())
        notes.append('Made a new .env from .env.example.')
    raw = env.read_bytes()
    text = raw[len(BOM):].decode('utf-8') if raw.startswith(BOM) else raw.decode('utf-8')   # python-dotenv does not skip a BOM.
    newline = '\r\n' if '\r\n' in text else '\n'
    lines, filled = text.split(newline), {}
    for i, line in enumerate(lines):
        key, sep, value = line.partition('=')
        key, value = key.strip(), value.strip().strip('"').strip("'")
        if not sep or key.startswith('#'):
            continue
        if key in DHAN:
            filled[key] = bool(value)
        if key not in FILES:
            continue
        name = PureWindowsPath(value).name if value else DEFAULTS.get(key)
        if value and Path(value).is_file():
            notes.append(f'{key} is fine: {value}')
        elif name and (folder/name).is_file():
            lines[i] = f'{key}={folder/name}'
            notes.append(f'{key} now points to {folder/name}')
        elif key == 'INSIGHTS_HOLIDAY_FILE':                             # optional: the app reads NSE's own list (insights/holidays.py)
            notes.append(f'{key} is not needed: the app reads the trading holidays from NSE by itself.')
        elif value:
            notes.append(f'{key} NOT FOUND: copy {name} into {folder}')
        elif key in DEFAULTS:                                            # A download from GitHub has no calendar files.
            notes.append(f'{key} is EMPTY: copy {name} from the old PC into {folder}, then run this setup again.')
    notes.append(_data(folder, lines, Path.home() if home is None else home))
    new = newline.join(lines).encode('utf-8')
    if new != raw:
        env.write_bytes(new)
    for key in DHAN:
        notes.append(f'{key} is filled.' if filled.get(key) else f'{key} is EMPTY: open .env with Notepad and fill it.')
    return notes


def main(argv=None):
    folder = Path((argv or sys.argv)[1]) if len(argv or sys.argv) > 1 else Path(__file__).resolve().parents[1]
    try:
        notes = point_here(folder)
    except FileNotFoundError as e:
        print(e)
        return 1
    print('\n'.join(notes))
    return 0


if __name__ == '__main__':
    sys.exit(main())
