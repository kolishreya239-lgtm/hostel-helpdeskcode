"""SLA overdue calculation, queue prioritization, and dashboard impact metrics."""

from __future__ import annotations

from datetime import datetime, timedelta
from statistics import median
from typing import Iterable

from app.models import CATEGORIES, MaintenanceRequest, utcnow

# Response-time & resolution SLA thresholds in hours
SLA_THRESHOLDS_HOURS = {
    "critical": {"first_response": 4, "resolution": 24, "label": "Safety / High"},
    "medium": {"first_response": 24, "resolution": 72, "label": "Medium"},
    "low": {"first_response": 48, "resolution": 120, "label": "Low"},
}


def get_sla_tier(req: MaintenanceRequest) -> dict:
    """Return the SLA tier dictionary applicable to a request."""
    if req.category == "safety" or req.urgency == "high":
        return SLA_THRESHOLDS_HOURS["critical"]
    if req.urgency == "medium":
        return SLA_THRESHOLDS_HOURS["medium"]
    return SLA_THRESHOLDS_HOURS["low"]


def evaluate_overdue(
    req: MaintenanceRequest, now: datetime | None = None
) -> tuple[bool, str | None]:
    """Determine if an unresolved request has breached first-response or resolution SLA."""
    if req.status == "Resolved":
        return False, None

    current = now or utcnow()
    tier = get_sla_tier(req)
    first_resp_limit = timedelta(hours=tier["first_response"])
    resolution_limit = timedelta(hours=tier["resolution"])

    age = current - req.created_at
    if req.first_responded_at is None and age > first_resp_limit:
        return (
            True,
            f"No staff response within {tier['first_response']}h ({tier['label']} SLA)",
        )

    if age > resolution_limit:
        return (
            True,
            f"Unresolved past {tier['resolution']}h ({tier['label']} SLA)",
        )

    return False, None


def priority_sort_key(req: MaintenanceRequest) -> tuple:
    """Sort safety-related & high-urgency unresolved requests first, then older unresolved."""
    if req.status == "Resolved":
        resolved_ts = (req.resolved_at or req.updated_at or req.created_at).timestamp()
        return (2, 0, -resolved_ts)

    is_safety = req.category == "safety"
    is_high = req.urgency == "high"

    if is_safety or is_high:
        # Both safety + high first (0), then safety (1), then high (2), oldest first
        sub_rank = 0 if (is_safety and is_high) else (1 if is_safety else 2)
        return (0, sub_rank, req.created_at.timestamp())

    # Remaining unresolved requests sorted oldest first
    return (1, 0, req.created_at.timestamp())


def format_duration(seconds: float | None) -> str:
    """Format a duration in seconds to a concise human-readable string."""
    if seconds is None:
        return "—"
    total_minutes = max(0, int(round(seconds / 60)))
    if total_minutes < 60:
        return f"{total_minutes}m"
    hours, minutes = divmod(total_minutes, 60)
    if hours < 24:
        return f"{hours}h {minutes}m" if minutes else f"{hours}h"
    days, rem_hours = divmod(hours, 24)
    return f"{days}d {rem_hours}h" if rem_hours else f"{days}d"


def compute_metrics(
    requests: Iterable[MaintenanceRequest], now: datetime | None = None
) -> dict:
    """Compute live operational and impact metrics from stored requests."""
    items = list(requests)
    current = now or utcnow()

    total = len(items)
    demo_count = sum(1 for r in items if r.is_demo)
    live_count = total - demo_count

    new_count = sum(1 for r in items if r.status == "New")
    in_progress_count = sum(
        1
        for r in items
        if r.status in {"Acknowledged", "In Progress", "Waiting for Parts"}
    )
    resolved_count = sum(1 for r in items if r.status == "Resolved")
    open_count = total - resolved_count

    overdue_count = 0
    response_durations: list[float] = []
    resolution_durations: list[float] = []

    category_counts = {code: {"total": 0, "open": 0} for code, _ in CATEGORIES}

    for r in items:
        is_overdue, _ = evaluate_overdue(r, current)
        if is_overdue:
            overdue_count += 1

        if r.first_responded_at is not None:
            delta = (r.first_responded_at - r.created_at).total_seconds()
            if delta >= 0:
                response_durations.append(delta)

        if r.status == "Resolved" and r.resolved_at is not None:
            delta = (r.resolved_at - r.created_at).total_seconds()
            if delta >= 0:
                resolution_durations.append(delta)

        bucket = category_counts.setdefault(r.category, {"total": 0, "open": 0})
        bucket["total"] += 1
        if r.status != "Resolved":
            bucket["open"] += 1

    median_resp_sec = median(response_durations) if response_durations else None
    median_res_sec = median(resolution_durations) if resolution_durations else None

    label_map = dict(CATEGORIES)
    breakdown = []
    for code, counts in category_counts.items():
        pct = round((counts["total"] / total) * 100, 1) if total > 0 else 0.0
        breakdown.append(
            {
                "code": code,
                "label": label_map.get(code, code.title()),
                "total": counts["total"],
                "open": counts["open"],
                "percentage": pct,
            }
        )
    breakdown.sort(key=lambda item: (-item["total"], item["label"]))

    return {
        "total_requests": total,
        "demo_requests": demo_count,
        "live_requests": live_count,
        "open_requests": open_count,
        "new_requests": new_count,
        "in_progress_requests": in_progress_count,
        "resolved_requests": resolved_count,
        "overdue_requests": overdue_count,
        "responded_sample_size": len(response_durations),
        "resolved_sample_size": len(resolution_durations),
        "median_first_response_seconds": median_resp_sec,
        "median_first_response_display": format_duration(median_resp_sec),
        "median_resolution_seconds": median_res_sec,
        "median_resolution_display": format_duration(median_res_sec),
        "category_breakdown": breakdown,
    }
