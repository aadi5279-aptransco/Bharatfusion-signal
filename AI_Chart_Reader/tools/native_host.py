"""The Engine On switch. Chrome or Edge starts this small helper when you press "Engine On" in the AI Chart Reader
popup (only that extension may call it: see native_host.json). It does two things only: say whether the engine is
running, and start it (hidden, writing to data/engine.log). It reads no pages, no files and no accounts.

Messages (Chrome native messaging: 4-byte length + JSON): {"cmd": "status"} or {"cmd": "start", "port": 8777}.
"""
from __future__ import annotations

import json
import os
import struct
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

HOME = Path(__file__).resolve().parents[1]
PYTHON = HOME / '.venv' / 'Scripts' / 'python.exe'
LOCAL = urllib.request.build_opener(urllib.request.ProxyHandler({}))      # this PC only: never through an office proxy
DETACHED_PROCESS, NEW_GROUP, BREAKAWAY = 0x00000008, 0x00000200, 0x01000000


def read_message(stream):
    head = stream.read(4)
    if len(head) < 4:
        return None
    size = struct.unpack('<I', head)[0]
    if size > 4096:
        return None
    try:
        return json.loads(stream.read(size).decode('utf-8'))
    except ValueError:
        return None


def send(stream, obj):
    body = json.dumps(obj).encode('utf-8')
    stream.write(struct.pack('<I', len(body)) + body)
    stream.flush()


def ping(port, timeout=1.0):
    try:
        with LOCAL.open(f'http://127.0.0.1:{port}/api/ping', timeout=timeout) as r:
            return json.loads(r.read().decode('utf-8'))
    except Exception:
        return None


def data_dir():
    return Path(os.environ.get('CHART_READER_DATA') or HOME / 'data')


def start(port, wait_s=25.0):
    got = ping(port)
    if got and got.get('app') == 'AI Chart Reader':
        return {'ok': True, 'state': 'running', 'note': 'The engine was already running.', 'version': got.get('version')}
    if got:
        return {'ok': False, 'state': 'port busy', 'error': f'Another program is using port {port}.'}
    if not PYTHON.is_file():
        return {'ok': False, 'state': 'not installed', 'error': 'Run SETUP_CHART_READER.bat first.'}
    data = data_dir()
    data.mkdir(parents=True, exist_ok=True)
    env = dict(os.environ, CHART_READER_PORT=str(port))
    with open(data / 'engine.log', 'ab') as log:
        args = dict(cwd=str(HOME), env=env, stdin=subprocess.DEVNULL, stdout=log, stderr=log, close_fds=True)
        try:                                            # leave the browser's process group so it outlives this helper
            proc = subprocess.Popen([str(PYTHON), '-m', 'engine.main'], creationflags=DETACHED_PROCESS | NEW_GROUP | BREAKAWAY, **args)
        except OSError:
            proc = subprocess.Popen([str(PYTHON), '-m', 'engine.main'], creationflags=DETACHED_PROCESS | NEW_GROUP, **args)
    deadline = time.time() + wait_s
    while time.time() < deadline:
        got = ping(port, 0.8)
        if got:
            return {'ok': True, 'state': 'running', 'note': 'Engine started.', 'version': got.get('version')}
        if proc.poll() == 3:                            # engine.main.NOT_SET_UP
            return {'ok': False, 'state': 'not installed', 'error': 'A Python package is missing: the setup is not finished. '
                                                                    'Run SETUP_CHART_READER.bat, then press Engine On again.'}
        time.sleep(0.4)
    return {'ok': False, 'state': 'starting', 'error': f'The engine did not answer within {int(wait_s)} s. '
                                                       f'See {data / "engine.log"}.'}


def handle(msg):
    if not isinstance(msg, dict):
        return {'ok': False, 'error': 'Bad message.'}
    port = msg.get('port', 8777)
    if not isinstance(port, int) or not 1024 <= port <= 65535:
        return {'ok': False, 'error': 'Bad port.'}
    if msg.get('cmd') == 'status':
        got = ping(port)
        return {'ok': True, 'state': 'running' if got else 'off', 'version': got and got.get('version')}
    if msg.get('cmd') == 'start':
        return start(port)
    return {'ok': False, 'error': 'Unknown command.'}


def main():
    stdin, stdout = sys.stdin.buffer, sys.stdout.buffer
    msg = read_message(stdin)
    send(stdout, handle(msg) if msg is not None else {'ok': False, 'error': 'No message.'})
    return 0


if __name__ == '__main__':
    sys.exit(main())
