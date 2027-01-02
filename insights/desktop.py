"""Windows notifications for the app's messages (the user, 2 January 2027): they come from the app itself, so the browser can be closed.

The bell keeps every message. On the desktop only the kinds the user picks are shown (KINDS; the many scan results and the news are off at first: on 21 December 2026 the app
wrote 210 messages). More than three at once become one line. A click opens the page on the tab of the message.

Windows PowerShell 5.1, a part of Windows, shows the toast; nothing is installed. The text goes to it as data, never as a command. The settings stay on this PC."""
from __future__ import annotations

import base64
import json
import logging
import os
import queue
import subprocess
import threading
import time
import uuid
from pathlib import Path
from urllib.parse import quote
from xml.sax.saxutils import escape, quoteattr

from insights import files

log = logging.getLogger(__name__)
NAME = 'BharatSignal'
POWERSHELL = r'{1AC14E77-02E7-4E5D-B744-2EB1AE5198B7}\WindowsPowerShell\v1.0\powershell.exe'      # shown as the sender when our own name cannot be registered
# key: (what it is, on at first)
KINDS = dict(calls=('Index Options calls: given, target reached, SL hit', True), paper=('Paper trades that closed', True), swing=('Swing Trades by your rules, and the weekly list', True),
             nextday=('Premarket analysis: NIFTY and SENSEX for the next session', True),
             reminders=('Events in 15 minutes and the 15:00 square-off review', True), app=('Dhan token and other matters of the app', True), stocks=('F&O shares: option candidates', False),
             scans=('All other scan results (many on a busy day)', False), news=('Market news', False))
FRESH = 120                               # seconds: an older message is not shown on the desktop any more
TOGETHER = 3                              # seconds to wait for messages that come at the same moment
MANY = 3
FIRST = 20                                # seconds after the start before the first one
LENGTH = dict(title=110, body=230)
SCRIPT = r'''$ErrorActionPreference='Stop'
$d=[Text.Encoding]::UTF8.GetString([Convert]::FromBase64String([Console]::In.ReadToEnd())) | ConvertFrom-Json
$null=[Windows.UI.Notifications.ToastNotificationManager,Windows.UI.Notifications,ContentType=WindowsRuntime]
$null=[Windows.Data.Xml.Dom.XmlDocument,Windows.Data.Xml.Dom.XmlDocument,ContentType=WindowsRuntime]
$n=[Windows.UI.Notifications.ToastNotificationManager]::CreateToastNotifier($d.app)
foreach($m in $d.toasts){$x=New-Object Windows.Data.Xml.Dom.XmlDocument;$x.LoadXml($m);$t=[Windows.UI.Notifications.ToastNotification]::new($x);$t.Tag=$d.tag;$t.Group='bharat';$n.Show($t)}
Start-Sleep -Milliseconds 600
$s='Disabled'
foreach($h in [Windows.UI.Notifications.ToastNotificationManager]::History.GetHistory($d.app)){if($h.Tag -eq $d.tag){$s='Enabled'}}
Write-Output $s'''

CLEAR = r'''$ErrorActionPreference='Stop'
$d=[Text.Encoding]::UTF8.GetString([Convert]::FromBase64String([Console]::In.ReadToEnd())) | ConvertFrom-Json
$null=[Windows.UI.Notifications.ToastNotificationManager,Windows.UI.Notifications,ContentType=WindowsRuntime]
[Windows.UI.Notifications.ToastNotificationManager]::History.RemoveGroup('bharat',$d.app)
Write-Output Cleared'''


def kind_of(uid, msg):
    """Which of KINDS a message of the bell belongs to."""
    uid, tab, kind = str(uid), msg.get('tab'), msg.get('kind')
    if uid.startswith('steady:') or (uid.startswith('option-retest:') and tab == 'Index Options'):
        return 'calls'
    for start, key in (('paper:', 'paper'), ('weekly-watch:', 'swing'), ('my-rules:', 'swing'), ('nextday:', 'nextday'), ('token:', 'app'), ('holidays:', 'app'), ('expiry:', 'stocks')):
        if uid.startswith(start):
            return key
    if kind == 'event' or str(msg.get('title', '')).startswith('Intraday · review open paper'):
        return 'reminders'
    return 'news' if kind == 'news' else 'scans'


def toast_xml(title, body, url):
    cut = lambda s, n: ' '.join(str(s).split())[:n]
    clean = lambda s: ''.join(c for c in s if c >= ' ')
    return (f'<toast activationType="protocol" launch={quoteattr(url)}><visual><binding template="ToastGeneric"><text>{escape(clean(cut(title, LENGTH["title"])))}</text>'
            f'<text>{escape(clean(cut(body, LENGTH["body"])))}</text></binding></visual></toast>')


def register():
    """Our own name on the notifications instead of 'Windows PowerShell': one entry of the signed-in user, without rights of an administrator."""
    try:
        import winreg
        with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, rf'Software\Classes\AppUserModelId\{NAME}') as key:
            winreg.SetValueEx(key, 'DisplayName', 0, winreg.REG_SZ, NAME)
        return NAME
    except (ImportError, OSError):
        return POWERSHELL


