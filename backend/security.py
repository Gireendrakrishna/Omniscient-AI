"""
Authentication Security (backend/security.py)
- Password hashing with bcrypt (salted, adaptive cost) + transparent upgrade of legacy SHA-256 hashes.
- Signed, expiring JWT access tokens (HS256) using JWT_SECRET from the environment.
- Helper that resolves the caller from an `Authorization: Bearer <token>` header.
"""

from datetime import datetime, timedelta, timezone
import hashlib
import hmac
from typing import Optional, Tuple

import bcrypt
import jwt
from fastapi import HTTPException, status

from settings import get_settings

JWT_ALGORITHM = "HS256"
_BCRYPT_MAX_BYTES = 72


def hash_password(password: str) -> str:
    raw = (password or "").encode("utf-8")[:_BCRYPT_MAX_BYTES]
    return bcrypt.hashpw(raw, bcrypt.gensalt(rounds=12)).decode("utf-8")


def verify_password(password: str, stored_hash: str) -> Tuple[bool, bool]:
    """Return (is_valid, needs_rehash). Legacy unsalted SHA-256 hashes are still accepted once."""
    if not stored_hash or not password:
        return False, False
    raw = password.encode("utf-8")
    if stored_hash.startswith("$2"):
        try:
            return bcrypt.checkpw(raw[:_BCRYPT_MAX_BYTES], stored_hash.encode("utf-8")), False
        except ValueError:
            return False, False
    legacy = hashlib.sha256(raw).hexdigest()
    ok = hmac.compare_digest(legacy, stored_hash)
    return ok, ok


def create_access_token(user_id: str) -> str:
    settings = get_settings()
    now = datetime.now(timezone.utc)
    payload = {
        "sub": user_id,
        "iat": now,
        "exp": now + timedelta(minutes=settings.jwt_expire_minutes),
    }
    return jwt.encode(payload, settings.jwt_secret, algorithm=JWT_ALGORITHM)


def decode_access_token(token: str) -> str:
    payload = jwt.decode(token, get_settings().jwt_secret, algorithms=[JWT_ALGORITHM])
    subject = payload.get("sub")
    if not subject:
        raise jwt.InvalidTokenError("Token has no subject")
    return str(subject)


def user_id_from_authorization(authorization: Optional[str]) -> Optional[str]:
    """None when no credentials were sent; HTTP 401 when credentials are invalid or expired."""
    if not isinstance(authorization, str) or not authorization.strip():
        return None
    scheme, _, token = authorization.partition(" ")
    if scheme.lower() != "bearer" or not token.strip():
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authorization header must be 'Bearer <token>'.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    try:
        return decode_access_token(token.strip())
    except jwt.ExpiredSignatureError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Session expired. Please log in again.",
            headers={"WWW-Authenticate": "Bearer"},
        )
    except jwt.PyJWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid authentication token.",
            headers={"WWW-Authenticate": "Bearer"},
        )


def assert_resource_owner(resource_owner_id: str, actor_user_id: str, resource_name: str = "resource") -> None:
    """Enforce ownership authorization: raises HTTP 403 Forbidden if actor does not own the resource."""
    if resource_owner_id and actor_user_id and resource_owner_id != actor_user_id:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=f"You do not have permission to modify or delete this {resource_name}.",
        )
