"""
HTTP Middleware Layer (backend/middleware.py)
Three Starlette `BaseHTTPMiddleware` components executed in strict order:
  CORS -> RateLimitMiddleware -> AuthenticationMiddleware -> RequestContextMiddleware -> Route

1. RequestContextMiddleware
   - Generates/propagates `X-Request-ID`, measures `X-Process-Time-Ms`
   - Adds security response headers (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`)
   - Logs method, path, status, and duration WITHOUT logging tokens, cookies, or request bodies
   - Centralizes unhandled exceptions as HTTP 500 JSON

2. AuthenticationMiddleware
   - Verifies `Authorization: Bearer <JWT>` once per request before route handlers run
   - Immediately rejects malformed, tampered, or expired tokens with HTTP 401
   - Populates `request.state.user_id` and `request.state.is_authenticated`

3. RateLimitMiddleware
   - Sliding-window per-IP rate limiter (stricter bucket on login/signup)
   - Returns HTTP 429 with `Retry-After` and `X-RateLimit-*` headers
"""

from collections import defaultdict, deque
import logging
import time
from typing import Deque, Dict, Tuple
import uuid

from fastapi import HTTPException, Request, status
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

from security import user_id_from_authorization

logger = logging.getLogger("omniscient.middleware")


class RequestContextMiddleware(BaseHTTPMiddleware):
    """Attaches request tracing, timing metrics, and security headers to every HTTP response."""

    async def dispatch(self, request: Request, call_next):
        request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())[:8]
        request.state.request_id = request_id
        start = time.perf_counter()

        try:
            response = await call_next(request)
        except Exception as exc:
            logger.exception(
                "Unhandled error [%s] %s %s: %s",
                request_id,
                request.method,
                request.url.path,
                exc,
            )
            return JSONResponse(
                status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
                content={"detail": "Internal server error", "request_id": request_id},
            )

        duration_ms = round((time.perf_counter() - start) * 1000, 2)
        response.headers["X-Request-ID"] = request_id
        response.headers["X-Process-Time-Ms"] = str(duration_ms)
        response.headers["X-Content-Type-Options"] = "nosniff"
        response.headers["X-Frame-Options"] = "DENY"
        response.headers["Referrer-Policy"] = "no-referrer"
        # Intentionally log only method, path, status, and latency — never headers/tokens/bodies
        logger.info(
            "[%s] %s %s -> %s (%.2f ms)",
            request_id,
            request.method,
            request.url.path,
            response.status_code,
            duration_ms,
        )
        return response


class AuthenticationMiddleware(BaseHTTPMiddleware):
    """Verifies Bearer JWT once per incoming request and populates `request.state`."""

    PUBLIC_PATHS = ("/api/health", "/api/auth/login", "/api/auth/signup", "/docs", "/openapi.json")

    async def dispatch(self, request: Request, call_next):
        request.state.user_id = None
        request.state.is_authenticated = False

        if request.method == "OPTIONS" or request.url.path.startswith(self.PUBLIC_PATHS):
            return await call_next(request)

        auth_header = request.headers.get("Authorization")
        if auth_header:
            try:
                uid = user_id_from_authorization(auth_header)
                request.state.user_id = uid
                request.state.is_authenticated = bool(uid)
            except HTTPException as exc:
                return JSONResponse(
                    status_code=exc.status_code,
                    content={"detail": exc.detail},
                    headers=exc.headers or {},
                )

        return await call_next(request)


class RateLimitMiddleware(BaseHTTPMiddleware):
    """In-memory sliding-window rate limiter (per client IP and bucket)."""

    AUTH_PATHS = ("/api/auth/login", "/api/auth/signup")
    EXEMPT_PATHS = ("/api/health", "/docs", "/openapi.json")

    def __init__(self, app, limit_per_minute: int = 240, auth_limit_per_minute: int = 10, window_seconds: int = 60):
        super().__init__(app)
        self.limit_per_minute = limit_per_minute
        self.auth_limit_per_minute = auth_limit_per_minute
        self.window_seconds = window_seconds
        self._hits: Dict[Tuple[str, str], Deque[float]] = defaultdict(deque)

    def _bucket(self, path: str) -> Tuple[str, int]:
        if path in self.AUTH_PATHS:
            return "auth", self.auth_limit_per_minute
        return "api", self.limit_per_minute

    async def dispatch(self, request: Request, call_next):
        path = request.url.path
        if request.method == "OPTIONS" or path.startswith(self.EXEMPT_PATHS):
            return await call_next(request)

        client_ip = request.client.host if request.client else "unknown"
        bucket, limit = self._bucket(path)
        now = time.monotonic()
        window = self._hits[(client_ip, bucket)]

        while window and now - window[0] >= self.window_seconds:
            window.popleft()

        if len(window) >= limit:
            retry_after = max(1, int(self.window_seconds - (now - window[0])))
            return JSONResponse(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS,
                content={"detail": f"Too many requests. Try again in {retry_after}s."},
                headers={
                    "Retry-After": str(retry_after),
                    "X-RateLimit-Limit": str(limit),
                    "X-RateLimit-Remaining": "0",
                },
            )

        window.append(now)
        response = await call_next(request)
        response.headers["X-RateLimit-Limit"] = str(limit)
        response.headers["X-RateLimit-Remaining"] = str(max(0, limit - len(window)))
        return response