def _run(script, data):
    """Runs one of the two scripts above; the data goes in on standard input."""
    exe = Path(os.environ.get('SystemRoot', r'C:\Windows'))/'System32'/'WindowsPowerShell'/'v1.0'/'powershell.exe'
    code = base64.b64encode(script.encode('utf-16-le')).decode()
    r = subprocess.run([str(exe), '-NoProfile', '-NonInteractive', '-EncodedCommand', code], input=base64.b64encode(json.dumps(data).encode('utf-8')), capture_output=True, timeout=25,
                       creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
    if r.returncode:
        raise OSError('Windows did not take it')
    return r.stdout.decode('ascii', 'replace').strip()


def show(toasts):
    """Hands the toasts to Windows. 'Enabled' when they arrived in its list of notifications, 'Disabled' when it dropped them (switched off for the PC or for the app)."""
    return _run(SCRIPT, dict(app=register(), toasts=toasts, tag=uuid.uuid4().hex[:16])) or 'Disabled'


def clear():
    """Takes the app's notifications out of Windows' list: they were read in the app."""
    return _run(CLEAR, dict(app=register()))


class Desktop:
    def __init__(self, root, port, send=show, watch=None, clock=time.time, supported=None, wipe=clear):
        """watch: called about once a minute, for messages nobody else sends (the Dhan token)."""
        self.path, self.port, self.send, self.watch, self.clock = Path(root)/'desktop_notifications.json', port, send, watch, clock
        self.supported = (os.name == 'nt' and os.getenv('BHARATSIGNAL_DESKTOP', '1') != '0') if supported is None else supported
        self.wipe, self._shown = wipe, False
        self.state, self._queue, self._stop, self._thread = '', queue.Queue(maxsize=500), threading.Event(), None

    # ------------------------------------------------------------------------------------------------ settings
    def settings(self):
        try:
            d = json.loads(self.path.read_text('utf-8'))
        except (OSError, ValueError):
            d = {}
        d = d if isinstance(d, dict) else {}
        kinds = d.get('kinds') if isinstance(d.get('kinds'), dict) else {}
        return dict(on=d.get('on') is not False, kinds={k: bool(kinds.get(k, first)) for k, (_, first) in KINDS.items()})

    def save(self, body):
        if not isinstance(body, dict) or not body or set(body)-{'on', 'kinds'} or not isinstance(body.get('on', True), bool):
            raise ValueError('Send on, or kinds')
        kinds = body.get('kinds', {})
        if not isinstance(kinds, dict) or set(kinds)-set(KINDS) or not all(isinstance(v, bool) for v in kinds.values()):
            raise ValueError('Unknown kind of notification')
        d = self.settings()
        d['on'] = body.get('on', d['on'])
        d['kinds'].update(kinds)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.path.with_suffix('.tmp')
        tmp.write_text(json.dumps(d), 'utf-8')
        files.swap(tmp, self.path)
        return self.snapshot()

    def snapshot(self):
        d = self.settings()
        return dict(supported=self.supported, on=d['on'], kinds=[dict(key=k, text=t, on=d['kinds'][k]) for k, (t, _) in KINDS.items()], state=self.state)

    # ------------------------------------------------------------------------------------------------ messages
    def url(self, tab):
        tab = 'Dashboard' if tab in (None, '', 'Event Calendar') else str(tab)
        return f'http://127.0.0.1:{self.port}/?tab={quote(tab)}'

    def push(self, uid, msg, created):
        """Called for every new message of the bell."""
        if not self.supported or self.clock()-created > FRESH:
            return False
        d, kind = self.settings(), kind_of(uid, msg)
        if not d['on'] or not d['kinds'][kind]:
            return False
        try:
            self._queue.put_nowait((kind, msg, created))
            return True
        except queue.Full:
            return False

    def deliver(self, got):
        """Shows what came together: each on its own, or one line for many."""
        got = [x for x in got if self.clock()-x[2] <= FRESH]
        if not got:
            return 0
        if len(got) > MANY:
            names = ' · '.join(m['title'] for _, m, _ in got[:3])
            out = [toast_xml(f'{len(got)} new messages', names, self.url('Dashboard'))]
        else:
            out = [toast_xml(m['title'], m['body'], self.url(m.get('tab'))) for _, m, _ in got]
        try:
            self.state = self.send(out)
            self._shown = True
        except (OSError, subprocess.SubprocessError, ValueError) as exc:
            self.state = 'Failed'
            log.warning('Desktop notification failed (%s)', type(exc).__name__)
            return 0
        return len(out)

    def read(self):
        """All messages were read in the app: what still waits is dropped and Windows' list is emptied, without holding up the click."""
        while not self._queue.empty():
            try:
                self._queue.get_nowait()
            except queue.Empty:
                break
        if not self.supported or not self._shown:
            return
        self._shown = False

        def work():
            try:
                self.wipe()
            except (OSError, subprocess.SubprocessError, ValueError) as exc:
                log.info('Windows list not cleared (%s)', type(exc).__name__)
        threading.Thread(target=work, name='DesktopClear', daemon=True).start()

    def test(self):
        """One notification now, and what Windows says about it."""
        if not self.supported:
            return dict(self.snapshot(), sent=False)
        sent = self.deliver([('app', dict(title='BharatSignal notifications work', body='You will see calls, paper trades and your swing rules here. A click opens the app.', tab='Dashboard'), self.clock())])
        return dict(self.snapshot(), sent=bool(sent) and self.state == 'Enabled')

    def start(self):
        if self._thread or not self.supported:
            return

        def run():
            if self._stop.wait(FIRST):
                return
            looked = -1e9
            while not self._stop.is_set():
                if self.watch and time.monotonic()-looked > 60:
                    looked = time.monotonic()
                    try:
                        self.watch()
                    except Exception as exc:
                        log.info('Desktop watch skipped (%s)', type(exc).__name__)
                try:
                    got = [self._queue.get(timeout=2)]
                except queue.Empty:
                    continue
                if self._stop.wait(TOGETHER):
                    return
                while not self._queue.empty():
                    got.append(self._queue.get_nowait())
                self.deliver(got)
        self._thread = threading.Thread(target=run, name='DesktopNotifications', daemon=True)
        self._thread.start()

    def stop(self):
        self._stop.set()
