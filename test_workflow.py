"""End-to-end verification of the 10-step Hostel Helpdesk workflow, RBAC, privacy, SLAs, and metrics."""

from __future__ import annotations

import io
from datetime import timedelta

from PIL import Image

from app import create_app
from app.cli import seed_demo_data
from app.models import MaintenanceRequest, User, db, utcnow
from app.sla import compute_metrics, evaluate_overdue, priority_sort_key
from tests.conftest import extract_csrf


def _make_png_bytes() -> bytes:
    buf = io.BytesIO()
    img = Image.new("RGB", (32, 32), color=(79, 70, 229))
    img.save(buf, format="PNG")
    return buf.getvalue()


def test_unconfigured_backend_shows_setup_message(monkeypatch, tmp_path):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    monkeypatch.delenv("SECRET_KEY", raising=False)
    unconfigured = create_app({"TESTING": True, "SQLALCHEMY_DATABASE_URI": "", "SECRET_KEY": ""})
    c = unconfigured.test_client()

    resp = c.get("/")
    assert resp.status_code == 503
    assert b"Backend Configuration Required" in resp.data
    assert b"DATABASE_URL" in resp.data
    assert b"SECRET_KEY" in resp.data

    health = c.get("/health")
    assert health.status_code == 503
    assert health.get_json()["backend_configured"] is False


def test_public_registration_cannot_self_assign_staff_and_hashes_password(app, client):
    page = client.get("/register")
    csrf = extract_csrf(page.data)

    resp = client.post(
        "/register",
        data={
            "csrf_token": csrf,
            "full_name": "Evil Spoofer",
            "email": "spoofer@campus.edu",
            "hostel_block": "Block B",
            "room_number": "B-101",
            "password": "StrongPassword!1",
            "confirm_password": "StrongPassword!1",
            "role": "staff",  # Attempt privilege escalation
        },
        follow_redirects=True,
    )
    assert resp.status_code == 200

    with app.app_context():
        user = User.query.filter_by(email="spoofer@campus.edu").first()
        assert user is not None
        assert user.role == "student"
        assert user.password_hash != "StrongPassword!1"
        assert "StrongPassword!1" not in user.password_hash


