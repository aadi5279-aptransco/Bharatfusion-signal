"""Replacing a file that somebody is just reading (insights/files.py)."""
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

from insights import files


class Swap(unittest.TestCase):
    def test_waits_for_a_short_reader(self):
        with tempfile.TemporaryDirectory() as d:
            old, new = Path(d)/'a.json', Path(d)/'a.tmp'
            old.write_text('old')
            new.write_text('new')
            f = open(old)
            threading.Thread(target=lambda: (time.sleep(.12), f.close())).start()
            files.swap(new, old)
            self.assertEqual(old.read_text(), 'new')

    def test_gives_up_when_it_stays_locked(self):
        with mock.patch.object(files.os, 'replace', side_effect=PermissionError) as r, self.assertRaises(PermissionError):
            files.swap('a', 'b', tries=3, pause=0)
        self.assertEqual(r.call_count, 3)


if __name__ == '__main__':
    unittest.main()
