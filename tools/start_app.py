"""START.bat: open the app with a double-click. Nothing has to be typed and no black window stays open.

  the app is already running    only its page is opened, never a second copy
  not running                   it is started without a window; the page opens when the app really answers, so it is never a blank page
  it does not start             the last lines of app.log are shown, and the window stays open

To stop the app use the Exit button at the top of its page (setup uses the same way). Only 127.0.0.1 is contacted here.
"""
from __future__ import annotations

import os
import subprocess
import sys
import time
import webbrowser
from contextlib import contextmanager
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.request import urlopen

HERE = Path(__file__).resolve().parents[1]
WAIT = 180.                                                # seconds; the first start after an update is the slowest
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0) | getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0)


def answers(url, timeout=3.):
    """Does the app itself answer there, not another program on the same port?"""
    try:
        with urlopen(url, timeout=timeout) as r:
            return b'BharatSignal' in r.read(4096)
    except HTTPError:
        return False
    except (URLError, OSError, ValueError):
        return False


def taken(port):
    import socket
    with socket.socket() as s:
        s.settimeout(.5)
        return s.connect_ex(('127.0.0.1', port)) == 0


@contextmanager
def only_one(path):
    """True for the first START.bat; False while another one is still starting the app (two double-clicks)."""
    import msvcrt
    path.parent.mkdir(parents=True, exist_ok=True)
    f = open(path, 'a+b')
    try:
        f.seek(0)
        try:
            msvcrt.locking(f.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            yield False
            return
        try:
            yield True
        finally:
            f.seek(0)
            msvcrt.locking(f.fileno(), msvcrt.LK_UNLCK, 1)
    finally:
        f.close()


def launch(command, log, cwd=HERE):
    """Start the app without a window; what it prints goes to `log` (written anew at each start)."""
    with open(log, 'wb') as out:
        return subprocess.Popen(command, cwd=str(cwd), stdin=subprocess.DEVNULL, stdout=out, stderr=subprocess.STDOUT, creationflags=NO_WINDOW,
                                env=dict(os.environ, INSIGHTS_QUIET='1', PYTHONIOENCODING='utf-8', PYTHONUNBUFFERED='1'))


def wait(url, process=None, seconds=WAIT, pause=.5, say=lambda: None):
    """'ready', 'ended' (the app stopped by itself) or 'slow'."""
    end = time.monotonic()+seconds
    while time.monotonic() < end:
        if answers(url):
            return 'ready'
        if process is not None and process.poll() is not None:
            return 'ended'
        say()
        time.sleep(pause)
    return 'slow'


def tail(log, n=12):
    try:
        return '\n'.join(Path(log).read_text('utf-8', 'replace').splitlines()[-n:])
    except OSError:
        return ''


def start(port, root, command=None, show=webbrowser.open, out=print, seconds=WAIT):
    """Exit code of START.bat: 0 when the page is open."""
    url, root = f'http://127.0.0.1:{port}/', Path(root)
    log = root/'app.log'
    dots = lambda: out('.', end='', flush=True)
    if answers(url):
        out('The app is already running. Opening its page.')
        show(url)
        return 0
    with only_one(root/'start.lock') as first:
        if not first or taken(port):                       # another START.bat is at it, or the app is still loading
            out('The app is starting already. Its page opens when it is ready', end='', flush=True)
            got = wait(url, None, seconds if not first else min(seconds, 60), say=dots)
            out('')
            if got == 'ready':
                show(url)
                return 0
            out(f'Something else is using port {port}, or the app is stuck. Restart the PC, then double-click START.bat again.')
            return 1
        out('Starting BharatSignal. Its page opens by itself when it is ready', end='', flush=True)
        process = launch(command or [sys.executable, str(HERE/'run_insights.py')], log)
        got = wait(url, process, seconds, say=dots)
        out('')
        if got == 'ready':
            out('The app is running. To stop it, press Exit at the top of its page.')
            show(url)
            return 0
        out('The app did not start. Its last messages:' if got == 'ended' else f'The app does not answer after {seconds:.0f} seconds. Its last messages:')
        out(tail(log) or '(none)')
        out(f'\nRun SETUP_ON_THIS_PC.bat and then START.bat again. All messages are in {log}')
        return 1


if __name__ == '__main__':
    sys.path.insert(0, str(HERE))
    try:
        from dotenv import load_dotenv
        load_dotenv(HERE/'.env', override=False)
    except ImportError:
        pass
    from insights.config import API_PORT, ROOT
    sys.exit(start(API_PORT, ROOT, show=(lambda url: None) if os.getenv('INSIGHTS_NO_BROWSER') else webbrowser.open))