def test_complete_end_to_end_10_step_workflow_and_isolation(app, client):
    # 1. Register as Student A
    reg_page = client.get("/register")
    csrf = extract_csrf(reg_page.data)
    r = client.post(
        "/register",
        data={
            "csrf_token": csrf,
            "full_name": "Aarav Student",
            "email": "aarav@campus.edu",
            "hostel_block": "Block A",
            "room_number": "A-209",
            "password": "StudentPass!2026",
            "confirm_password": "StudentPass!2026",
        },
        follow_redirects=True,
    )
    assert r.status_code == 200
    assert b"My Maintenance Requests" in r.data

    # 2. Submit a request with an optional validated photo and confirm tracking number
    new_page = client.get("/requests/new")
    csrf = extract_csrf(new_page.data)
    r = client.post(
        "/requests/new",
        data={
            "csrf_token": csrf,
            "title": "Broken corridor emergency light",
            "category": "safety",
            "hostel_block": "Block A",
            "room_number": "A-209",
            "urgency": "high",
            "description": "The emergency light outside room A-209 flickers and leaves the stairwell dark.",
            "photo": (io.BytesIO(_make_png_bytes()), "hazard.png"),
        },
        content_type="multipart/form-data",
        follow_redirects=True,
    )
    assert r.status_code == 200

    with app.app_context():
        req = MaintenanceRequest.query.filter_by(title="Broken corridor emergency light").first()
        assert req is not None
        tracking_no = req.tracking_number
        assert tracking_no.startswith("HD-")
        assert req.photo_filename is not None
        photo_name = req.photo_filename

    assert tracking_no.encode() in r.data

    # Verify public landing page NEVER leaks student name, room, or request title
    anon_client = app.test_client()
    public_home = anon_client.get("/")
    assert b"Aarav Student" not in public_home.data
    assert b"A-209" not in public_home.data
    assert b"Broken corridor emergency light" not in public_home.data

    # 3. Sign out and sign in as Staff
    csrf = extract_csrf(r.data)
    logout_r = client.post("/logout", data={"csrf_token": csrf}, follow_redirects=True)
    assert logout_r.status_code == 200

    login_page = client.get("/login?portal=staff")
    csrf = extract_csrf(login_page.data)
    staff_login = client.post(
        "/login",
        data={
            "csrf_token": csrf,
            "portal": "staff",
            "email": "warden@test.edu",
            "password": "StaffPass!2026",
        },
        follow_redirects=True,
    )
    assert staff_login.status_code == 200
    assert b"Shared Maintenance Queue" in staff_login.data

    # 4. Find Student A's request in shared staff dashboard (with reporter name & room)
    assert tracking_no.encode() in staff_login.data
    assert b"Aarav Student" in staff_login.data
    assert b"A-209" in staff_login.data

    # 5. Assign it, change status, test urgency change reason validation, add internal & public updates
    detail_page = client.get(f"/staff/requests/{tracking_no}")
    assert detail_page.status_code == 200
    csrf = extract_csrf(detail_page.data)

    with app.app_context():
        staff_user = User.query.filter_by(email="warden@test.edu").first()
        staff_id = staff_user.id

    # Update status to In Progress & assign
    upd_r = client.post(
        f"/staff/requests/{tracking_no}/update",
        data={
            "csrf_token": csrf,
            "status": "In Progress",
            "assigned_staff_id": str(staff_id),
            "assigned_note": "Campus Electrical Team",
        },
        follow_redirects=True,
    )
    assert upd_r.status_code == 200
    assert b"In Progress" in upd_r.data

    # Urgency change WITHOUT reason must be rejected
    csrf = extract_csrf(upd_r.data)
    bad_urg = client.post(
        f"/staff/requests/{tracking_no}/urgency",
        data={"csrf_token": csrf, "urgency": "medium", "reason": ""},
        follow_redirects=True,
    )
    assert b"Please record a clear reason" in bad_urg.data

    # Urgency change WITH reason succeeds
    csrf = extract_csrf(bad_urg.data)
    good_urg = client.post(
        f"/staff/requests/{tracking_no}/urgency",
        data={
            "csrf_token": csrf,
            "urgency": "medium",
            "reason": "Temporary backup lamp installed while main fixture awaits replacement.",
        },
        follow_redirects=True,
    )
    assert b"Urgency updated to Medium" in good_urg.data

    # Add an internal staff-only note
    csrf = extract_csrf(good_urg.data)
    int_note = client.post(
        f"/staff/requests/{tracking_no}/note",
        data={
            "csrf_token": csrf,
            "visibility": "internal",
            "body": "INTERNAL_SECRET_NOTE: Vendor quote #994 pending warden sign-off.",
        },
        follow_redirects=True,
    )
    assert b"INTERNAL_SECRET_NOTE" in int_note.data

    # Add a public update visible to the student
    csrf = extract_csrf(int_note.data)
    pub_note = client.post(
        f"/staff/requests/{tracking_no}/note",
        data={
            "csrf_token": csrf,
            "visibility": "public",
            "body": "PUBLIC_STAFF_UPDATE: Electrician inspected fixture and installed a temporary lamp.",
        },
        follow_redirects=True,
    )
    assert b"PUBLIC_STAFF_UPDATE" in pub_note.data

    # 6. Sign out and return as Student A
    csrf = extract_csrf(pub_note.data)
    client.post("/logout", data={"csrf_token": csrf}, follow_redirects=True)

    login_page = client.get("/login")
    csrf = extract_csrf(login_page.data)
    client.post(
        "/login",
        data={
            "csrf_token": csrf,
            "portal": "student",
            "email": "aarav@campus.edu",
            "password": "StudentPass!2026",
        },
        follow_redirects=True,
    )

    # 7. Confirm Student A sees status & public update, and NEVER sees internal note
    track_r = client.get(f"/requests/{tracking_no}")
    assert track_r.status_code == 200
    assert b"In Progress" in track_r.data
    assert b"PUBLIC_STAFF_UPDATE" in track_r.data
    assert b"INTERNAL_SECRET_NOTE" not in track_r.data
    assert b"Temporary backup lamp installed" in track_r.data

    # Student A adds relevant information to open request
    csrf = extract_csrf(track_r.data)
    followup_r = client.post(
        f"/requests/{tracking_no}/comment",
        data={
            "csrf_token": csrf,
            "body": "STUDENT_FOLLOWUP: Door will be open after 5 PM today.",
        },
        follow_redirects=True,
    )
    assert followup_r.status_code == 200
    assert b"STUDENT_FOLLOWUP" in followup_r.data

    # Student A CANNOT access staff dashboard
    assert client.get("/staff").status_code == 403

    # Sign out Student A
    csrf = extract_csrf(followup_r.data)
    client.post("/logout", data={"csrf_token": csrf}, follow_redirects=True)

    # 8. Register Student B and confirm Student B CANNOT access Student A's request, photo, or staff view
    reg_b = client.get("/register")
    csrf = extract_csrf(reg_b.data)
    client.post(
        "/register",
        data={
            "csrf_token": csrf,
            "full_name": "Bina Student",
            "email": "bina@campus.edu",
            "hostel_block": "Block C",
            "room_number": "C-102",
            "password": "StudentPass!2026",
            "confirm_password": "StudentPass!2026",
        },
        follow_redirects=True,
    )
    assert client.get(f"/requests/{tracking_no}").status_code == 403
    assert client.get(f"/api/my-requests/{tracking_no}").status_code == 403
    assert client.get(f"/uploads/{photo_name}").status_code == 403
    assert client.get("/staff").status_code == 403
    assert client.get(f"/staff/requests/{tracking_no}").status_code == 403

    # 9. Fresh test client (simulating another device / browser refresh) verifies data persistence
    fresh_client = app.test_client()
    login_page = fresh_client.get("/login")
    csrf = extract_csrf(login_page.data)
    fresh_client.post(
        "/login",
        data={
            "csrf_token": csrf,
            "portal": "student",
            "email": "aarav@campus.edu",
            "password": "StudentPass!2026",
        },
        follow_redirects=True,
    )
    persisted = fresh_client.get(f"/requests/{tracking_no}")
    assert persisted.status_code == 200
    assert b"PUBLIC_STAFF_UPDATE" in persisted.data
    assert b"STUDENT_FOLLOWUP" in persisted.data

    # 10. Sign out and confirm protected pages require authentication
    csrf = extract_csrf(persisted.data)
    fresh_client.post("/logout", data={"csrf_token": csrf}, follow_redirects=True)

    for protected in ["/my-requests", "/requests/new", f"/requests/{tracking_no}", "/staff", f"/staff/requests/{tracking_no}"]:
        unauth = fresh_client.get(protected)
        assert unauth.status_code == 302
        assert "/login" in unauth.headers["Location"]


