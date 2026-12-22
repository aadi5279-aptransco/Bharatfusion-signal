"""Registers (or with --remove, unregisters) the Engine On helper for Chrome and Edge for this Windows user only.

Writes tools/native_host.json (it holds this PC's folder path, so it is made on each PC and not kept in git) and
points HKEY_CURRENT_USER\\Software\\{Google\\Chrome, Microsoft\\Edge}\\NativeMessagingHosts\\<NAME> at it. Only the
AI Chart Reader extension (fixed ID from the "key" in extension/manifest.json) may start the helper.
"""
from __future__ import annotations

import base64
import hashlib
import json
import sys
from pathlib import Path

NAME = 'com.aichartreader.engine'
HOME = Path(__file__).resolve().parents[1]
MANIFEST = HOME / 'tools' / 'native_host.json'
BROWSERS = {'Chrome': r'Software\Google\Chrome\NativeMessagingHosts', 'Edge': r'Software\Microsoft\Edge\NativeMessagingHosts'}


def extension_id():
    key = json.loads((HOME / 'extension' / 'manifest.json').read_text(encoding='utf-8'))['key']
    digest = hashlib.sha256(base64.b64decode(key)).hexdigest()[:32]
    return ''.join(chr(ord('a') + int(c, 16)) for c in digest)


def host_manifest():
    return {'name': NAME, 'description': 'AI Chart Reader: starts the local engine when you press Engine On',
            'path': str(HOME / 'tools' / 'native_host.bat'), 'type': 'stdio',
            'allowed_origins': [f'chrome-extension://{extension_id()}/']}


def register():
    import winreg
    MANIFEST.write_text(json.dumps(host_manifest(), indent=2), encoding='utf-8')
    done = []
    for browser, base in BROWSERS.items():
        with winreg.CreateKey(winreg.HKEY_CURRENT_USER, base + '\\' + NAME) as k:
            winreg.SetValueEx(k, '', 0, winreg.REG_SZ, str(MANIFEST))
        done.append(browser)
    return done


def unregister():
    import winreg
    done = []
    for browser, base in BROWSERS.items():
        try:
            winreg.DeleteKey(winreg.HKEY_CURRENT_USER, base + '\\' + NAME)
            done.append(browser)
        except FileNotFoundError:
            pass
    MANIFEST.unlink(missing_ok=True)
    return done


def registered():
    import winreg
    out = {}
    for browser, base in BROWSERS.items():
        try:
            with winreg.OpenKey(winreg.HKEY_CURRENT_USER, base + '\\' + NAME) as k:
                out[browser] = winreg.QueryValueEx(k, '')[0]
        except FileNotFoundError:
            out[browser] = None
    return out


def main(argv):
    if '--remove' in argv:
        print('Engine On switch removed for: ' + (', '.join(unregister()) or 'nothing was registered'))
        return 0
    browsers = register()
    print(f'Engine On switch registered for {" and ".join(browsers)} (extension {extension_id()}).')
    return 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
