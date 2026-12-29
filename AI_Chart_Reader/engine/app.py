"""The local engine's web service. It only answers this PC, only takes pictures from the browser extension, and has
no broker connection, no login and no order code of any kind. New pictures are read (OCR + vision) in the background."""
from __future__ import annotations

import json
import secrets
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, JSONResponse, Response

from . import config
from .parse import analyse_meta
from .store import Store
from .worker import ReadingWorker

LOCAL_CLIENTS = ('127.0.0.1', '::1')
LOCAL_HOSTS = ('127.0.0.1', 'localhost', '[::1]')
EXTENSION_ORIGINS = ('chrome-extension://', 'extension://')
VIEWER = Path(__file__).with_name('viewer.html')


def _error(message, status):
    return JSONResponse({'ok': False, 'error': message}, status_code=status)


OWN_PAGE_POSTS = ('/api/stop', '/api/calibration', '/api/calibration/clear')


def create_app(root=None, *, store=None, local_clients=LOCAL_CLIENTS, exit_token=None, on_exit=None, worker=True,
               link=None, **store_options):
    """worker: True starts the background picture reader, False reads nothing, or pass a ReadingWorker.
    on_exit: called by the Off switch (/api/stop) and by the setup script (/api/exit)."""
    @asynccontextmanager
    async def lifespan(app):
        yield
        if app.state.worker is not None:
            # The real engine (it has an Off switch) ends the process itself: waiting 5 s here kept it open after Off.
            app.state.worker.stop(timeout=0.5 if on_exit else 5.0)

    app = FastAPI(title=config.APP_NAME, version=config.VERSION, docs_url=None, redoc_url=None, openapi_url=None,
                  lifespan=lifespan)
    app.state.store = store or Store(root, **store_options)
    app.state.link = link
    app.state.worker = ReadingWorker(app.state.store, link=link) if worker is True else (worker or None)

    @app.middleware('http')
    async def guard(request: Request, call_next):
        client = request.client.host if request.client else ''
        if client not in local_clients:
            return _error('This engine only answers this PC.', 403)
        host = (request.headers.get('host') or '').lower()
        host = host.rsplit(':', 1)[0] if not host.endswith(']') else host
        if host not in LOCAL_HOSTS:                       # Stops other web sites reaching it through DNS tricks.
            return _error('Unknown host name.', 403)
        if request.method not in ('GET', 'HEAD', 'POST'):
            return _error('Not allowed.', 405)
        if request.method == 'POST':
            if request.headers.get('x-chart-reader') != '1':
                return _error('Only the AI Chart Reader extension may send to this engine.', 403)
            origin = request.headers.get('origin')
            own_page = origin == f"http://{request.headers.get('host', '')}" and request.url.path in OWN_PAGE_POSTS
            if origin and not origin.startswith(EXTENSION_ORIGINS) and not own_page:
                return _error('Web pages may not send to this engine.', 403)
            length = request.headers.get('content-length')
            if not length or not length.isdigit():
                return _error('Send the length of the request.', 411)
            limit = config.MAX_IMAGE_BYTES + config.MAX_META_BYTES + 4096 if request.url.path == '/api/capture' \
                else config.MAX_JSON_BYTES
            if int(length) > limit:
                return _error('Request too large.', 413)
        response = await call_next(request)
        response.headers['X-Content-Type-Options'] = 'nosniff'
        response.headers['Cache-Control'] = 'no-store'
        return response

    @app.get('/api/ping')
    def ping():
        return {'ok': True, 'app': config.APP_NAME, 'version': config.VERSION, 'phase': config.PHASE,
                'port': config.PORT, 'read_only': True, 'reads_pictures': app.state.worker is not None,
                'can_stop': on_exit is not None}

    @app.post('/api/capture')
    async def capture(request: Request):
        try:
            form = await request.form(max_files=1, max_fields=2)
        except Exception:
            return _error('Send the chart as a form with "meta" and "image".', 400)
        try:
            meta_text, image = form.get('meta'), form.get('image')
            if not isinstance(meta_text, str) or len(meta_text) > config.MAX_META_BYTES:
                return _error('Missing or oversized "meta".', 400)
            try:
                meta = json.loads(meta_text)
            except ValueError:
                return _error('"meta" is not JSON.', 400)
            if not isinstance(meta, dict) or image is None or not hasattr(image, 'read'):
                return _error('Missing chart picture.', 400)
            data = await image.read(config.MAX_IMAGE_BYTES + 1)
        finally:
            await form.close()
        if len(data) > config.MAX_IMAGE_BYTES:
            return _error('Chart picture too large.', 413)
        parsed = analyse_meta(meta)
        try:
            saved = await run_in_threadpool(app.state.store.save, data, meta, parsed)
        except ValueError as exc:
            return _error(str(exc), 400)
        queued = app.state.worker is not None and not saved['duplicate']
        if queued:
            app.state.worker.submit(saved['frame_id'], saved['chart_key'], data, parsed, meta)
        return {'ok': True, **saved, 'parsed': parsed, 'reading_queued': queued}

    async def _json(request):
        try:
            body = await request.json()
        except Exception:
            return None
        return body if isinstance(body, dict) else None

    @app.post('/api/parse')
    async def parse(request: Request):
        meta = await _json(request)
        if meta is None:
            return _error('Send the page reading as JSON.', 400)
        return {'ok': True, 'parsed': analyse_meta(meta)}

    @app.post('/api/heartbeat')
    async def heartbeat(request: Request):
        body = await _json(request)
        if body is None:
            return _error('Send the tab state as JSON.', 400)
        try:
            return {'ok': True, **await run_in_threadpool(app.state.store.heartbeat, body)}
        except ValueError as exc:
            return _error(str(exc), 400)

    @app.get('/api/status')
    def status():
        return {'ok': True, 'app': config.APP_NAME, 'version': config.VERSION, 'phase': config.PHASE,
                'reader': app.state.worker.state() if app.state.worker is not None else None,
                'can_stop': on_exit is not None, **app.state.store.status()}

    @app.get('/api/frames')
    def frames(limit: int = 50, chart_key: str | None = None):
        return {'ok': True, 'frames': app.state.store.frames(limit, chart_key)}

    @app.get('/api/frames/{frame_id}')
    def frame(frame_id: int):
        row = app.state.store.frame(frame_id)
        return {'ok': True, 'frame': row} if row else _error('No such frame.', 404)

    @app.get('/api/frames/{frame_id}/image')
    def frame_image(frame_id: int):
        got = app.state.store.image(frame_id)
        if got is None:
            return _error('This picture was not kept: only the newest picture and the history are saved.', 404)
        return Response(got[0], media_type=got[1])

    @app.get('/api/frames/{frame_id}/reading')
    def frame_reading(frame_id: int):
        got = app.state.store.reading(frame_id)
        return {'ok': True, 'reading': got} if got else _error('This picture has not been read (yet).', 404)

    @app.get('/api/readings/latest')
    def latest_reading(chart_key: str, short: bool = False):
        got = app.state.store.latest_reading(chart_key[:120])
        if not got:
            return _error('No reading for this chart yet.', 404)
        return {'ok': True, 'reading': app.state.store.summary(got) if short else got}

    @app.get('/api/overlay')
    def overlay(chart_key: str):
        # What the extension draws over the broker's chart: the newest reading of this chart as shapes in picture pixels.
        got = app.state.store.latest_reading(chart_key[:120])
        if not got:
            return {'ok': True, 'status': 'NOTHING TO DRAW', 'reason': 'No reading for this chart yet.', 'shapes': [], 'counts': {}}
        from . import overlay as OV
        return dict(OV.payload(got), same_frames=app.state.store.same_picture(got.get('frame_id')))

    @app.get('/api/calibration')
    def get_calibration(chart_key: str):
        rec = app.state.store.calibration(chart_key[:120])
        return {'ok': True, 'calibration': {k: v for k, v in rec.items() if k != 'signature'} if rec else None,
                'link': app.state.link.state() if app.state.link is not None else {'enabled': False}}

    @app.post('/api/calibration')
    async def set_calibration(request: Request):
        # Two prices you read off the chart's scale, for a chart whose labels OCR cannot read. Saved for this chart
        # only, and used only while the price scale strip looks the same (not scrolled or zoomed).
        body = await _json(request)
        if body is None or not isinstance(body.get('chart_key'), str):
            return _error('Send chart_key, frame_id and two points as JSON.', 400)
        key = body['chart_key'][:120]
        try:
            frame_id = int(body.get('frame_id'))
        except (TypeError, ValueError):
            return _error('frame_id must be a number.', 400)
        got = app.state.store.image(frame_id)
        frame = app.state.store.frame(frame_id)
        if got is None or frame is None or frame.get('chart_key') != key:
            return _error('That picture of this chart is not kept any more: capture again and calibrate on the newest one.', 404)
        import cv2
        import numpy as np
        from .coords import calibration_record
        bgr = cv2.imdecode(np.frombuffer(got[0], np.uint8), cv2.IMREAD_COLOR)
        if bgr is None:
            return _error('The picture could not be opened.', 400)
        try:
            rec = calibration_record(body.get('points'), cv2.cvtColor(bgr, cv2.COLOR_BGR2RGB), kind=body.get('kind', 'linear'),
                                     side=body.get('side', 'right'), frame_id=frame_id)
        except ValueError as exc:
            return _error(str(exc), 400)
        await run_in_threadpool(app.state.store.save_calibration, key, rec)
        if app.state.worker is not None:          # read the same picture again with the new scale
            app.state.worker.submit(frame_id, key, got[0], frame.get('parsed') or {}, {})
        return {'ok': True, 'calibration': {k: v for k, v in rec.items() if k != 'signature'},
                'note': 'Saved. It is used when the scale labels cannot be read, while the scale is not scrolled or zoomed.'}

    @app.post('/api/calibration/clear')
    async def clear_calibration(request: Request):
        body = await _json(request)
        if body is None or not isinstance(body.get('chart_key'), str):
            return _error('Send chart_key as JSON.', 400)
        return {'ok': True, 'cleared': await run_in_threadpool(app.state.store.clear_calibration, body['chart_key'][:120])}

    @app.post('/api/stop')
    def stop_engine():
        # The Off switch in the extension popup and on the captures page. Saved pictures stay on disk.
        if not on_exit:
            return _error('This engine was started without an Off switch.', 409)
        on_exit()
        return {'ok': True, 'status': 'stopping', 'note': 'The engine is stopping. Saved pictures are kept.'}

    @app.post('/api/exit')
    def exit_engine(request: Request):
        # Used by SETUP_CHART_READER.bat to close a running engine before it updates the folder. The token is in a
        # file only this PC's user can read; web pages cannot send the custom header in the first place.
        given = request.headers.get('x-exit-token', '')
        if not exit_token or not on_exit or not secrets.compare_digest(given, exit_token):
            return _error('Wrong exit token.', 403)
        on_exit()
        return {'ok': True, 'status': 'closing'}

    @app.get('/', response_class=HTMLResponse)
    def viewer():
        return HTMLResponse(VIEWER.read_text(encoding='utf-8'),
                            headers={'Content-Security-Policy': "default-src 'self'; img-src 'self'; "
                                                                "style-src 'unsafe-inline'; script-src 'unsafe-inline'"})

    return app