def test_sla_overdue_sorting_and_metrics(app):
    with app.app_context():
        seed_result = seed_demo_data()
        assert seed_result["created_users"] >= 4
        assert seed_result["created_requests"] >= 6

        # Idempotent re-run creates 0 duplicates
        second_run = seed_demo_data()
        assert second_run["created_users"] == 0
        assert second_run["created_requests"] == 0

        all_reqs = MaintenanceRequest.query.all()
        metrics = compute_metrics(all_reqs)
        assert metrics["total_requests"] == 6
        assert metrics["demo_requests"] == 6
        assert metrics["resolved_requests"] == 2
        assert metrics["open_requests"] == 4
        assert metrics["overdue_requests"] >= 1
        assert metrics["median_first_response_seconds"] is not None
        assert metrics["median_resolution_seconds"] is not None

        # Verify sorting puts safety/high-urgency unresolved first, then older unresolved, then resolved
        sorted_reqs = sorted(all_reqs, key=priority_sort_key)
        assert sorted_reqs[0].category == "safety"
        assert sorted_reqs[-1].status == "Resolved"

        # Verify overdue rule for safety/high > 4h without first response
        now = utcnow()
        safety_req = MaintenanceRequest.query.filter_by(tracking_number="HD-2026-0001").first()
        is_over, reason = evaluate_overdue(safety_req, now)
        assert is_over is True
        assert "4h" in reason

        # Resolved request is never overdue
        resolved_req = MaintenanceRequest.query.filter_by(tracking_number="HD-2026-0005").first()
        is_over_res, _ = evaluate_overdue(resolved_req, now + timedelta(days=30))
        assert is_over_res is False


def test_staff_invite_setup_requires_valid_code(app, client):
    setup_page = client.get("/staff/setup")
    assert setup_page.status_code == 200
    csrf = extract_csrf(setup_page.data)

    bad = client.post(
        "/staff/setup",
        data={
            "csrf_token": csrf,
            "invite_code": "WRONG-CODE",
            "full_name": "Fake Staff",
            "staff_title": "Warden",
            "email": "fake@test.edu",
            "password": "Password!2026",
            "confirm_password": "Password!2026",
        },
    )
    assert bad.status_code == 200
    assert b"Invalid administrator invite code" in bad.data

    good = client.post(
        "/staff/setup",
        data={
            "csrf_token": extract_csrf(bad.data),
            "invite_code": "INVITE-TEST-2026",
            "full_name": "Kiran Rao",
            "staff_title": "Assistant Warden",
            "email": "kiran@test.edu",
            "password": "Password!2026",
            "confirm_password": "Password!2026",
        },
        follow_redirects=True,
    )
    assert good.status_code == 200
    assert b"Shared Maintenance Queue" in good.data
