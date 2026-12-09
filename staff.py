"""Staff routes: shared dashboard, triage queue, assignment, urgency changes, public/internal notes."""

from __future__ import annotations

from flask import (
    Blueprint,
    flash,
    g,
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
    VALID_STATUSES,
    VALID_URGENCIES,
    MaintenanceRequest,
    RequestEvent,
    RequestUpdate,
    User,
    db,
    utcnow,
)
from app.security import role_required
from app.sla import SLA_THRESHOLDS_HOURS, compute_metrics, evaluate_overdue, priority_sort_key

staff_bp = Blueprint("staff", __name__, url_prefix="/staff")


def _mark_first_response_if_needed(req: MaintenanceRequest, now) -> None:
    if req.first_responded_at is None:
        req.first_responded_at = now


@staff_bp.route("")
@staff_bp.route("/")
@role_required("staff")
def dashboard():
    """Shared staff dashboard with live KPI counts, overdue highlights, and prioritized queue."""
    all_requests = MaintenanceRequest.query.all()
    metrics = compute_metrics(all_requests)

    search_q = request.args.get("q", "").strip()
    status_filter = request.args.get("status", "").strip()
    urgency_filter = request.args.get("urgency", "").strip()
    category_filter = request.args.get("category", "").strip()
    block_filter = request.args.get("block", "").strip()
    overdue_only = request.args.get("overdue", "") == "1"
    scope_filter = request.args.get("scope", "all").strip()

    filtered = list(all_requests)
    if scope_filter == "live":
        filtered = [r for r in filtered if not r.is_demo]
    elif scope_filter == "demo":
        filtered = [r for r in filtered if r.is_demo]

    if status_filter == "__in_progress__":
        filtered = [
            r
            for r in filtered
            if r.status in {"Acknowledged", "In Progress", "Waiting for Parts"}
        ]
    elif status_filter and status_filter in VALID_STATUSES:
        filtered = [r for r in filtered if r.status == status_filter]

    if urgency_filter and urgency_filter in VALID_URGENCIES:
        filtered = [r for r in filtered if r.urgency == urgency_filter]

    if category_filter:
        filtered = [r for r in filtered if r.category == category_filter]

    if block_filter:
        filtered = [r for r in filtered if r.hostel_block == block_filter]

    if search_q:
        ql = search_q.lower()
        filtered = [
            r
            for r in filtered
            if ql in r.tracking_number.lower()
            or ql in r.title.lower()
            or ql in r.description.lower()
            or ql in r.room_number.lower()
            or ql in r.hostel_block.lower()
            or ql in r.student.full_name.lower()
            or (r.assigned_staff and ql in r.assigned_staff.full_name.lower())
            or (r.assigned_note and ql in r.assigned_note.lower())
        ]

    # Sort safety & high-urgency first, then older unresolved requests
    filtered.sort(key=priority_sort_key)

    queue_items = []
    for req in filtered:
        is_overdue, overdue_reason = evaluate_overdue(req)
        if overdue_only and not is_overdue:
            continue
        queue_items.append(
            {
                "req": req,
                "is_overdue": is_overdue,
                "overdue_reason": overdue_reason,
            }
        )

    staff_members = User.query.filter_by(role="staff").order_by(User.full_name.asc()).all()

    return render_template(
        "staff/dashboard.html",
        metrics=metrics,
        queue_items=queue_items,
        staff_members=staff_members,
        statuses=STATUSES,
        urgencies=URGENCIES,
        categories=CATEGORIES,
        blocks=HOSTEL_BLOCKS,
        sla_rules=SLA_THRESHOLDS_HOURS,
        filters={
            "q": search_q,
            "status": status_filter,
            "urgency": urgency_filter,
            "category": category_filter,
            "block": block_filter,
            "overdue": overdue_only,
            "scope": scope_filter,
        },
    )


@staff_bp.route("/requests/<tracking_number>")
@role_required("staff")
def request_detail(tracking_number: str):
    """Staff detail & management page showing full reporter info, internal notes, and history."""
    req = MaintenanceRequest.query.filter_by(tracking_number=tracking_number).first_or_404()
    is_overdue, overdue_reason = evaluate_overdue(req)
    staff_members = User.query.filter_by(role="staff").order_by(User.full_name.asc()).all()

    return render_template(
        "staff/request_detail.html",
        req=req,
        is_overdue=is_overdue,
        overdue_reason=overdue_reason,
        staff_members=staff_members,
        statuses=STATUSES,
        urgencies=URGENCIES,
        sla_rules=SLA_THRESHOLDS_HOURS,
    )


