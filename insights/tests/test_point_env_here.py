"""The copied-folder helper repoints only the file lines of .env and never shows the Dhan values."""
import contextlib
import io
import tempfile
import unittest
from pathlib import Path

from tools.point_env_here import main, point_here

OLD = 'Q:\\no_such_old_pc\\BharatSignal_Fusion_Insights'          # A folder that exists on no PC.
SECRET = 'not-a-real-token-1234'


class PointEnvHereTests(unittest.TestCase):
    def folder(self, env=None, files=('insights_holidays.json', 'insights_sector_map.json')):
        t = tempfile.TemporaryDirectory()
        self.addCleanup(t.cleanup)
        d = Path(t.name)
        for name in files:
            (d/name).write_text('{}', 'utf-8')
        (d/'.env.example').write_text('ENABLE_ORDER_PLACEMENT=false\nDHAN_CLIENT_ID=\nDHAN_ACCESS_TOKEN=\n'
                                      'INSIGHTS_HOLIDAY_FILE=\nINSIGHTS_SECTOR_MAP_FILE=\nINSIGHTS_LICENSED_DELIVERY_FILE=\n', 'utf-8')
        if env is not None:
            (d/'.env').write_bytes(env)
        return d

    def test_old_folder_paths_point_here_and_nothing_else_changes(self):
        lines = ['# settings', 'ENABLE_ORDER_PLACEMENT=false', 'DHAN_CLIENT_ID=1000', f'DHAN_ACCESS_TOKEN={SECRET}',
                 f'INSIGHTS_HOLIDAY_FILE={OLD}\\insights_holidays.json', f'INSIGHTS_SECTOR_MAP_FILE={OLD}\\insights_sector_map.json',
                 'INSIGHTS_LICENSED_DELIVERY_FILE=', 'INSIGHTS_PORT=8765', '']
        d = self.folder('\r\n'.join(lines).encode())
        notes = point_here(d)
        after = (d/'.env').read_bytes().decode().split('\r\n')                     # Windows line endings are kept.
        self.assertEqual(after[4], f'INSIGHTS_HOLIDAY_FILE={d.resolve()/"insights_holidays.json"}')
        self.assertEqual(after[5], f'INSIGHTS_SECTOR_MAP_FILE={d.resolve()/"insights_sector_map.json"}')
        self.assertEqual(after[:4] + after[6:], lines[:4] + lines[6:])
        self.assertNotIn(SECRET, '\n'.join(notes))
        self.assertIn('DHAN_ACCESS_TOKEN is filled.', notes)

    def test_paths_that_exist_are_kept(self):
        d = self.folder()
        line = f'INSIGHTS_HOLIDAY_FILE={d.resolve()/"insights_holidays.json"}\n'
        (d/'.env').write_text(line, 'utf-8')
        point_here(d)
        self.assertEqual((d/'.env').read_text('utf-8'), line)

    def test_missing_env_is_made_from_the_example_and_empty_dhan_is_reported(self):
        d = self.folder()
        notes = point_here(d)
        text = (d/'.env').read_text('utf-8')
        self.assertIn(f'INSIGHTS_HOLIDAY_FILE={d.resolve()/"insights_holidays.json"}', text)
        self.assertIn('INSIGHTS_LICENSED_DELIVERY_FILE=\n', text)                  # An empty optional file stays empty.
        self.assertIn('DHAN_ACCESS_TOKEN is EMPTY: open .env with Notepad and fill it.', notes)

    def test_a_file_that_is_not_here_is_reported_and_left_alone(self):
        d = self.folder(files=())
        line = f'INSIGHTS_SECTOR_MAP_FILE={OLD}\\insights_sector_map.json\n'
        (d/'.env').write_text(line, 'utf-8')
        notes = point_here(d)
        self.assertEqual((d/'.env').read_text('utf-8'), line)
        self.assertTrue(any(n.startswith('INSIGHTS_SECTOR_MAP_FILE NOT FOUND') for n in notes))

    def test_a_byte_order_mark_is_dropped_and_the_secret_is_never_printed(self):
        d = self.folder(b'\xef\xbb\xbfDHAN_ACCESS_TOKEN=' + SECRET.encode() + b'\n')
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            self.assertEqual(main(['x', str(d)]), 0)
        self.assertEqual((d/'.env').read_bytes(), b'DHAN_ACCESS_TOKEN=' + SECRET.encode() + b'\n')
        self.assertNotIn(SECRET, out.getvalue())


if __name__ == '__main__':
    unittest.main()
