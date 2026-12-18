"""Local text reading (OCR) of chart pictures. Runs on this PC with RapidOCR (PaddleOCR PP-OCRv4 models in ONNX form,
shipped inside the pip package); nothing is sent anywhere. Loaded once, on first use, and used by one thread at a time.
"""
from __future__ import annotations

import re
import threading

import cv2

ENGINE_NAME = 'RapidOCR (PP-OCRv4, runs on this PC)'
_load_lock = threading.Lock()
_run_lock = threading.Lock()
_engine = None
_error = None


class OcrUnavailable(RuntimeError):
    pass


def engine():
    global _engine, _error
    with _load_lock:
        if _engine is None and _error is None:
            try:
                from rapidocr_onnxruntime import RapidOCR
                _engine = RapidOCR()
            except Exception as exc:                      # missing package, broken install, no model files
                _error = f'{type(exc).__name__}: {exc}'[:300]
    if _engine is None:
        raise OcrUnavailable(f'The OCR engine could not start ({_error}). Run SETUP_CHART_READER.bat again.')
    return _engine


def status():
    try:
        engine()
        return {'ok': True, 'engine': ENGINE_NAME}
    except OcrUnavailable as exc:
        return {'ok': False, 'engine': ENGINE_NAME, 'error': str(exc)}


def read_texts(img_bgr, *, offset=(0, 0), upscale=1.0):
    """All text lines in a picture: [{text, conf, x0, y0, x1, y1, cx, cy}] in the coordinates of the full picture."""
    if img_bgr is None or img_bgr.size == 0:
        return []
    im = img_bgr
    if upscale != 1.0:
        im = cv2.resize(img_bgr, None, fx=upscale, fy=upscale, interpolation=cv2.INTER_CUBIC)
    ocr = engine()
    with _run_lock:
        result, _ = ocr(im, use_cls=False)
    out = []
    for box, text, conf in result or []:
        xs = [p[0] / upscale + offset[0] for p in box]
        ys = [p[1] / upscale + offset[1] for p in box]
        x0, x1, y0, y1 = min(xs), max(xs), min(ys), max(ys)
        out.append({'text': str(text).strip(), 'conf': round(float(conf), 3), 'x0': x0, 'y0': y0, 'x1': x1, 'y1': y1,
                    'cx': (x0 + x1) / 2, 'cy': (y0 + y1) / 2})
    return [t for t in out if t['text']]


def merge(base, extra):
    """Adds texts from a second, closer look; a text box that overlaps one already found replaces it only if surer."""
    out = list(base)
    for t in extra:
        same = [b for b in out if _overlap(b, t) > 0.5]
        if not same:
            out.append(t)
        elif all(t['conf'] > b['conf'] for b in same):
            out = [b for b in out if b not in same] + [t]
    return out


def _overlap(a, b):
    w = min(a['x1'], b['x1']) - max(a['x0'], b['x0'])
    h = min(a['y1'], b['y1']) - max(a['y0'], b['y0'])
    if w <= 0 or h <= 0:
        return 0.0
    small = min((a['x1'] - a['x0']) * (a['y1'] - a['y0']), (b['x1'] - b['x0']) * (b['y1'] - b['y0']))
    return w * h / small if small > 0 else 0.0


# ---------------------------------------------------------------- what a piece of text is

_DIGITISH = re.compile(r'(?<=[\d,.])[Oo]')        # '24,4O0' -> 24,400 ; a leading 'O24,123' (legend open) stays text
_ONEISH = re.compile(r'(?<=[\d,.])[lI|]')
_NUM = re.compile(r'^[-+]?(\d{1,3}(,\d{2,3})+|\d+)(\.\d+)?$')
_TIME = re.compile(r'^(\d{1,2}:\d{2}(:\d{2})?|\d{1,2}(st|nd|rd|th)?|(19|20)\d{2}|'
                   r'(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*\.?(\s*\'?\d{2,4})?|'
                   r'\d{1,2}\s*(jan|feb|mar|apr|may|jun|jul|aug|sep|sept|oct|nov|dec)[a-z]*(\s*\'?\d{2,4})?|'
                   r'(mon|tue|wed|thu|fri|sat|sun)[a-z]*|\d{1,2}[/-]\d{1,2}([/-]\d{2,4})?)$', re.I)


def axis_number(text):
    """'24,400' / '24400.00' / '1,24,400.5' / '−12.5' -> (value, decimals). Suffixes (K, M, %) are not prices: None."""
    s = str(text or '').strip().replace(' ', '').replace(' ', '').replace(' ', '')
    s = s.replace('−', '-').replace('–', '-')
    s = _ONEISH.sub('1', _DIGITISH.sub('0', s))
    if not _NUM.match(s):
        return None
    try:
        value = float(s.replace(',', ''))
    except ValueError:
        return None
    decimals = len(s.split('.', 1)[1]) if '.' in s else 0
    return value, decimals


def alternatives(text):
    """Other values the same label could mean when OCR swaps ',' and '.': '26.500' may be 26,500."""
    s = str(text or '').strip().replace(' ', '')
    out = []
    if re.fullmatch(r'\d{1,3}\.\d{3}', s):
        out.append(float(s.replace('.', '')))
    if re.fullmatch(r'\d{1,3}(\.\d{3})+,\d+', s):          # 24.400,50 (European style)
        out.append(float(s.replace('.', '').replace(',', '.')))
    m = re.fullmatch(r'(\d{1,3}(,\d{2,3})*),(\d{2})', s)  # 24,400,50 where the last comma is a decimal point
    if m:
        out.append(float(m.group(1).replace(',', '') + '.' + m.group(3)))
    return out


def is_time_label(text):
    return bool(_TIME.match(str(text or '').strip()))
