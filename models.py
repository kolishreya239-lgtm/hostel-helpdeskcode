"""Database models and domain constants for Hostel Helpdesk."""

from __future__ import annotations

from datetime import datetime, timezone
from flask_sqlalchemy import SQLAlchemy

db = SQLAlchemy()

CATEGORIES = [
    ("plumbing", "Plumbing"),
    ("electrical", "Electrical"),
    ("Wi-Fi", "Wi-Fi & Network"),
    ("cleaning", "Cleaning & Hygiene"),
    ("furniture", "Furniture & Fixtures"),
    ("safety", "Safety & Security"),
    ("other", "Other"),
]
VALID_CATEGORIES = {code for code, _ in CATEGORIES}

URGENCIES = [
    ("high", "High"),
    ("medium", "Medium"),
    ("low", "Low"),
]
VALID_URGENCIES = {code for code, _ in URGENCIES}

STATUSES = [
    "New",
    "Acknowledged",
    "In Progress",
    "Waiting for Parts",
    "Resolved",
]
VALID_STATUSES = set(STATUSES)

HOSTEL_BLOCKS = [
    "Block A",
    "Block B",
    "Block C",
    "Block D",
    "International Block",
]


def utcnow() -> datetime:
    """Return naive UTC datetime for consistent SQLite & PostgreSQL storage."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class User(db.Model):
    __tablename__ = "users"

    id = db.Column(db.Integer, primary_key=True)
    full_name = db.Column(db.String(120), nullable=False)
    email = db.Column(db.String(255), nullable=False, unique=True, index=True)
    password_hash = db.Column(db.String(255), nullable=False)
    role = db.Column(db.String(20), nullable=False, default="student", index=True)
    hostel_block = db.Column(db.String(50), nullable=True)
    room_number = db.Column(db.String(30), nullable=True)
    staff_title = db.Column(db.String(80), nullable=True)
    is_demo = db.Column(db.Boolean, nullable=False, default=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    submitted_requests = db.relationship(
        "MaintenanceRequest",
        foreign_keys="MaintenanceRequest.student_id",
        back_populates="student",
        lazy="dynamic",
    )
    assigned_requests = db.relationship(
        "MaintenanceRequest",
        foreign_keys="MaintenanceRequest.assigned_staff_id",
        back_populates="assigned_staff",
        lazy="dynamic",
    )

    @property
    def is_staff(self) -> bool:
        return self.role == "staff"

    @property
    def is_student(self) -> bool:
        return self.role == "student"


class MaintenanceRequest(db.Model):
    __tablename__ = "maintenance_requests"

    id = db.Column(db.Integer, primary_key=True)
    tracking_number = db.Column(db.String(32), nullable=False, unique=True, index=True)
    student_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    assigned_staff_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    assigned_note = db.Column(db.String(120), nullable=True)
    title = db.Column(db.String(180), nullable=False)
    description = db.Column(db.Text, nullable=False)
    category = db.Column(db.String(40), nullable=False, index=True)
    hostel_block = db.Column(db.String(50), nullable=False)
    room_number = db.Column(db.String(30), nullable=False)
    urgency = db.Column(db.String(20), nullable=False, default="medium", index=True)
    status = db.Column(db.String(32), nullable=False, default="New", index=True)
    photo_filename = db.Column(db.String(255), nullable=True)
    is_demo = db.Column(db.Boolean, nullable=False, default=False)
    first_responded_at = db.Column(db.DateTime, nullable=True)
    resolved_at = db.Column(db.DateTime, nullable=True)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)
    updated_at = db.Column(db.DateTime, nullable=False, default=utcnow, onupdate=utcnow)

    student = db.relationship(
        "User", foreign_keys=[student_id], back_populates="submitted_requests"
    )
    assigned_staff = db.relationship(
        "User", foreign_keys=[assigned_staff_id], back_populates="assigned_requests"
    )
    updates = db.relationship(
        "RequestUpdate",
        back_populates="request",
        cascade="all, delete-orphan",
        order_by="RequestUpdate.created_at.asc()",
    )
    events = db.relationship(
        "RequestEvent",
        back_populates="request",
        cascade="all, delete-orphan",
        order_by="RequestEvent.created_at.asc()",
    )

    @property
    def is_resolved(self) -> bool:
        return self.status == "Resolved"

    @property
    def latest_public_update(self) -> "RequestUpdate | None":
        public = [u for u in self.updates if not u.is_internal]
        return public[-1] if public else None


class RequestUpdate(db.Model):
    __tablename__ = "request_updates"

    id = db.Column(db.Integer, primary_key=True)
    request_id = db.Column(
        db.Integer,
        db.ForeignKey("maintenance_requests.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    author_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="CASCADE"), nullable=False
    )
    author_role = db.Column(db.String(20), nullable=False)
    body = db.Column(db.Text, nullable=False)
    is_internal = db.Column(db.Boolean, nullable=False, default=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    request = db.relationship("MaintenanceRequest", back_populates="updates")
    author = db.relationship("User")


class RequestEvent(db.Model):
    __tablename__ = "request_events"

    id = db.Column(db.Integer, primary_key=True)
    request_id = db.Column(
        db.Integer,
        db.ForeignKey("maintenance_requests.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    actor_id = db.Column(
        db.Integer, db.ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    actor_name = db.Column(db.String(120), nullable=False)
    actor_role = db.Column(db.String(20), nullable=False)
    event_type = db.Column(db.String(40), nullable=False)
    summary = db.Column(db.Text, nullable=False)
    details = db.Column(db.Text, nullable=True)
    is_internal = db.Column(db.Boolean, nullable=False, default=False)
    created_at = db.Column(db.DateTime, nullable=False, default=utcnow)

    request = db.relationship("MaintenanceRequest", back_populates="events")
    actor = db.relationship("User")
