"""After the app folder is copied to another PC, point the .env lines that name files in the old folder at this folder.

Only the file lines below change, and only when the named file is missing here while a file of the same name sits
in this folder. The Dhan lines are never changed and their values are never printed: only whether they are filled.
"""
from __future__ import annotations
import sys
from pathlib import Path, PureWindowsPath

FILES = ('INSIGHTS_HOLIDAY_FILE', 'INSIGHTS_SECTOR_MAP_FILE', 'INSIGHTS_LICENSED_DELIVERY_FILE')
DEFAULTS = {'INSIGHTS_HOLIDAY_FILE': 'insights_holidays.json', 'INSIGHTS_SECTOR_MAP_FILE': 'insights_sector_map.json'}
DHAN = ('DHAN_CLIENT_ID', 'DHAN_ACCESS_TOKEN')
BOM = b'\xef\xbb\xbf'


def point_here(folder):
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
        elif value:
            notes.append(f'{key} NOT FOUND: copy {name} into {folder}')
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
