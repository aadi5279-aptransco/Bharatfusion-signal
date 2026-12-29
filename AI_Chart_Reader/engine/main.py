"""Start the AI Chart Reader engine on this PC: python -m engine.main"""
from __future__ import annotations

import os
import secrets
import socket
import sys


NOT_SET_UP = 3          # exit code when a Python package is missing


def port_in_use(host, port):
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.settimeout(0.5)
        return s.connect_ex((host, port)) == 0


def main():
    from . import config
    if port_in_use(config.HOST, config.PORT):
        print(f'Port {config.PORT} is already in use. The engine may already be running: open '
              f'http://{config.HOST}:{config.PORT}/ to check. To use another port set CHART_READER_PORT.')
        return 1
    if sys.stdout is None or sys.stderr is None:       # started hidden by the On switch: keep a log instead
        log = open(config.DATA / 'engine.log', 'a', encoding='utf-8', buffering=1) if config.DATA.is_dir() else None
        if log is None:
            config.DATA.mkdir(parents=True, exist_ok=True)
            log = open(config.DATA / 'engine.log', 'a', encoding='utf-8', buffering=1)
        sys.stdout = sys.stderr = log
    try:
        import uvicorn
        from .app import create_app
        from .store import Store
    except ImportError as exc:                         # the setup did not finish: say so instead of a traceback
        print(f'The engine cannot start: {exc}.\nThe setup is not finished on this PC, a Python package is missing or damaged. '
              'Double-click SETUP_CHART_READER.bat, wait for SETUP COMPLETE, then start the engine again.')
        return NOT_SET_UP
    store = Store()
    store.prune()
    token = secrets.token_urlsafe(32)
    token_file = store.root / 'engine.token'
    token_file.write_text(token, encoding='ascii')
    server = None

    def stop():
        if server is not None:
            server.should_exit = True

    from .link import AppLink
    link = AppLink()
    app = create_app(store=store, exit_token=token, on_exit=stop, link=link)
    server = uvicorn.Server(uvicorn.Config(app, host=config.HOST, port=config.PORT, log_level='warning', access_log=False))
    print(f'{config.APP_NAME} engine {config.VERSION} (Phase {config.PHASE}) on http://{config.HOST}:{config.PORT}/')
    print(f'Chart pictures are kept in {store.root} for {store.keep_days} days.')
    print(f'Candle dates and period levels: ' + (f'from the BharatSignal app at {link.url} when it is running.' if link.enabled
                                                else link.why_off))
    print('No broker login, no account data and no orders. Close this window, or press Engine Off in the extension, '
          'to stop the engine.')
    try:
        server.run()
    finally:
        if app.state.worker is not None:
            app.state.worker.stop(timeout=0.5)
        try:
            token_file.unlink()
        except OSError:
            pass
    if app.state.worker is not None and app.state.worker.thread.is_alive():
        # Off means off now. The picture reader was inside one reading (7 s or more on a full-screen chart) and waiting
        # for it kept the engine open after Engine Off. The picture is saved; only that one reading is left undone.
        print('Engine off. The picture that was being read is saved but not read.')
        sys.stdout.flush()
        os._exit(0)
    return 0


if __name__ == '__main__':
    sys.exit(main())
