"""Application configuration and backend credential validation."""

from __future__ import annotations

import os
from pathlib import Path
from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent

PLACEHOLDER_SECRETS = {
    "",
    "replace-with-a-random-64-char-secret-key",
    "your-secret-key",
    "change-me",
    "secret",
}


def _env_bool(name: str, default: bool = False) -> bool:
    val = os.getenv(name)
    if val is None:
        return default
    return val.strip().lower() in {"1", "true", "yes", "on"}


def normalize_database_url(raw_url: str) -> str:
    """Normalize PostgreSQL URLs for SQLAlchemy + psycopg 3."""
    url = raw_url.strip()
    if url.startswith("postgres://"):
        return "postgresql+psycopg://" + url[len("postgres://") :]
    if url.startswith("postgresql://") and "+psycopg" not in url and "+psycopg2" not in url:
        return "postgresql+psycopg://" + url[len("postgresql://") :]
    return url


def check_backend_configuration(env_override: dict[str, str] | None = None) -> tuple[bool, list[str]]:
    """Verify that required backend database and secret key settings are configured."""
    missing: list[str] = []

    db_url = (
        env_override.get("DATABASE_URL")
        if env_override and "DATABASE_URL" in env_override
        else os.getenv("DATABASE_URL", "")
    ).strip()

    secret_key = (
        env_override.get("SECRET_KEY")
        if env_override and "SECRET_KEY" in env_override
        else os.getenv("SECRET_KEY", "")
    ).strip()

    if not db_url or "YOUR_PASSWORD" in db_url or "YOUR_PROJECT" in db_url:
        missing.append("DATABASE_URL")

    if not secret_key or secret_key.lower() in PLACEHOLDER_SECRETS or len(secret_key) < 16:
        missing.append("SECRET_KEY")

    return (len(missing) == 0, missing)


def load_app_config(test_config: dict | None = None) -> dict:
    """Load environment configuration from .env and process environment."""
    if test_config is None:
        load_dotenv(BASE_DIR / ".env", override=False)

    override_map = {}
    if test_config:
        if "SQLALCHEMY_DATABASE_URI" in test_config:
            override_map["DATABASE_URL"] = str(test_config["SQLALCHEMY_DATABASE_URI"])
        if "SECRET_KEY" in test_config:
            override_map["SECRET_KEY"] = str(test_config["SECRET_KEY"])

    is_configured, missing_vars = check_backend_configuration(override_map or None)

    raw_db_url = override_map.get("DATABASE_URL") or os.getenv("DATABASE_URL", "")
    db_uri = normalize_database_url(raw_db_url) if raw_db_url else "sqlite:///:memory:"

    secret_key = override_map.get("SECRET_KEY") or os.getenv("SECRET_KEY", "")
    if not secret_key:
        # Ephemeral fallback solely so Flask can render the setup_required page safely.
        secret_key = "unconfigured-ephemeral-key"

    upload_dir = Path(os.getenv("UPLOAD_FOLDER", str(BASE_DIR / "uploads")))
    if not upload_dir.is_absolute():
        upload_dir = (BASE_DIR / upload_dir).resolve()

    cfg = {
        "BACKEND_CONFIGURED": is_configured,
        "MISSING_ENV_VARS": missing_vars,
        "SECRET_KEY": secret_key,
        "SQLALCHEMY_DATABASE_URI": db_uri,
        "SQLALCHEMY_TRACK_MODIFICATIONS": False,
        "SQLALCHEMY_ENGINE_OPTIONS": {"pool_pre_ping": True},
        "STAFF_INVITE_CODE": os.getenv("STAFF_INVITE_CODE", "").strip(),
        "UPLOAD_FOLDER": str(upload_dir),
        "MAX_CONTENT_LENGTH": 4 * 1024 * 1024,  # 4 MB max multipart payload
        "SESSION_COOKIE_HTTPONLY": True,
        "SESSION_COOKIE_SAMESITE": "Lax",
        "SESSION_COOKIE_SECURE": _env_bool("COOKIE_SECURE", False),
    }

    if test_config:
        cfg.update(test_config)
        # Re-evaluate configuration status if explicit test_config passed
        if "BACKEND_CONFIGURED" not in test_config:
            ok, missing = check_backend_configuration(
                {
                    "DATABASE_URL": cfg.get("SQLALCHEMY_DATABASE_URI", ""),
                    "SECRET_KEY": cfg.get("SECRET_KEY", ""),
                }
            )
            cfg["BACKEND_CONFIGURED"] = ok
            cfg["MISSING_ENV_VARS"] = missing
        if not cfg.get("SQLALCHEMY_DATABASE_URI"):
            cfg["SQLALCHEMY_DATABASE_URI"] = "sqlite:///:memory:"
        if not cfg.get("SECRET_KEY"):
            cfg["SECRET_KEY"] = "unconfigured-ephemeral-key"

    return cfg
