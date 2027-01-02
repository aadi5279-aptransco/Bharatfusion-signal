"""Windows notifications (insights/desktop.py) and the messages behind them. Nothing is shown on the real desktop here: the sender is replaced."""
import json
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path
from types import SimpleNamespace
from unittest import mock
from xml.etree import ElementTree as ET

from insights import desktop as D
from insights.config import IST
from insights.event_center import EventCenter
from insights.my_rules import MyRules
from insights.smart_money import base_entry as B


def message(title='T', body='B', tab='Swing Trades', kind='research'):
    return dict(title=title, body=body, tab=tab, kind=kind)


class DesktopTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root, self.sent = Path(tmp.name), []
        self.d = D.Desktop(self.root, 8765, send=lambda x: self.sent.append(x) or 'Enabled', clock=lambda: 1000., supported=True)

    def test_every_message_has_its_kind(self):
        for uid, msg, kind in (('steady:1:given', message(tab='Index Options'), 'calls'), ('option-retest:NIFTY', message(tab='Index Options'), 'calls'), ('option-retest:stocks:1', message(tab='F&O Stocks'), 'scans'),
                               ('paper:1:closed', message(), 'paper'), ('my-rules:A:b:bought', message(), 'swing'), ('weekly-watch:1', message(), 'swing'), ('token:x:soon', message(), 'app'), ('nextday:NIFTY:1:MORNING', message(), 'nextday'), ('holidays:2027:1', message(), 'app'),
                               ('expiry:A:1:CE', message(), 'stocks'), ('expiry-radar:A', message(), 'scans'), ('ab12', message(kind='event'), 'reminders'), ('ab13', message('Intraday · review open paper positions'), 'reminders'),
                               ('news:1', message(kind='news'), 'news'), ('cd45', message(), 'scans')):
            self.assertEqual(D.kind_of(uid, msg), kind, uid)

    def test_only_the_chosen_kinds_and_only_fresh_ones(self):
        self.assertTrue(self.d.push('steady:1', message(), 990.))
        self.assertFalse(self.d.push('news:1', message(kind='news'), 990.))                # off at first
        self.assertFalse(self.d.push('steady:1', message(), 800.))                         # an old message after a restart
        self.d.save(dict(kinds=dict(news=True)))
        self.assertTrue(self.d.push('news:1', message(kind='news'), 990.))
        self.d.save(dict(on=False))
        self.assertFalse(self.d.push('steady:1', message(), 990.))
        again = D.Desktop(self.root, 8765, supported=True)
        self.assertEqual((again.settings()['on'], again.settings()['kinds']['news'], again.settings()['kinds']['scans']), (False, True, False))

    def test_a_wrong_choice_is_refused_and_a_broken_file_gives_the_first_choice(self):
        for body in (None, {}, dict(on='yes'), dict(kinds=dict(nonsense=True)), dict(kinds=dict(news=1)), dict(other=1)):
            with self.assertRaises(ValueError):
                self.d.save(body)
        self.d.path.write_text('[broken', 'utf-8')
        self.assertTrue(self.d.settings()['on'])

    def test_the_text_is_data_and_a_click_opens_the_tab(self):
        x = D.toast_xml('A & B <toast>\x07', '"₹1,234"\n'+'x'*900, self.d.url('F&O Stocks'))
        t = ET.fromstring(x)
        self.assertEqual((t.get('activationType'), t.get('launch')), ('protocol', 'http://127.0.0.1:8765/?tab=F%26O%20Stocks'))
        title, body = [n.text for n in t.iter('text')]
        self.assertEqual(title, 'A & B <toast>')
        self.assertTrue(body.startswith('"₹1,234" xxx') and len(body) <= D.LENGTH['body'])
        self.assertEqual(self.d.url('Event Calendar'), 'http://127.0.0.1:8765/?tab=Dashboard')
        for script in (D.SCRIPT, D.CLEAR):
            self.assertEqual(script.count("'") % 2, 0)                                    # every quote of the scripts is closed
        self.assertNotIn('toasts', D.SCRIPT.replace('$d.toasts', ''))                     # the script itself holds no message

    def test_many_at_once_are_one_line(self):
        self.assertEqual(self.d.deliver([('calls', message(f'M{i}'), 990.) for i in range(3)]), 3)
        self.assertEqual(self.d.deliver([('calls', message(f'M{i}'), 990.) for i in range(9)]), 1)
        self.assertIn('9 new messages', self.sent[1][0])
        self.assertEqual(self.d.deliver([('calls', message(), 100.)]), 0)                  # too old by the time it is shown

    def test_the_test_says_what_windows_did(self):
        self.assertTrue(self.d.test()['sent'])
        self.d.send = lambda x: 'Disabled'
        self.assertEqual((self.d.test()['sent'], self.d.snapshot()['state']), (False, 'Disabled'))
        self.d.send = mock.Mock(side_effect=OSError('no'))
        self.assertEqual((self.d.test()['sent'], self.d.snapshot()['state']), (False, 'Failed'))
        other = D.Desktop(self.root, 1, send=mock.Mock(), supported=False)
        self.assertFalse(other.test()['sent'] or other.push('steady:1', message(), 1e12))
        other.send.assert_not_called()

    def test_the_sender_passes_the_text_on_standard_input(self):
        with mock.patch.object(D.subprocess, 'run', return_value=SimpleNamespace(returncode=0, stdout=b'Enabled\r\n')) as run, mock.patch.object(D, 'register', return_value='BharatSignal'):
            self.assertEqual(D.show(['<toast>secret text</toast>']), 'Enabled')
        args, more = run.call_args
        self.assertNotIn('secret', ' '.join(args[0]))
        self.assertEqual(json.loads(D.base64.b64decode(more['input']))['toasts'], ['<toast>secret text</toast>'])
        with mock.patch.object(D.subprocess, 'run', return_value=SimpleNamespace(returncode=1, stdout=b'')), mock.patch.object(D, 'register', return_value='x'), self.assertRaises(OSError):
            D.show([])

    def test_the_bell_tells_the_desktop_once_for_each_new_message(self):
        ec = EventCenter(self.root, None)
        ec.desktop = mock.Mock()
        ec.publish('steady:1:given', 'Call', 'Text', 'Index Options', now=time.time())
        ec.publish('steady:1:given', 'Call', 'Text', 'Index Options', now=time.time())
        self.assertEqual((ec.desktop.push.call_count, ec.desktop.push.call_args[0][0]), (1, 'steady:1:given'))
        self.assertEqual(ec.notifications()['unread'], 1)

    def test_all_read_empties_the_list_of_windows_once(self):
        wiped = []
        self.d.wipe = lambda: wiped.append(1)
        self.d.read()
        self.assertEqual(wiped, [])                                                        # nothing was shown yet
        self.d.test()
        self.d.push('steady:1', message(), 990.)
        ec = EventCenter(self.root, None)
        ec.desktop = self.d
        ec.publish('a', 'One', 'x', 'Dashboard', now=1000.)
        ec.publish('b', 'Two', 'x', 'Dashboard', now=1000.)
        ids = [a['id'] for a in ec.notifications()['alerts']]
        ec.mark_read(notification_id=ids[0])
        time.sleep(.05)
        self.assertEqual(wiped, [])                                                        # one is still unread
        ec.mark_read(ids[0])
        until = time.monotonic()+5
        while not wiped and time.monotonic() < until:
            time.sleep(.01)
        self.assertEqual((wiped, self.d._queue.empty(), ec.notifications()['unread']), ([1], True, 0))

    def test_the_worker_shows_what_was_pushed(self):
        d = D.Desktop(self.root, 8765, send=lambda x: self.sent.append(x) or 'Enabled', supported=True, watch=mock.Mock())
        with mock.patch.multiple(D, FIRST=0, TOGETHER=.05):
            d.start()
            d.push('steady:1', message('Now'), time.time())
            until = time.monotonic()+8
            while not self.sent and time.monotonic() < until:
                time.sleep(.02)
            d.stop()
            d._thread.join(8)
        self.assertIn('Now', self.sent[0][0])
        d.watch.assert_called()


