"""Student routes: submit maintenance requests, view My Requests, track updates, add info."""

from __future__ import annotations

from datetime import datetime, timezone

from flask import (
    Blueprint,
    abort,
    flash,
    g,
    jsonify,
    redirect,
    render_template,
    request,
    url_for,
)

from app.events import broker
from app.models import (
    CATEGORIES,
    HOSTEL_BLOCKS,
    STATUSES,
    URGENCIES,
    VALID_CATEGORIES,
    VALID_URGENCIES,
    MaintenanceRequest,
    RequestEvent,
    RequestUpdate,
    db,
    utcnow,
)
from app.security import role_required, save_validated_photo
from app.sla import evaluate_overdue

student_bp = Blueprint("student", __name__)


def generate_tracking_number() -> str:
    """Generate a unique, readable tracking number like HD-2026-0007."""
    year = datetime.now(timezone.utc).year
    prefix = f"HD-{year}-"
    existing = (
        MaintenanceRequest.query.filter(
            MaintenanceRequest.tracking_number.like(f"{prefix}%")
        )
        .with_entities(MaintenanceRequest.tracking_number)
        .all()
    )
    max_seq = 0
    for (tn,) in existing:
        try:
            seq = int(tn.split("-")[-1])
            if seq > max_seq:
                max_seq = seq
        except (ValueError, IndexError):
            continue
    return f"{prefix}{max_seq + 1:04d}"


def _serialize_student_request(req: MaintenanceRequest) -> dict:
    is_overdue, overdue_reason = evaluate_overdue(req)
    public_updates = [
        {
            "id": u.id,
            "author_name": u.author.full_name,
            "author_role": u.author_role,
            "body": u.body,
            "created_at": u.created_at.isoformat() + "Z",
        }
        for u in req.updates
        if not u.is_internal
    ]
    public_events = [
        {
            "id": e.id,
            "actor_name": e.actor_name,
            "actor_role": e.actor_role,
            "event_type": e.event_type,
            "summary": e.summary,
            "details": e.details,
            "created_at": e.created_at.isoformat() + "Z",
        }
        for e in req.events
        if not e.is_internal
    ]
    return {
        "tracking_number": req.tracking_number,
        "title": req.title,
        "status": req.status,
        "urgency": req.urgency,
        "category": req.category,
        "hostel_block": req.hostel_block,
        "room_number": req.room_number,
        "is_overdue": is_overdue,
        "overdue_reason": overdue_reason,
        "assigned_to": req.assigned_staff.full_name if req.assigned_staff else None,
        "updated_at": req.updated_at.isoformat() + "Z",
        "updates": public_updates,
        "events": public_events,
    }


@student_bp.route("/my-requests")
@role_required("student")
def my_requests():
    """List only the signed-in student's own requests."""
    user = g.current_user
    status_filter = request.args.get("status", "").strip()
    search_q = request.args.get("q", "").strip()

    query = MaintenanceRequest.query.filter_by(student_id=user.id)
    if status_filter and status_filter in STATUSES:
        query = query.filter_by(status=status_filter)

    requests_list = query.order_by(MaintenanceRequest.created_at.desc()).all()

    if search_q:
        q_lower = search_q.lower()
        requests_list = [
            r
            for r in requests_list
            if q_lower in r.tracking_number.lower()
            or q_lower in r.title.lower()
            or q_lower in r.description.lower()
            or q_lower in r.category.lower()
        ]

    all_own = MaintenanceRequest.query.filter_by(student_id=user.id).all()
    counts = {
        "total": len(all_own),
        "open": sum(1 for r in all_own if r.status != "Resolved"),
        "resolved": sum(1 for r in all_own if r.status == "Resolved"),
    }

    enriched = []
    for req in requests_list:
        is_overdue, overdue_reason = evaluate_overdue(req)
        enriched.append(
            {
                "req": req,
                "is_overdue": is_overdue,
                "overdue_reason": overdue_reason,
                "latest_update": req.latest_public_update,
            }
        )

    return render_template(
        "student/my_requests.html",
        items=enriched,
        counts=counts,
        statuses=STATUSES,
        status_filter=status_filter,
        search_q=search_q,
    )


