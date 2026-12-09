"""Pytest fixtures for Hostel Helpdesk end-to-end and security tests."""

from __future__ import annotations

import re
import pytest

from app import create_app
from app.models import User, db
from app.security import hash_password


@pytest.fixture()
def app(tmp_path):
    db_file = tmp_path / "test_helpdesk.db"
    upload_dir = tmp_path / "uploads"

    test_app = create_app(
        {
            "TESTING": True,
            "SQLALCHEMY_DATABASE_URI": f"sqlite:///{db_file}",
            "SECRET_KEY": "pytest-secure-secret-key-at-least-32-chars",
            "UPLOAD_FOLDER": str(upload_dir),
            "STAFF_INVITE_CODE": "INVITE-TEST-2026",
            "BACKEND_CONFIGURED": True,
            "MISSING_ENV_VARS": [],
        }
    )

    with test_app.app_context():
        db.create_all()
        staff = User(
            full_name="Priya Nair",
            email="warden@test.edu",
            password_hash=hash_password("StaffPass!2026"),
            role="staff",
            staff_title="Senior Warden",
            is_demo=False,
        )
        db.session.add(staff)
        db.session.commit()

    yield test_app


@pytest.fixture()
def client(app):
    return app.test_client()


def extract_csrf(html_bytes: bytes) -> str:
    """Extract the hidden CSRF token from a rendered HTML form."""
    text = html_bytes.decode("utf-8", errors="ignore")
    match = re.search(r'name="csrf_token"\s+value="([^"]+)"', text)
    assert match, "Expected csrf_token hidden input in HTML response"
    return match.group(1)
