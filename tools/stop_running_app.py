"""Before setup replaces .venv or rebuilds the web page, close a copy of the app that is still running on this PC.

It uses the app's own local Exit control (the same as the "Stop the local app" button): a token from
/api/v1/app/control, then /api/v1/app/exit. Only 127.0.0.1 is contacted, nothing is killed by force, and no
credential is read. Exit 0 when no copy is running or it has stopped; 1 when one is still running.
"""
from __future__ import annotations
import json
import os
import socket
import sys
import time
from urllib.error import URLError
from urllib.request import Request, urlopen


def listening(port, host='127.0.0.1'):
    with socket.socket() as s:
        s.settimeout(.5)
        return s.connect_ex((host, port)) == 0


def stop(port, wait=25., opener=urlopen, is_listening=listening, sleep=time.sleep):
    """'none', 'stopped' or 'running' (it did not stop, or it is an old copy without the Exit control)."""
    if not is_listening(port):
        return 'none'
    base = f'http://127.0.0.1:{port}'
    try:
        with opener(Request(base+'/api/v1/app/control'), timeout=5) as r:
            token = json.loads(r.read().decode('utf-8')).get('token')
        if token:
            ask = Request(base+'/api/v1/app/exit', data=b'{}', method='POST',
                          headers={'X-App-Control': token, 'Content-Type': 'application/json'})
            with opener(ask, timeout=10) as r:
                r.read()
    except (URLError, OSError, ValueError):
        pass                                              # Still checked below.
    end = time.monotonic()+wait
    while time.monotonic() < end:
        if not is_listening(port):
            return 'stopped'
        sleep(.5)
    return 'running'


if __name__ == '__main__':
    port = int(os.getenv('INSIGHTS_PORT', '8765'))
    got = stop(port)
    if got == 'none':
        print('The app is not running.')
    elif got == 'stopped':
        print('The running app was closed so it can be updated.')
    else:
        print(f'The app on port {port} is still running. Close its window (or press "Stop the local app" in it), then run this again.')
    sys.exit(1 if got == 'running' else 0)
