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
        d = Path(t.name)/'BharatSignal_Fusion_Insights'                          # The app folder; its parent stands for D:\.
        d.mkdir()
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

    # The saved data folder: pasted next to the app folder, it is used without editing .env by hand.
    def test_data_folder_next_to_the_app_folder_is_used(self):
        d = self.folder(b'DHAN_CLIENT_ID=1\r\n# Optional separate research-data storage directory\r\n# BHARATSIGNAL_INSIGHTS_HOME=\r\n')
        (d.parent/'.bharatsignal-insights').mkdir()
        notes = point_here(d, home=d.parent/'nobody')
        lines = (d/'.env').read_bytes().decode().split('\r\n')
        self.assertEqual(lines[2], f'BHARATSIGNAL_INSIGHTS_HOME={d.resolve().parent/".bharatsignal-insights"}')
        self.assertEqual(lines[:2] + lines[3:], ['DHAN_CLIENT_ID=1', '# Optional separate research-data storage directory', ''])
        self.assertIn(f'Saved data folder now set to {d.resolve().parent/".bharatsignal-insights"}', notes)

    def test_data_line_is_added_when_the_env_has_none(self):
        d = self.folder(b'DHAN_CLIENT_ID=1\n')
        (d.parent/'.bharatsignal-insights').mkdir()
        point_here(d, home=d.parent/'nobody')
        self.assertEqual((d/'.env').read_text('utf-8'),
                         f'DHAN_CLIENT_ID=1\nBHARATSIGNAL_INSIGHTS_HOME={d.resolve().parent/".bharatsignal-insights"}\n')

    def test_a_data_folder_that_exists_is_kept_and_a_missing_one_is_reported(self):
        d = self.folder()
        kept = f'BHARATSIGNAL_INSIGHTS_HOME={d}\n'
        (d/'.env').write_text(kept, 'utf-8')
        point_here(d, home=d.parent/'nobody')
        self.assertEqual((d/'.env').read_text('utf-8'), kept)
        gone = f'BHARATSIGNAL_INSIGHTS_HOME={OLD}\n'
        (d/'.env').write_text(gone, 'utf-8')
        notes = point_here(d, home=d.parent/'nobody')
        self.assertEqual((d/'.env').read_text('utf-8'), gone)
        self.assertTrue(any(n.startswith('Saved data folder NOT FOUND') for n in notes))

    def test_without_a_data_folder_beside_it_the_usual_place_is_named(self):
        d = self.folder(b'BHARATSIGNAL_INSIGHTS_HOME=\n')
        home = d.parent/'user'
        (home/'.bharatsignal-insights').mkdir(parents=True)
        notes = point_here(d, home=home)
        self.assertEqual((d/'.env').read_text('utf-8'), '# BHARATSIGNAL_INSIGHTS_HOME=\n')   # Empty would mean the current folder.
        self.assertIn(f'Saved data folder: {home/".bharatsignal-insights"}', notes)

    def test_empty_calendar_lines_without_the_files_are_reported(self):
        d = self.folder(files=())                                            # As after a download from GitHub.
        notes = point_here(d, home=d.parent/'nobody')
        self.assertIn(f'INSIGHTS_HOLIDAY_FILE is EMPTY: copy insights_holidays.json from the old PC into {d.resolve()}, then run this setup again.', notes)
        self.assertTrue(any(n.startswith('INSIGHTS_SECTOR_MAP_FILE is EMPTY') for n in notes))
        self.assertFalse(any(n.startswith('INSIGHTS_LICENSED_DELIVERY_FILE') for n in notes))   # Optional, so not reported.


class WebIsCurrentTests(unittest.TestCase):
    def test_built_page_must_be_newer_than_its_sources(self):
        import os
        from tools.web_is_current import current
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            (root/'web'/'src').mkdir(parents=True)
            (root/'web'/'src'/'main.js').write_text('x', 'utf-8')
            self.assertFalse(current(root))                                  # Not built: a GitHub download.
            (root/'web'/'dist').mkdir()
            (root/'web'/'dist'/'index.html').write_text('x', 'utf-8')
            os.utime(root/'web'/'src'/'main.js', (1_000, 1_000))
            os.utime(root/'web'/'dist'/'index.html', (2_000, 2_000))
            self.assertTrue(current(root))                                   # Copied with the folder: kept.
            os.utime(root/'web'/'src'/'main.js', (3_000, 3_000))
            self.assertFalse(current(root))                                  # Sources changed by an update: rebuild.


if __name__ == '__main__':
    unittest.main()
