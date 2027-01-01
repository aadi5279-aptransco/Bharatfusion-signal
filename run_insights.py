"""Local Flask/React entry point. Leaves the existing Tkinter app.py untouched."""
from __future__ import annotations
from pathlib import Path
import os


def _load_env():
    try:
        from dotenv import load_dotenv
        load_dotenv(Path(__file__).parent/'.env',override=False)
    except ImportError:pass


def main():
    _load_env()
    from insights.config import API_BIND,API_PORT
    from insights.api import create_app
    app=create_app()
    if os.getenv('INSIGHTS_QUIET'):                  # started by START.bat: app.log keeps warnings, not every page request
        import logging;logging.getLogger('werkzeug').setLevel(logging.WARNING)
    serve(app,API_BIND,API_PORT)


def serve(app,host,port):
    from werkzeug.serving import make_server
    server=make_server(host,port,app,threaded=True)
    service=app.extensions['insights_service'];ready=app.extensions.get('ready')
    app.extensions['shutdown_server']=server.shutdown
    try:
        service.start()
        if ready:ready.start()                           # the lists of every tab, before it is opened (insights/ready.py)
        print(f'BharatSignal Market Insights: http://{host}:{port}  [READ-ONLY]')
        server.serve_forever()
    finally:
        if ready:ready.stop()
        try:service.stop()
        finally:server.server_close()

if __name__=='__main__':main()

