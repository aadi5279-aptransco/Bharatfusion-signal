"""The local engine's web service. It only answers this PC, only takes pictures from the browser extension, and has
no broker connection, no login and no order code of any kind."""
from __future__ import annotations

import json
import secrets
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.responses import HTMLResponse, JSONResponse, Response

from . import config
from .parse import analyse_meta
from .store import Store

LOCAL_CLIENTS = ('127.0.0.1', '::1')
LOCAL_HOSTS = ('127.0.0.1', 'localhost', '[::1]')
EXTENSION_ORIGINS = ('chrome-extension://', 'extension://')
VIEWER = Path(__file__).with_name('viewer.html')


def _error(message, status):
    return JSONResponse({'ok': False, 'error': message}, status_code=status)


def create_app(root=None, *, store=None, local_clients=LOCAL_CLIENTS, exit_token=None, on_exit=None, **store_options):
    app = FastAPI(title=config.APP_NAME, version=config.VERSION, docs_url=None, redoc_url=None, openapi_url=None)
    app.state.store = store or Store(root, **store_options)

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
            if origin and not origin.startswith(EXTENSION_ORIGINS):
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
                'port': config.PORT, 'read_only': True}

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
        return {'ok': True, **saved, 'parsed': parsed}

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
                **app.state.store.status()}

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