@staff_bp.route("/requests/<tracking_number>/acknowledge", methods=["POST"])
@role_required("staff")
def quick_acknowledge(tracking_number: str):
    """Quick triage action to acknowledge a New request and assign to current staff."""
    user = g.current_user
    req = MaintenanceRequest.query.filter_by(tracking_number=tracking_number).first_or_404()
    now = utcnow()

    changes = []
    if req.status == "New":
        req.status = "Acknowledged"
        _mark_first_response_if_needed(req, now)
        changes.append("Status: New -> Acknowledged")
    if req.assigned_staff_id is None:
        req.assigned_staff_id = user.id
        changes.append(f"Assigned to {user.full_name}")

    if changes:
        req.updated_at = now
        db.session.add(
            RequestEvent(
                request_id=req.id,
                actor_id=user.id,
                actor_name=user.full_name,
                actor_role="staff",
                event_type="acknowledged",
                summary=" · ".join(changes),
                is_internal=False,
                created_at=now,
            )
        )
        db.session.commit()
        broker.publish(
            event_type="request_updated",
            tracking_number=req.tracking_number,
            student_id=req.student_id,
            payload={"status": req.status},
        )
        flash(f"{req.tracking_number} acknowledged and assigned to you.", "success")
    else:
        flash(f"{req.tracking_number} is already {req.status}.", "info")

    return redirect(request.referrer or url_for("staff.dashboard"))


@staff_bp.route("/requests/<tracking_number>/update", methods=["POST"])
@role_required("staff")
def update_status_and_assignment(tracking_number: str):
    """Update status and/or staff assignment with full audit trail."""
    user = g.current_user
    req = MaintenanceRequest.query.filter_by(tracking_number=tracking_number).first_or_404()

    new_status = request.form.get("status", "").strip()
    assigned_staff_raw = request.form.get("assigned_staff_id", "").strip()
    assigned_note = request.form.get("assigned_note", "").strip()

    if new_status not in VALID_STATUSES:
        flash("Invalid status selected.", "error")
        return redirect(url_for("staff.request_detail", tracking_number=req.tracking_number))

    new_staff_id: int | None = None
    new_staff_obj: User | None = None
    if assigned_staff_raw:
        try:
            candidate_id = int(assigned_staff_raw)
        except ValueError:
            flash("Invalid staff assignee selected.", "error")
            return redirect(url_for("staff.request_detail", tracking_number=req.tracking_number))
        new_staff_obj = db.session.get(User, candidate_id)
        if new_staff_obj is None or new_staff_obj.role != "staff":
            flash("Selected assignee is not a valid staff member.", "error")
            return redirect(url_for("staff.request_detail", tracking_number=req.tracking_number))
        new_staff_id = new_staff_obj.id

    now = utcnow()
    changed = False

    if new_status != req.status:
        old_status = req.status
        req.status = new_status
        if new_status != "New":
            _mark_first_response_if_needed(req, now)
        if new_status == "Resolved":
            req.resolved_at = now
        elif old_status == "Resolved":
            req.resolved_at = None

        db.session.add(
            RequestEvent(
                request_id=req.id,
                actor_id=user.id,
                actor_name=user.full_name,
                actor_role="staff",
                event_type="status_change",
                summary=f"Status changed: {old_status} → {new_status}",
                is_internal=False,
                created_at=now,
            )
        )
        changed = True

    if new_staff_id != req.assigned_staff_id or assigned_note != (req.assigned_note or ""):
        old_name = req.assigned_staff.full_name if req.assigned_staff else "Unassigned"
        new_name = new_staff_obj.full_name if new_staff_obj else "Unassigned"
        req.assigned_staff_id = new_staff_id
        req.assigned_note = assigned_note[:120] if assigned_note else None

        details_parts = []
        if new_staff_id is not None or old_name != new_name:
            details_parts.append(f"{old_name} → {new_name}")
        if assigned_note:
            details_parts.append(f"Team/Vendor: {assigned_note}")

        db.session.add(
            RequestEvent(
                request_id=req.id,
                actor_id=user.id,
                actor_name=user.full_name,
                actor_role="staff",
                event_type="assignment_change",
                summary=f"Assignment updated ({new_name})",
                details=" · ".join(details_parts) if details_parts else None,
                is_internal=False,
                created_at=now,
            )
        )
        changed = True

    if changed:
        req.updated_at = now
        db.session.commit()
        broker.publish(
            event_type="request_updated",
            tracking_number=req.tracking_number,
            student_id=req.student_id,
            payload={"status": req.status},
        )
        flash("Request status and assignment updated.", "success")
    else:
        flash("No changes were made.", "info")

    return redirect(url_for("staff.request_detail", tracking_number=req.tracking_number))


