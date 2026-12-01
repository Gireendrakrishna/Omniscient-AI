"""
HTTP Middleware Layer (backend/middleware.py)
Two Starlette `BaseHTTPMiddleware` components:

1. RequestContextMiddleware
   - Request ID generation & propagation (`X-Request-ID`)
   - Execution latency tracking (`X-Process-Time-Ms`)
   - Security response headers (`X-Content-Type-Options`, `X-Frame-Options`, `Referrer-Policy`)
   - Centralized handling of unexpected exceptions (HTTP 500)

2. RateLimitMiddleware
   - Sliding-window limiter per client IP (stricter bucket for login / signup brute-force protection)
   - Returns HTTP 429 with `Retry-After` and `X-RateLimit-*` headers
"""

from collections import defaultdict, deque
import logging
import time
from typing import Deque, Dict, Tuple
import uuid

from fastapi import Request, status
from fastapi.responses import JSONResponse
from starlette.middleware.base import BaseHTTPMiddleware

logger = logging.getLogger("omniscient.middleware")


class RequestContextMiddleware(BaseHTTPMiddleware):
    """Attaches request tracing, timing metrics, and security headers to every HTTP response."""

    async def dispatch(self, request: Request, call_next):
        request_id = request.headers.get("X-Request-ID") or str(uuid.uuid4())[:8]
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
        logger.info(
            "[%s] %s %s -> %s (%.2f ms)",
            request_id,
            request.method,
            request.url.path,
            response.status_code,
            duration_ms,
        )
        return response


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