@student_bp.route("/requests/new", methods=["GET", "POST"])
@role_required("student")
def new_request():
    """Allow an authenticated student to submit a maintenance request."""
    user = g.current_user
    errors: dict[str, str] = {}
    form_data = {
        "title": "",
        "description": "",
        "category": "",
        "hostel_block": user.hostel_block or HOSTEL_BLOCKS[0],
        "room_number": user.room_number or "",
        "urgency": "medium",
    }

    if request.method == "POST":
        title = request.form.get("title", "").strip()
        description = request.form.get("description", "").strip()
        category = request.form.get("category", "").strip()
        hostel_block = request.form.get("hostel_block", "").strip()
        room_number = request.form.get("room_number", "").strip()
        urgency = request.form.get("urgency", "").strip().lower()
        photo_file = request.files.get("photo")

        form_data = {
            "title": title,
            "description": description,
            "category": category,
            "hostel_block": hostel_block,
            "room_number": room_number,
            "urgency": urgency,
        }

        if len(title) < 4 or len(title) > 180:
            errors["title"] = "Please provide a clear title (4–180 characters)."
        if len(description) < 10:
            errors["description"] = "Please describe the problem in at least 10 characters."
        if category not in VALID_CATEGORIES:
            errors["category"] = "Please select a valid issue category."
        if hostel_block not in HOSTEL_BLOCKS:
            errors["hostel_block"] = "Please select a valid hostel block."
        if not room_number or len(room_number) > 30:
            errors["room_number"] = "Please enter the room or area number."
        if urgency not in VALID_URGENCIES:
            errors["urgency"] = "Please select an urgency level."

        photo_filename = None
        if not errors and photo_file and photo_file.filename:
            photo_filename, photo_err = save_validated_photo(photo_file)
            if photo_err:
                errors["photo"] = photo_err

        if not errors:
            tracking_number = generate_tracking_number()
            now = utcnow()
            req = MaintenanceRequest(
                tracking_number=tracking_number,
                student_id=user.id,
                title=title,
                description=description,
                category=category,
                hostel_block=hostel_block,
                room_number=room_number,
                urgency=urgency,
                status="New",
                photo_filename=photo_filename,
                is_demo=False,
                created_at=now,
                updated_at=now,
            )
            db.session.add(req)
            db.session.flush()

            event = RequestEvent(
                request_id=req.id,
                actor_id=user.id,
                actor_name=user.full_name,
                actor_role="student",
                event_type="created",
                summary="Request submitted",
                details=f"Category: {category} · Urgency: {urgency.title()} · {hostel_block}, Room {room_number}",
                is_internal=False,
                created_at=now,
            )
            db.session.add(event)
            db.session.commit()

            broker.publish(
                event_type="request_created",
                tracking_number=req.tracking_number,
                student_id=user.id,
                payload={"title": req.title, "status": req.status, "urgency": req.urgency},
            )

            flash(
                f"Request submitted! Your tracking number is {req.tracking_number}.",
                "success",
            )
            return redirect(
                url_for("student.request_detail", tracking_number=req.tracking_number)
            )

        flash("Please review the form errors below.", "error")

    return render_template(
        "student/new_request.html",
        categories=CATEGORIES,
        urgencies=URGENCIES,
        blocks=HOSTEL_BLOCKS,
        errors=errors,
        form_data=form_data,
    )


@student_bp.route("/requests/<tracking_number>")
@role_required("student")
def request_detail(tracking_number: str):
    """View a single student's own request and public staff updates."""
    user = g.current_user
    req = MaintenanceRequest.query.filter_by(tracking_number=tracking_number).first_or_404()

    # Enforce strict ownership on the backend
    if req.student_id != user.id:
        abort(403)

    is_overdue, overdue_reason = evaluate_overdue(req)
    public_updates = [u for u in req.updates if not u.is_internal]
    public_events = [e for e in req.events if not e.is_internal]

    return render_template(
        "student/request_detail.html",
        req=req,
        statuses=STATUSES,
        is_overdue=is_overdue,
        overdue_reason=overdue_reason,
        public_updates=public_updates,
        public_events=public_events,
    )


@student_bp.route("/requests/<tracking_number>/comment", methods=["POST"])
@role_required("student")
def add_student_info(tracking_number: str):
    """Allow the owning student to add relevant information to an open request."""
    user = g.current_user
    req = MaintenanceRequest.query.filter_by(tracking_number=tracking_number).first_or_404()

    if req.student_id != user.id:
        abort(403)

    if req.status == "Resolved":
        flash("This request is already resolved. Please submit a new request if the issue recurs.", "warning")
        return redirect(
            url_for("student.request_detail", tracking_number=req.tracking_number)
        )

    body = request.form.get("body", "").strip()
    if len(body) < 3:
        flash("Please enter at least 3 characters of additional information.", "error")
        return redirect(
            url_for("student.request_detail", tracking_number=req.tracking_number)
        )

    now = utcnow()
    upd = RequestUpdate(
        request_id=req.id,
        author_id=user.id,
        author_role="student",
        body=body,
        is_internal=False,
        created_at=now,
    )
    evt = RequestEvent(
        request_id=req.id,
        actor_id=user.id,
        actor_name=user.full_name,
        actor_role="student",
        event_type="student_update",
        summary="Student added additional details",
        details=body,
        is_internal=False,
        created_at=now,
    )
    req.updated_at = now
    db.session.add(upd)
    db.session.add(evt)
    db.session.commit()

    broker.publish(
        event_type="student_followup",
        tracking_number=req.tracking_number,
        student_id=user.id,
        payload={"status": req.status},
    )

    flash("Additional information added to your request.", "success")
    return redirect(
        url_for("student.request_detail", tracking_number=req.tracking_number)
    )


@student_bp.route("/api/my-requests/<tracking_number>")
@role_required("student")
def api_request_detail(tracking_number: str):
    """JSON endpoint for live polling/refresh on the student tracking page."""
    user = g.current_user
    req = MaintenanceRequest.query.filter_by(tracking_number=tracking_number).first_or_404()
    if req.student_id != user.id:
        return jsonify({"error": "Access denied."}), 403
    return jsonify(_serialize_student_request(req))
