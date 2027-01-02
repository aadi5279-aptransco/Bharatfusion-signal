"""Reads chart pictures in the background, one at a time, newest first per chart: when a newer picture of a chart
arrives while an older one still waits, the older one is skipped (a reading is about the chart as it is now)."""
from __future__ import annotations

import threading
from collections import OrderedDict


def _default_reader():
    from .vision.reader import read_picture
    return read_picture


class ReadingWorker:
    def __init__(self, store, read=None, link=None):
        self.store = store
        self.read = read or _default_reader()
        self.link = link                             # engine/link.AppLink, or None: no dates, no period levels
        self.cv = threading.Condition()
        self.pending = OrderedDict()
        self.busy = None
        self.stopping = False
        self.done = 0
        self.skipped = 0
        self.last_error = None
        self.thread = threading.Thread(target=self._run, name='chart-picture-reader', daemon=True)
        self.thread.start()

    def submit(self, frame_id, chart_key, data, parsed, meta):
        with self.cv:
            if chart_key in self.pending:
                self.pending.pop(chart_key)
                self.skipped += 1
            self.pending[chart_key] = (frame_id, data, parsed, meta)
            self.cv.notify_all()

    def _run(self):
        while True:
            with self.cv:
                while not self.pending and not self.stopping:
                    self.cv.wait()
                if self.stopping:
                    return
                key, (frame_id, data, parsed, meta) = self.pending.popitem(last=False)
                self.busy = key
            try:
                cal = self.store.calibration(key) if hasattr(self.store, 'calibration') else None
                reading = self.read(data, parsed, dict(meta or {}, _calibration=cal) if cal else meta)
            except Exception as exc:                 # one bad picture must not stop the reader
                reading = {'status': 'DATA INSUFFICIENT', 'confidence': 0,
                           'reason': f'Reading failed: {type(exc).__name__}: {exc}'[:300]}
            if self.link is not None and reading.get('status') != 'DATA INSUFFICIENT':
                try:
                    from .enrich import link_reading
                    link_reading(reading, parsed, self.link)
                except Exception as exc:             # the picture reading stands without the app
                    reading.setdefault('warnings', []).append(
                        f'Linking to the BharatSignal app failed ({type(exc).__name__}); no dates or period levels.')
            try:
                self.store.save_reading(frame_id, key, reading)
            except Exception as exc:
                self.last_error = f'{type(exc).__name__}: {exc}'[:300]
            with self.cv:
                self.busy = None
                self.done += 1
                self.cv.notify_all()

    def wait_idle(self, timeout=60.0):
        with self.cv:
            return self.cv.wait_for(lambda: not self.pending and self.busy is None, timeout)

    def stop(self, timeout=5.0):
        with self.cv:
            self.stopping = True
            self.pending.clear()
            self.cv.notify_all()
        self.thread.join(timeout)

    def state(self):
        with self.cv:
            return {'waiting': len(self.pending), 'reading_now': self.busy is not None, 'done': self.done,
                    'skipped_for_newer': self.skipped, 'last_error': self.last_error}
