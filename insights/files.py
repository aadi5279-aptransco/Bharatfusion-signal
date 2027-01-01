"""Replace a file while the app runs."""
from __future__ import annotations

import os
import time


def swap(tmp, path, tries=8, pause=.05):
    """os.replace, tried again for a moment: Windows refuses it while the page or a virus scanner is just reading the old file (seen live on 1 January 2027:
    one round of the breakout and retest signals was put off by it)."""
    for left in range(tries-1, -1, -1):
        try:
            return os.replace(tmp, path)
        except PermissionError:
            if not left:
                raise
            time.sleep(pause)
