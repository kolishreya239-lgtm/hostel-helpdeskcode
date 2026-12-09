"""Public landing page, anonymized impact metrics, SSE live stream, and authorized uploads."""

from __future__ import annotations

import queue
from pathlib import Path
from urllib.parse import urlparse

from flask import (
    Blueprint,
    Response,
    abort,
    current_app,
    g,
    jsonify,
    render_template,
    send_from_directory,
    stream_with_context,
)

from app.events import broker
from app.models import MaintenanceRequest, db
from app.security import login_required
from app.sla import SLA_THRESHOLDS_HOURS, compute_metrics

main_bp = Blueprint("main", __name__)


def is_safe_next_url(target: str | None) -> bool:
    """Prevent open redirects on login next parameter."""
    if not target:
        return False
    parsed = urlparse(target)
    return parsed.scheme == "" and parsed.netloc == "" and target.startswith("/")


@main_bp.route("/")
def index():
    """Public overview showing anonymized impact metrics without private student data."""
    all_requests = MaintenanceRequest.query.all()
    metrics = compute_metrics(all_requests)
    live_only = [r for r in all_requests if not r.is_demo]
    live_metrics = compute_metrics(live_only) if live_only else None

    return render_template(
        "index.html",
        metrics=metrics,
        live_metrics=live_metrics,
        sla_rules=SLA_THRESHOLDS_HOURS,
    )


@main_bp.route("/health")
def health():
    """Diagnostic health endpoint reporting configuration status without leaking secrets."""
    configured = current_app.config.get("BACKEND_CONFIGURED", False)
    missing = current_app.config.get("MISSING_ENV_VARS", [])
    db_ok = False
    if configured:
        try:
            db.session.execute(db.text("SELECT 1"))
            db_ok = True
        except Exception:
            db_ok = False
    status_code = 200 if (configured and db_ok) else 503
    return (
        jsonify(
            {
                "status": "ok" if (configured and db_ok) else "setup_required",
                "backend_configured": configured,
                "database_connected": db_ok,
                "missing_env_vars": missing,
            }
        ),
        status_code,
    )


@main_bp.route("/api/metrics")
def api_metrics():
    """Return anonymized aggregate metrics JSON."""
    all_requests = MaintenanceRequest.query.all()
    return jsonify(compute_metrics(all_requests))


@main_bp.route("/api/stream")
@login_required
def event_stream():
    """Server-Sent Events stream for real-time updates scoped by user role and ownership."""
    user = g.current_user
    sub = broker.subscribe(user_id=user.id, role=user.role)

    def generate():
        try:
            yield "event: connected\ndata: {\"status\": \"connected\"}\n\n"
            while True:
                try:
                    msg = sub.q.get(timeout=20)
                    yield msg
                except queue.Empty:
                    yield ": keepalive\n\n"
        finally:
            broker.unsubscribe(sub)

    return Response(
        stream_with_context(generate()),
        mimetype="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


@main_bp.route("/uploads/<path:filename>")
@login_required
def serve_upload(filename: str):
    """Serve uploaded request photos only to staff or the owning student."""
    safe_name = Path(filename).name
    if safe_name != filename:
        abort(404)

    req = MaintenanceRequest.query.filter_by(photo_filename=safe_name).first()
    if req is None:
        abort(404)

    user = g.current_user
    if user.role != "staff" and req.student_id != user.id:
        abort(403)

    upload_dir = current_app.config["UPLOAD_FOLDER"]
    return send_from_directory(upload_dir, safe_name)
