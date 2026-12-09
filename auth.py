"""Authentication routes: student registration, student/staff sign-in, invite-gated staff setup, sign-out."""

from __future__ import annotations

import re
import secrets

from flask import (
    Blueprint,
    current_app,
    flash,
    g,
    redirect,
    render_template,
    request,
    url_for,
)

from app.models import HOSTEL_BLOCKS, User, db
from app.routes.main import is_safe_next_url
from app.security import hash_password, login_user, logout_user, verify_password

auth_bp = Blueprint("auth", __name__)

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


@auth_bp.route("/register", methods=["GET", "POST"])
def register():
    """Public registration strictly for student accounts only."""
    if g.current_user is not None:
        return redirect(
            url_for("staff.dashboard")
            if g.current_user.is_staff
            else url_for("student.my_requests")
        )

    errors: dict[str, str] = {}
    form_data = {
        "full_name": "",
        "email": "",
        "hostel_block": "",
        "room_number": "",
    }

    if request.method == "POST":
        full_name = request.form.get("full_name", "").strip()
        email = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")
        hostel_block = request.form.get("hostel_block", "").strip()
        room_number = request.form.get("room_number", "").strip()

        form_data = {
            "full_name": full_name,
            "email": email,
            "hostel_block": hostel_block,
            "room_number": room_number,
        }

        if len(full_name) < 2 or len(full_name) > 120:
            errors["full_name"] = "Please enter your full name (2–120 characters)."
        if not EMAIL_RE.match(email):
            errors["email"] = "Please enter a valid email address."
        if hostel_block not in HOSTEL_BLOCKS:
            errors["hostel_block"] = "Please select a valid hostel block."
        if not room_number or len(room_number) > 30:
            errors["room_number"] = "Please enter your room number (up to 30 characters)."
        if len(password) < 8:
            errors["password"] = "Password must be at least 8 characters long."
        if password != confirm_password:
            errors["confirm_password"] = "Passwords do not match."

        if not errors and User.query.filter_by(email=email).first() is not None:
            errors["email"] = "An account with this email already exists. Please sign in instead."

        if not errors:
            # Role is strictly hardcoded to 'student' regardless of any request payload.
            student = User(
                full_name=full_name,
                email=email,
                password_hash=hash_password(password),
                role="student",
                hostel_block=hostel_block,
                room_number=room_number,
                is_demo=False,
            )
            db.session.add(student)
            db.session.commit()

            login_user(student)
            flash(
                f"Welcome to Hostel Helpdesk, {student.full_name}! Your student account is ready.",
                "success",
            )
            return redirect(url_for("student.my_requests"))

        flash("Please fix the highlighted fields below.", "error")

    return render_template(
        "auth/register.html",
        blocks=HOSTEL_BLOCKS,
        errors=errors,
        form_data=form_data,
    )


@auth_bp.route("/login", methods=["GET", "POST"])
def login():
    """Sign in for students and authorized staff."""
    if g.current_user is not None:
        return redirect(
            url_for("staff.dashboard")
            if g.current_user.is_staff
            else url_for("student.my_requests")
        )

    portal = request.args.get("portal") or request.form.get("portal") or "student"
    if portal not in {"student", "staff"}:
        portal = "student"

    next_url = request.args.get("next") or request.form.get("next") or ""
    email_val = ""

    if request.method == "POST":
        email_val = request.form.get("email", "").strip().lower()
        password = request.form.get("password", "")

        if not email_val or not password:
            flash("Please enter both your email address and password.", "error")
            return render_template(
                "auth/login.html",
                portal=portal,
                email_val=email_val,
                next_url=next_url,
            )

        user = User.query.filter_by(email=email_val).first()
        if user is None or not verify_password(user.password_hash, password):
            flash("Invalid email or password. Please check your credentials and try again.", "error")
            return render_template(
                "auth/login.html",
                portal=portal,
                email_val=email_val,
                next_url=next_url,
            )

        if portal == "staff" and not user.is_staff:
            flash(
                "This account is a student account and cannot access the Staff Portal.",
                "error",
            )
            return render_template(
                "auth/login.html",
                portal="staff",
                email_val=email_val,
                next_url=next_url,
            )

        login_user(user)
        flash(f"Signed in as {user.full_name}.", "success")

        if is_safe_next_url(next_url):
            if user.is_staff or not next_url.startswith("/staff"):
                return redirect(next_url)

        return redirect(
            url_for("staff.dashboard") if user.is_staff else url_for("student.my_requests")
        )

    return render_template(
        "auth/login.html",
        portal=portal,
        email_val=email_val,
        next_url=next_url,
    )


@auth_bp.route("/staff/setup", methods=["GET", "POST"])
def staff_setup():
    """Administrator-invite-gated staff onboarding (disabled unless STAFF_INVITE_CODE is set)."""
    if g.current_user is not None:
        return redirect(
            url_for("staff.dashboard")
            if g.current_user.is_staff
            else url_for("student.my_requests")
        )

    configured_code = current_app.config.get("STAFF_INVITE_CODE", "")
    invite_enabled = bool(configured_code)
    errors: dict[str, str] = {}
    form_data = {"full_name": "", "email": "", "staff_title": ""}

    if request.method == "POST":
        if not invite_enabled:
            flash("Web-based staff onboarding is disabled. Use the CLI command instead.", "error")
            return render_template(
                "auth/staff_invite.html",
                invite_enabled=False,
                errors=errors,
                form_data=form_data,
            ), 403

        invite_code = request.form.get("invite_code", "").strip()
        full_name = request.form.get("full_name", "").strip()
        email = request.form.get("email", "").strip().lower()
        staff_title = request.form.get("staff_title", "").strip()
        password = request.form.get("password", "")
        confirm_password = request.form.get("confirm_password", "")

        form_data = {
            "full_name": full_name,
            "email": email,
            "staff_title": staff_title,
        }

        if not invite_code or not secrets.compare_digest(invite_code, configured_code):
            errors["invite_code"] = "Invalid administrator invite code."
        if len(full_name) < 2 or len(full_name) > 120:
            errors["full_name"] = "Please enter your full name (2–120 characters)."
        if not EMAIL_RE.match(email):
            errors["email"] = "Please enter a valid email address."
        if len(staff_title) < 2 or len(staff_title) > 80:
            errors["staff_title"] = "Please enter your staff role or title (e.g. Hostel Warden)."
        if len(password) < 8:
            errors["password"] = "Password must be at least 8 characters long."
        if password != confirm_password:
            errors["confirm_password"] = "Passwords do not match."
        if not errors and User.query.filter_by(email=email).first() is not None:
            errors["email"] = "An account with this email already exists."

        if not errors:
            staff = User(
                full_name=full_name,
                email=email,
                password_hash=hash_password(password),
                role="staff",
                staff_title=staff_title,
                is_demo=False,
            )
            db.session.add(staff)
            db.session.commit()
            login_user(staff)
            flash(f"Staff account created. Welcome, {staff.full_name}!", "success")
            return redirect(url_for("staff.dashboard"))

        flash("Could not create staff account. Please check the errors below.", "error")

    return render_template(
        "auth/staff_invite.html",
        invite_enabled=invite_enabled,
        errors=errors,
        form_data=form_data,
    )


@auth_bp.route("/logout", methods=["POST"])
def logout():
    """Sign out the current user."""
    logout_user()
    flash("You have been signed out securely.", "info")
    return redirect(url_for("main.index"))
