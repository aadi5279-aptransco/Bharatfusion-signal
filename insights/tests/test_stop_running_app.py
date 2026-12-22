"""Setup closes a running copy of the app through its own Exit control before it updates the folder."""
import io
import json
import unittest
from pathlib import Path

from tools.stop_running_app import stop

ROOT = Path(__file__).resolve().parents[2]


class Reply(io.BytesIO):
    def __enter__(self):
        return self

    def __exit__(self, *a):
        return False


class StopRunningAppTests(unittest.TestCase):
    def test_nothing_running_is_left_alone(self):
        asked = []
        self.assertEqual(stop(8765, opener=lambda *a, **k: asked.append(a), is_listening=lambda p: False), 'none')
        self.assertEqual(asked, [])

    def test_running_app_is_asked_to_exit_with_its_token(self):
        asked, up = [], [True, True, False]

        def opener(req, timeout):
            asked.append((req.full_url, req.get_method(), req.get_header('X-app-control')))
            return Reply(json.dumps(dict(can_exit=True, token='t0k')).encode() if req.full_url.endswith('/control') else b'{}')
        got = stop(8765, opener=opener, is_listening=lambda p: up.pop(0) if up else False, sleep=lambda s: None)
        self.assertEqual(got, 'stopped')
        self.assertEqual(asked[0], ('http://127.0.0.1:8765/api/v1/app/control', 'GET', None))
        self.assertEqual(asked[1], ('http://127.0.0.1:8765/api/v1/app/exit', 'POST', 't0k'))

    def test_a_copy_that_will_not_stop_is_reported(self):
        def opener(req, timeout):
            raise OSError('old copy without the Exit control')
        self.assertEqual(stop(8765, wait=.05, opener=opener, is_listening=lambda p: True, sleep=lambda s: None), 'running')

    def test_setup_script_closes_the_app_first_and_checks_the_new_tab(self):
        bat = (ROOT/'SETUP_ON_THIS_PC.bat').read_bytes()
        self.assertEqual(bat.count(b'\r\n'), bat.count(b'\n'))                         # Windows line endings for cmd.exe.
        text = bat.decode('ascii')
        self.assertLess(text.index('stop_running_app.py'), text.index('venv --clear'))
        self.assertIn('insights.tests.test_technical', text)
        self.assertIn('point_env_here.py', text)
        self.assertIn('web_is_current.py', text)


if __name__ == '__main__':
    unittest.main()
