"""Close a running AI Chart Reader engine so setup can update its files. Prints none, stopped or running."""
import socket
import sys
import time
import urllib.request
from pathlib import Path

HOME = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HOME))
from engine import config  # noqa: E402


def listening(port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex((config.HOST, port)) == 0


def stop(port=config.PORT, wait=10.0):
    if not listening(port):
        return 'none'
    token_file = config.DATA / 'engine.token'
    try:
        token = token_file.read_text(encoding='ascii').strip()
        req = urllib.request.Request(f'http://{config.HOST}:{port}/api/exit', data=b'{}', method='POST',
                                     headers={'X-Chart-Reader': '1', 'X-Exit-Token': token,
                                              'Content-Type': 'application/json'})
        urllib.request.build_opener(urllib.request.ProxyHandler({})).open(req, timeout=5).read()      # not through a proxy
    except (OSError, ValueError):
        return 'running'
    end = time.monotonic() + wait
    while time.monotonic() < end:
        if not listening(port):
            return 'stopped'
        time.sleep(0.25)
    return 'running'


if __name__ == '__main__':
    result = stop()
    if result == 'running':
        print(f'Something is still using port {config.PORT}. Close the "AI Chart Reader engine" window and run setup again.')
        sys.exit(1)
    print('The running engine was closed.' if result == 'stopped' else 'The engine was not running.')
