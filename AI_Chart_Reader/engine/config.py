"""Settings of the local engine. It listens on this PC only (127.0.0.1) and keeps its files in the data folder."""
from __future__ import annotations

import os
from datetime import timedelta, timezone
from pathlib import Path

VERSION = '0.10.0'
PHASE = 5
APP_NAME = 'AI Chart Reader'

HOME = Path(__file__).resolve().parent.parent
DATA = Path(os.getenv('CHART_READER_DATA', str(HOME / 'data')))

HOST = '127.0.0.1'          # Fixed: the engine is never reachable from other computers on the network.
PORT = int(os.getenv('CHART_READER_PORT', '8777'))

IST = timezone(timedelta(hours=5, minutes=30), 'IST')   # India has no daylight saving, so a fixed offset is exact.

KEEP_DAYS = max(1, int(os.getenv('CHART_READER_KEEP_DAYS', '7')))      # Saved chart pictures older than this are deleted.
MAX_STORE_MB = max(50, int(os.getenv('CHART_READER_MAX_MB', '1500')))  # And the oldest go first above this size.
ARCHIVE_EVERY_S = 60        # A chart that keeps ticking is saved to history at most once a minute (plus every big change).

MAX_IMAGE_BYTES = 8_000_000
MAX_META_BYTES = 64_000
MAX_JSON_BYTES = 70_000

OPENING_MINUTES = int(os.getenv('CHART_READER_OPENING', '15')) if os.getenv('CHART_READER_OPENING', '15') in ('5', '15', '30', '60') else 15
