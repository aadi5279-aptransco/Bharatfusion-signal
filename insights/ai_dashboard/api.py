"""Routes for the optional AI Dash board section of the existing Flask app."""
import math
import threading

import numpy as np
from pathlib import Path

from flask import Blueprint, jsonify, request

from insights.config import ROOT
from . import analysis, market
from .service import Dashboard


def json_values(value):
    if isinstance(value, dict):
        return {k: json_values(v) for k, v in value.items()}
    if isinstance(value, list):
        return [json_values(x) for x in value]
    if isinstance(value, (float, np.floating)):
        return float(value) if math.isfinite(value) else None
    if isinstance(value, np.generic):
        return value.item()
    return value


def register(app, service, local_request):
    bp = Blueprint("ai_dashboard", __name__, url_prefix="/api/v1/market-insights/ai-dashboard")
    lock = threading.Lock()

    def board():
        with lock:
            if "ai_dashboard" not in app.extensions:
                home = getattr(service, "root", None)
                instance = Dashboard(home if isinstance(home, (Path, str)) else ROOT)
                app.extensions["ai_dashboard"] = instance
                service.ai_dashboard = instance
            return app.extensions["ai_dashboard"]

    @bp.before_request
    def local_only():
        if not local_request():
            return jsonify(error="Open AI Dash board in the local BharatSignal application."), 403

    @bp.after_request
    def no_store(response):
        response.headers["Cache-Control"] = "no-store"
        return response

    @bp.errorhandler(ValueError)
    def invalid(exc):
        return jsonify(error=str(exc)), 400

    @bp.errorhandler(market.SourceError)
    def unavailable(exc):
        return jsonify(status="Source unavailable", error=str(exc)), 503

    @bp.get("/indices")
    def indices():
        return jsonify(board().index_tiles())

    @bp.get("/smart-money")
    def tape():
        return jsonify(board().tape())

    @bp.get("/sectors")
    def sectors():
        return jsonify(board().sectors())

    @bp.get("/sector")
    def sector():
        return jsonify(board().sector(request.args.get("index")))

    @bp.get("/chart")
    def chart():
        return jsonify(json_values(board().chart(request.args.get("symbol", "NIFTY"), request.args.get("tf", "5m"),
                                     request.args.get("strategy", analysis.VCP), request.args.get("exit", analysis.DEFAULT_EXIT))))

    @bp.get("/research")
    def research():
        return jsonify(board().research(request.args.get("symbol")))

    @bp.get("/lab")
    def status():
        return jsonify(board().lab.status())

    @bp.post("/lab")
    def start():
        body = request.get_json(silent=True)
        if not isinstance(body, dict) or set(body) != {"scope", "symbol", "exit"} or not all(isinstance(v, str) for v in body.values()):
            raise ValueError("Provide a scope, stock symbol and exit rule")
        if not board().lab.start(body["scope"], body["symbol"], body["exit"]):
            return jsonify(error="A Swing Lab study is already running"), 409
        return jsonify(state="Running"), 202

    @bp.post("/lab/cancel")
    def cancel():
        board().lab.cancel.set()
        return jsonify(status="Cancellation requested")

    app.register_blueprint(bp)
