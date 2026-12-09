"""Authentication, role-based access control, CSRF protection, and safe photo upload helpers."""

from __future__ import annotations

import os
import secrets
import uuid
from functools import wraps
from pathlib import Path
from typing import Callable

from flask import (
    abort,
    current_app,
    flash,
    g,
    jsonify,
    redirect,
    request,
    session,
    url_for,
)
from PIL import Image, UnidentifiedImageError
from werkzeug.security import check_password_hash, generate_password_hash

from app.models import User, db

ALLOWED_IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp", ".gif"}
MAX_IMAGE_BYTES = 3 * 1024 * 1024  # 3 MB


def hash_password(plain_password: str) -> str:
    """Hash password using Werkzeug's strong salted scrypt/pbkdf2 algorithm."""
    return generate_password_hash(plain_password)


def verify_password(password_hash: str, plain_password: str) -> bool:
    """Verify a plaintext password against a stored password hash."""
    return check_password_hash(password_hash, plain_password)


def get_csrf_token() -> str:
    """Return or create the per-session CSRF token."""
    token = session.get("_csrf_token")
    if not token:
        token = secrets.token_urlsafe(32)
        session["_csrf_token"] = token
    return token


def validate_csrf() -> None:
    """Reject state-changing requests missing a valid CSRF token."""
    if request.method in {"GET", "HEAD", "OPTIONS", "TRACE"}:
        return
    expected = session.get("_csrf_token")
    provided = request.form.get("csrf_token") or request.headers.get("X-CSRF-Token")
    if not expected or not provided or not secrets.compare_digest(expected, provided):
        abort(403, description="Invalid or missing security token. Please refresh and try again.")


def load_current_user() -> None:
    """Load the authenticated user into flask.g for the active request."""
    g.current_user = None
    if not current_app.config.get("BACKEND_CONFIGURED", False):
        return
    user_id = session.get("user_id")
    if not user_id:
        return
    user = db.session.get(User, user_id)
    if user is None:
        session.clear()
        return
    g.current_user = user


def login_user(user: User) -> None:
    """Establish an authenticated session while preserving CSRF continuity cleanly."""
    session.clear()
    session["user_id"] = user.id
    session["user_role"] = user.role
    session["_csrf_token"] = secrets.token_urlsafe(32)


def logout_user() -> None:
    """Terminate the current authenticated session."""
    session.clear()


def _wants_json() -> bool:
    return request.path.startswith("/api/") or request.accept_mimetypes.best == "application/json"


def login_required(view: Callable) -> Callable:
    """Require an authenticated user on a route."""

    @wraps(view)
    def wrapped(*args, **kwargs):
        if g.get("current_user") is None:
            if _wants_json():
                return jsonify({"error": "Authentication required."}), 401
            flash("Please sign in to access that page.", "warning")
            return redirect(url_for("auth.login", next=request.full_path.rstrip("?")))
        return view(*args, **kwargs)

    return wrapped


def role_required(*roles: str) -> Callable:
    """Require both authentication and one of the specified roles."""

    def decorator(view: Callable) -> Callable:
        @wraps(view)
        def wrapped(*args, **kwargs):
            user = g.get("current_user")
            if user is None:
                if _wants_json():
                    return jsonify({"error": "Authentication required."}), 401
                flash("Please sign in to continue.", "warning")
                return redirect(url_for("auth.login", next=request.full_path.rstrip("?")))
            if user.role not in roles:
                if _wants_json():
                    return jsonify({"error": "You do not have permission to access this resource."}), 403
                abort(403)
            return view(*args, **kwargs)

        return wrapped

    return decorator


def save_validated_photo(file_storage) -> tuple[str | None, str | None]:
    """
    Validate and save an optional uploaded image.
    Returns (saved_filename, error_message).
    """
    if not file_storage or not file_storage.filename:
        return None, None

    ext = Path(file_storage.filename).suffix.lower()
    if ext not in ALLOWED_IMAGE_EXTENSIONS:
        return None, "Photo must be a PNG, JPG, JPEG, WEBP, or GIF image."

    file_storage.stream.seek(0, os.SEEK_END)
    size = file_storage.stream.tell()
    file_storage.stream.seek(0)

    if size <= 0:
        return None, "Uploaded photo file is empty."
    if size > MAX_IMAGE_BYTES:
        return None, "Photo size must be 3 MB or smaller."

    try:
        img = Image.open(file_storage.stream)
        img.verify()
    except (UnidentifiedImageError, Exception):
        return None, "Uploaded file could not be verified as a valid image."

    file_storage.stream.seek(0)
    upload_dir = Path(current_app.config["UPLOAD_FOLDER"])
    upload_dir.mkdir(parents=True, exist_ok=True)

    safe_name = f"{uuid.uuid4().hex}{ext}"
    dest = upload_dir / safe_name
    file_storage.save(dest)
    return safe_name, None
