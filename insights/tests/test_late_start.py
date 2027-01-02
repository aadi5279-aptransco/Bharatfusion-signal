"""The page comes first: the jobs that work through hundreds of shares start a little after the app (service.start)."""
import re
import threading
import time
import unittest
from pathlib import Path
from types import SimpleNamespace

from insights import service as S


class LateStart(unittest.TestCase):
    def test_three_heavy_jobs_wait_and_a_stop_before_that_starts_none(self):
        text = Path(S.__file__).read_text('utf-8')
        body = text[text.index('    def start(self):'):text.index('    def stop(self)')]
        late = body[body.index('def later():'):body.index("name='LateStarts'")]
        for part in ('positional_scanner', 'gap_finder', 'triple_ema'):
            self.assertIn('self.'+part, late)
            self.assertIsNone(re.search(rf'self\.{part}\.start\(\)', body))
        code = '\n'.join(x[8:] if x.startswith('        ') else x for x in late.splitlines()[:-1])
        for stopped in (False, True):
            started = []
            part = lambda n: SimpleNamespace(start=lambda: started.append(n))
            me = SimpleNamespace(_stop=threading.Event(), positional_scanner=part('p'), gap_finder=part('g'), triple_ema=part('t'))
            if stopped:
                me._stop.set()
            space = dict(self=me, LATE_START=.05)
            exec(code, space)
            t = time.monotonic()
            space['later']()
            self.assertEqual(started, [] if stopped else ['p', 'g', 't'])
            self.assertTrue(stopped or time.monotonic()-t >= .04)


if __name__ == '__main__':
    unittest.main()
