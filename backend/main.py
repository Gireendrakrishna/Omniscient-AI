"""
OMNISCIENT AI — Main FastAPI Server (backend/main.py)
Wires together: validated settings, middleware stack, centralized error handlers,
RESTful routers, SQL (PostgreSQL / SQLite) and NoSQL (MongoDB) persistence layers.
"""

from contextlib import asynccontextmanager
from typing import Any, Dict
from fastapi import FastAPI, status
from fastapi.middleware.cors import CORSMiddleware

from code_review.router import router as code_review_router
from config import get_api_key_settings
from database import get_db_engine_info, init_db
from document_rag.router import router as document_rag_router
from edtech.router import router as edtech_router
from errors import register_exception_handlers
from general_assistant.router import router as general_router
from image_generation.router import router as image_router
from middleware import RateLimitMiddleware, RequestContextMiddleware
from settings import get_settings
from web_research.router import router as research_router

settings = get_settings()  # validates every environment variable once, at startup


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    yield


app = FastAPI(
    title="OMNISCIENT AI — Modular Multi-Agent Platform & EdTech LMS",
    version="2.1.0",
    lifespan=lifespan,
)

register_exception_handlers(app)

# Middleware stack (the LAST one added is the OUTERMOST, so CORS wraps even 429/500 responses):
#   CORS -> RateLimit -> RequestContext (id, timing, security headers) -> route handler
app.add_middleware(RequestContextMiddleware)
app.add_middleware(
    RateLimitMiddleware,
    limit_per_minute=settings.rate_limit_per_minute,
    auth_limit_per_minute=settings.auth_rate_limit_per_minute,
)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type", "X-Request-ID"],
    expose_headers=["X-Request-ID", "X-Process-Time-Ms", "X-RateLimit-Remaining", "Retry-After", "Location"],
)

app.include_router(general_router)
app.include_router(code_review_router)
app.include_router(edtech_router)
app.include_router(image_router)
app.include_router(document_rag_router)
app.include_router(research_router)


@app.get("/api/health", status_code=status.HTTP_200_OK)
async def health_check() -> Dict[str, Any]:
    s = get_api_key_settings()
    return {
        "status": "healthy",
        "platform": "OMNISCIENT AI",
        "environment": settings.app_env,
        "providers": {
            "llm": {
                "provider": s["active_llm_provider"].upper(),
                "model": s["groq_model"] if s["active_llm_provider"] == "groq" else s["gemini_model"],
                "configured": True,
            },
            "sql_database": get_db_engine_info(),
            "nosql_mongodb": {
                "engine": "mongodb" if settings.mongodb_uri else "mongo-schema-local",
                "driver": "pymongo",
            },
        },
    }