@staff_bp.route("/requests/<tracking_number>/urgency", methods=["POST"])
@role_required("staff")
def update_urgency(tracking_number: str):
    """Change request urgency with a mandatory recorded reason."""
    user = g.current_user
    req = MaintenanceRequest.query.filter_by(tracking_number=tracking_number).first_or_404()

    new_urgency = request.form.get("urgency", "").strip().lower()
    reason = request.form.get("reason", "").strip()

    if new_urgency not in VALID_URGENCIES:
        flash("Invalid urgency value.", "error")
        return redirect(url_for("staff.request_detail", tracking_number=req.tracking_number))

    if len(reason) < 5:
        flash("Please record a clear reason (at least 5 characters) when changing urgency.", "error")
        return redirect(url_for("staff.request_detail", tracking_number=req.tracking_number))

    if new_urgency == req.urgency:
        flash("Urgency is already set to that level.", "info")
        return redirect(url_for("staff.request_detail", tracking_number=req.tracking_number))

    old_urgency = req.urgency
    now = utcnow()
    req.urgency = new_urgency
    req.updated_at = now

    db.session.add(
        RequestEvent(
            request_id=req.id,
            actor_id=user.id,
            actor_name=user.full_name,
            actor_role="staff",
            event_type="urgency_change",
            summary=f"Urgency changed: {old_urgency.title()} → {new_urgency.title()}",
            details=f"Reason: {reason}",
            is_internal=False,
            created_at=now,
        )
    )
    db.session.commit()

    broker.publish(
        event_type="urgency_changed",
        tracking_number=req.tracking_number,
        student_id=req.student_id,
        payload={"urgency": req.urgency},
    )

    flash(f"Urgency updated to {new_urgency.title()} with recorded reason.", "success")
    return redirect(url_for("staff.request_detail", tracking_number=req.tracking_number))


@staff_bp.route("/requests/<tracking_number>/note", methods=["POST"])
@role_required("staff")
def add_note(tracking_number: str):
    """Add either a public update (visible to student) or an internal staff note (staff-only)."""
    user = g.current_user
    req = MaintenanceRequest.query.filter_by(tracking_number=tracking_number).first_or_404()

    visibility = request.form.get("visibility", "public").strip().lower()
    body = request.form.get("body", "").strip()

    if visibility not in {"public", "internal"}:
        flash("Invalid note visibility.", "error")
        return redirect(url_for("staff.request_detail", tracking_number=req.tracking_number))

    if len(body) < 3:
        flash("Please enter at least 3 characters for the note or update.", "error")
        return redirect(url_for("staff.request_detail", tracking_number=req.tracking_number))

    is_internal = visibility == "internal"
    now = utcnow()

    if not is_internal:
        _mark_first_response_if_needed(req, now)

    upd = RequestUpdate(
        request_id=req.id,
        author_id=user.id,
        author_role="staff",
        body=body,
        is_internal=is_internal,
        created_at=now,
    )
    evt = RequestEvent(
        request_id=req.id,
        actor_id=user.id,
        actor_name=user.full_name,
        actor_role="staff",
        event_type="internal_note" if is_internal else "public_update",
        summary="Internal staff note added" if is_internal else "Staff posted public update",
        details=body,
        is_internal=is_internal,
        created_at=now,
    )
    req.updated_at = now
    db.session.add(upd)
    db.session.add(evt)
    db.session.commit()

    if not is_internal:
        broker.publish(
            event_type="public_update",
            tracking_number=req.tracking_number,
            student_id=req.student_id,
            payload={"status": req.status},
        )
        flash("Public update sent to student and recorded in history.", "success")
    else:
        flash("Internal staff note saved (hidden from student).", "success")

    return redirect(url_for("staff.request_detail", tracking_number=req.tracking_number))