class TokenTest(unittest.TestCase):
    def test_one_message_before_the_end_and_one_after(self):
        from insights.service import InsightsService
        told, token = {}, {}
        me = SimpleNamespace(health=lambda: dict(token=token), event_center=SimpleNamespace(publish=lambda uid, *a: told.setdefault(uid, a)))
        InsightsService.watch_token(me)
        self.assertEqual(told, {})
        token.update(expires_at='2027-01-03T10:36+05:30', expired=False, expires_soon=True)
        InsightsService.watch_token(me)
        InsightsService.watch_token(me)
        token.update(expired=True, expires_soon=False)
        InsightsService.watch_token(me)
        self.assertEqual([a[0] for a in told.values()], ['Dhan token ends soon', 'Dhan token expired'])
        self.assertIn('03 Jan, 10:36', list(told.values())[0][1])


class SwingMessages(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.home, self.told, self.now = Path(tmp.name), {}, datetime(2027, 1, 4, 11, tzinfo=IST)
        book = SimpleNamespace(rows=lambda: {s: dict(industry='X', figures=dict(sales3=15., q_sales=9.)) for s in ('NEWB', 'HELD')}, ask=lambda s: 0, reading=lambda: False, note=None)
        self.broker = mock.Mock()
        self.broker.market_quotes.return_value = {'1': dict(last_price=106., day_high=107., day_open=103.), '2': dict(last_price=99., day_high=104., day_open=104.)}
        self.r = MyRules(self.home, book, lambda: {}, lambda: set(), self.broker, live=lambda now: True, clock=lambda: self.now, tell=lambda uid, *a: self.told.setdefault(uid, a))
        self.save('2027-01-01', 100.)

    def save(self, asof, stop):
        base = dict(listed='2026-12-20', high=105., low=99., depth=9., entry=105., stop=99., now_stop=99., risk_pct=5.7, close=103., rs=90, left=6, target1=111., target2=117., target3=123.)
        rows = [dict(base, symbol='NEWB', id='1', state='WAITING'), dict(base, symbol='HELD', id='2', state='IN TRADE', entry=95., stop=90., now_stop=stop, entry_day='2026-12-28')]
        (self.home/B.FILE).write_text(json.dumps(dict(asof=asof, built='x', plan=B.PLAN, rows=rows)))

    def test_bought_and_stopped_today_are_told_once(self):
        self.r.tick(self.now)
        self.r._looked = -1e9
        self.r.tick(self.now)
        titles = sorted(a[0] for a in self.told.values())
        self.assertEqual(titles, ['HELD: SL of your swing rule hit', 'NEWB broke out of its base'])
        body = next(a[1] for a in self.told.values() if a[0].startswith('NEWB'))
        self.assertIn('entry ₹105.00, SL ₹99.00', body)
        self.assertIn('Watch only', body)

    def test_the_evening_says_where_the_stop_moved(self):
        self.r.live = lambda now: False
        self.r.tick(self.now)
        self.assertEqual(self.told, {})                                                    # the first evening is only written down
        self.save('2027-01-04', 104.5)
        self.r._looked = -1e9
        self.r.tick(self.now)
        self.assertEqual([a[:2] for a in self.told.values()], [('SL moved up on 1 share of your swing rules', 'HELD to ₹104.50.')])


if __name__ == '__main__':
    unittest.main()
