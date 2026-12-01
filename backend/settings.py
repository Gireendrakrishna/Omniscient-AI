"""
Validated Environment Settings (backend/settings.py)
Single source of truth for every environment variable the backend reads.
- Secrets live ONLY in `.env` (git-ignored); `.env.example` documents each variable.
- Values are validated once at startup (fail fast in production, safe defaults in dev).
- A missing JWT_SECRET is generated once and persisted to `.env` so tokens survive restarts.
"""

from dataclasses import dataclass
from functools import lru_cache
import logging
import secrets
from typing import List

from config import ENV_FILE, get_env

logger = logging.getLogger("omniscient.settings")


@dataclass(frozen=True)
class Settings:
    app_env: str
    jwt_secret: str
    jwt_expire_minutes: int
    cors_origins: List[str]
    rate_limit_per_minute: int
    auth_rate_limit_per_minute: int
    database_url: str
    mongodb_uri: str
    mongodb_db_name: str

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"


def _read_int(key: str, default: int, minimum: int = 1) -> int:
    raw = get_env(key, str(default))
    try:
        value = int(raw)
    except ValueError:
        raise RuntimeError(f"Environment variable {key} must be an integer, got '{raw}'.")
    if value < minimum:
        raise RuntimeError(f"Environment variable {key} must be >= {minimum}, got {value}.")
    return value


def _ensure_jwt_secret() -> str:
    """Return JWT_SECRET, generating + persisting one to .env for local development."""
    secret = get_env("JWT_SECRET")
    if secret and len(secret) >= 32:
        return secret

    if get_env("APP_ENV", "development").lower() == "production":
        raise RuntimeError("JWT_SECRET (>= 32 chars) is required when APP_ENV=production.")

    secret = secrets.token_urlsafe(48)
    lines = ENV_FILE.read_text(encoding="utf-8").splitlines() if ENV_FILE.exists() else []
    lines = [ln for ln in lines if not ln.strip().startswith("JWT_SECRET=")]
    lines.append(f"JWT_SECRET={secret}")
    ENV_FILE.write_text("\n".join(lines) + "\n", encoding="utf-8")
    import os

    os.environ["JWT_SECRET"] = secret
    logger.warning("JWT_SECRET was missing; generated a development secret and saved it to .env")
    return secret


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    app_env = get_env("APP_ENV", "development").lower()
    if app_env not in {"development", "production", "test"}:
        raise RuntimeError("APP_ENV must be one of: development, production, test.")

    database_url = get_env("DATABASE_URL")
    if database_url and not database_url.startswith(("postgres://", "postgresql://")):
        raise RuntimeError("DATABASE_URL must start with postgresql:// (leave empty to use SQLite).")

    mongodb_uri = get_env("MONGODB_URI")
    if mongodb_uri and not mongodb_uri.startswith(("mongodb://", "mongodb+srv://")):
        raise RuntimeError("MONGODB_URI must start with mongodb:// or mongodb+srv://.")

    origins_raw = get_env("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173")
    origins = [o.strip() for o in origins_raw.split(",") if o.strip()]
    if app_env == "production" and "*" in origins:
        raise RuntimeError("CORS_ORIGINS must not contain '*' in production.")

    return Settings(
        app_env=app_env,
        jwt_secret=_ensure_jwt_secret(),
        jwt_expire_minutes=_read_int("JWT_EXPIRE_MINUTES", 1440),
        cors_origins=origins,
        rate_limit_per_minute=_read_int("RATE_LIMIT_PER_MINUTE", 240),
        auth_rate_limit_per_minute=_read_int("AUTH_RATE_LIMIT_PER_MINUTE", 10),
        database_url=database_url,
        mongodb_uri=mongodb_uri,
        mongodb_db_name=get_env("MONGODB_DB_NAME", "omniscient_ai"),
    )
