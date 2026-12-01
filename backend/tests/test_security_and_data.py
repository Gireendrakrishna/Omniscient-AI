"""
Offline unit tests for the mandatory-concept features (no network, no real database touched):
bcrypt hashing, JWT auth, request validation, rate limiting, env validation,
SQL indexes / foreign keys / JOINs, and MongoDB-style note CRUD + aggregation.
"""

from datetime import datetime, timedelta, timezone
import sqlite3

import jwt
from fastapi import HTTPException
from fastapi.responses import JSONResponse
from pydantic import ValidationError
import pytest
from starlette.requests import Request

import database
import mongo_store
import security
import settings as settings_module
from general_assistant.router import (
    LoginRequest,
    SignupRequest,
    _resolve_user_from_header,
    api_login,
    api_signup,
)
from middleware import RateLimitMiddleware, RequestContextMiddleware


def run(coro):
    try:
        while True:
            coro.send(None)
    except StopIteration as stop:
        return stop.value


def make_request(path="/api/notes", ip="10.0.0.1"):
    scope = {
        "type": "http",
        "method": "GET",
        "path": path,
        "headers": [],
        "query_string": b"",
        "client": (ip, 5000),
        "server": ("127.0.0.1", 8000),
        "scheme": "http",
    }
    return Request(scope)


async def ok_next(_request):
    return JSONResponse({"ok": True})


@pytest.fixture
def env(monkeypatch):
    monkeypatch.setenv("JWT_SECRET", "x" * 48)
    monkeypatch.setenv("DATABASE_URL", "")
    monkeypatch.setenv("MONGODB_URI", "")
    settings_module.get_settings.cache_clear()
    yield monkeypatch
    settings_module.get_settings.cache_clear()


@pytest.fixture
def temp_db(env, tmp_path):
    env.setattr(database, "DB_PATH", tmp_path / "test.db")
    database.init_db()
    return tmp_path / "test.db"


# ------------------------------------------------------------------ security
def test_bcrypt_hashing_and_legacy_upgrade(env):
    hashed = security.hash_password("Secret123")
    assert hashed.startswith("$2") and hashed != "Secret123"
    assert security.verify_password("Secret123", hashed) == (True, False)
    assert security.verify_password("wrong", hashed) == (False, False)

    import hashlib

    legacy = hashlib.sha256(b"Secret123").hexdigest()
    assert security.verify_password("Secret123", legacy) == (True, True)  # valid, needs rehash
    assert security.verify_password("nope", legacy) == (False, False)


def test_jwt_roundtrip_expiry_and_tampering(env):
    token = security.create_access_token("u-1")
    assert security.user_id_from_authorization(f"Bearer {token}") == "u-1"
    assert security.user_id_from_authorization(None) is None

    expired = jwt.encode(
        {"sub": "u-1", "exp": datetime.now(timezone.utc) - timedelta(minutes=1)}, "x" * 48, algorithm="HS256"
    )
    for bad in (f"Bearer {expired}", f"Bearer {token}x", "Token abc", "Bearer"):
        with pytest.raises(HTTPException) as exc:
            security.user_id_from_authorization(bad)
        assert exc.value.status_code == 401


# ---------------------------------------------------------------- validation
def test_request_validation_rules():
    with pytest.raises(ValidationError):
        SignupRequest(full_name="Al", email="not-an-email", password="Abcdef12")
    with pytest.raises(ValidationError):
        SignupRequest(full_name="Alex", email="a@b.co", password="short1")
    with pytest.raises(ValidationError):
        SignupRequest(full_name="Alex", email="a@b.co", password="onlyletters")
    assert SignupRequest(full_name="Alex", email=" A@B.co ", password="Abcdef12").email == "a@b.co"
    with pytest.raises(ValidationError):
        LoginRequest(email="a@b.co", password="")


def test_env_validation_fails_fast(env):
    env.setenv("DATABASE_URL", "mysql://bad")
    settings_module.get_settings.cache_clear()
    with pytest.raises(RuntimeError):
        settings_module.get_settings()
    env.setenv("DATABASE_URL", "")
    env.setenv("RATE_LIMIT_PER_MINUTE", "abc")
    settings_module.get_settings.cache_clear()
    with pytest.raises(RuntimeError):
        settings_module.get_settings()


# ---------------------------------------------------------------- middleware
def test_rate_limit_returns_429_with_retry_after():
    mw = RateLimitMiddleware(app=None, limit_per_minute=2, auth_limit_per_minute=1)
    assert run(mw.dispatch(make_request(), ok_next)).status_code == 200
    assert run(mw.dispatch(make_request(), ok_next)).status_code == 200
    blocked = run(mw.dispatch(make_request(), ok_next))
    assert blocked.status_code == 429
    assert "Retry-After" in blocked.headers
    # a different client is not affected
    assert run(mw.dispatch(make_request(ip="10.0.0.2"), ok_next)).status_code == 200
    # auth endpoints use the stricter bucket
    assert run(mw.dispatch(make_request("/api/auth/login"), ok_next)).status_code == 200
    assert run(mw.dispatch(make_request("/api/auth/login"), ok_next)).status_code == 429


def test_request_context_middleware_sets_headers():
    mw = RequestContextMiddleware(app=None)
    resp = run(mw.dispatch(make_request(), ok_next))
    assert resp.headers["X-Content-Type-Options"] == "nosniff"
    assert resp.headers["X-Frame-Options"] == "DENY"
    assert "X-Request-ID" in resp.headers and "X-Process-Time-Ms" in resp.headers


# --------------------------------------------------------------- auth + SQL
def test_signup_login_flow_and_status_codes(temp_db):
    created = run(api_signup(SignupRequest(full_name="Test User", email="t@x.io", password="Passw0rdX")))
    assert created["token_type"] == "bearer"
    user = _resolve_user_from_header(f"Bearer {created['access_token']}")
    assert user["email"] == "t@x.io"

    with pytest.raises(HTTPException) as dup:  # duplicate account -> 409 Conflict
        run(api_signup(SignupRequest(full_name="Test User", email="T@x.io", password="Passw0rdX")))
    assert dup.value.status_code == 409

    with pytest.raises(HTTPException) as bad:  # wrong password -> 401 Unauthorized
        run(api_login(LoginRequest(email="t@x.io", password="WrongPass1")))
    assert bad.value.status_code == 401
    assert run(api_login(LoginRequest(email="t@x.io", password="Passw0rdX")))["user"]["id"] == user["id"]


def test_indexes_foreign_keys_and_joins(temp_db):
    conn = database.get_conn()
    index_names = {r["name"] for r in conn.execute("PRAGMA index_list(messages)").fetchall()}
    assert "idx_messages_conversation_created" in index_names

    with pytest.raises(sqlite3.IntegrityError):  # orphan message rejected by the FK
        conn.execute(
            "INSERT INTO messages (id, conversation_id, sender_role, content, created_at) VALUES ('m1','nope','user','hi','now')"
        )

    conn.execute("INSERT INTO conversations (id, user_id, title, updated_at) VALUES ('c1','u-default','T','now')")
    conn.execute("INSERT INTO messages (id, conversation_id, sender_role, content, created_at) VALUES ('m1','c1','user','hi','now')")
    row = conn.execute(
        """
        SELECT c.id, u.full_name AS author, COUNT(m.id) AS n
        FROM conversations c
        LEFT JOIN users u ON u.id = c.user_id
        LEFT JOIN messages m ON m.conversation_id = c.id
        GROUP BY c.id, u.full_name
        """
    ).fetchone()
    assert row["author"] == "Alex Rivera" and row["n"] == 1

    conn.execute("DELETE FROM conversations WHERE id = 'c1'")  # ON DELETE CASCADE removes messages
    assert conn.execute("SELECT COUNT(*) AS n FROM messages").fetchone()["n"] == 0
    conn.close()


# ----------------------------------------------------------------- mongo CRUD
def test_mongo_note_store_crud_search_and_aggregation(env, tmp_path):
    env.setattr(mongo_store, "MONGO_FALLBACK_FILE", tmp_path / "notes.json")
    store = mongo_store.MongoNoteStore()

    a = store.create_note("Indexes", "B-tree indexes speed up lookups", "code", ["SQL", "perf"], pinned=True)["note"]
    store.create_note("Closures", "A closure keeps lexical scope alive", "research", ["js", "perf"])
    assert a["tags"] == ["perf", "sql"] and a["metadata"]["word_count"] == 5

    listing = store.list_notes()
    assert listing["total"] == 2 and listing["notes"][0]["id"] == a["id"]  # pinned first
    assert store.list_notes(query="closure")["total"] == 1
    assert store.list_notes(tag="perf", limit=1)["notes"].__len__() == 1

    stats = store.stats()
    assert {"tag": "perf", "count": 2} in stats["by_tag"] and stats["pinned"] == 1

    updated = store.update_note(a["id"], title="Index Basics", pinned=False)
    assert updated["title"] == "Index Basics" and updated["metadata"]["pinned"] is False
    assert len(updated["revisions"]) >= 2  # embedded revision history grows on edit
    assert store.delete_note(a["id"]) is True and store.delete_note(a["id"]) is False
    assert store.get_note(a["id"]) is None


def test_mongo_embedding_vs_referencing_collections(env, tmp_path):
    env.setattr(mongo_store, "MONGO_FALLBACK_FILE", tmp_path / "notes.json")
    env.setattr(mongo_store, "MONGO_COLLECTIONS_FILE", tmp_path / "collections.json")
    store = mongo_store.MongoNoteStore()

    col = store.create_collection("System Design", "Backend study notes")["collection"]
    note = store.create_note("Caching", "Redis speeds up hot reads", "research", ["redis"], collection_id=col["id"])["note"]
    listed = store.list_notes(collection_id=col["id"])
    assert listed["total"] == 1
    assert listed["notes"][0]["id"] == note["id"]
    assert listed["notes"][0]["collection_name"] == "System Design"


def test_sql_transaction_rollback_and_sqlalchemy_orm(temp_db):
    # Verify ACID rollback when an exception occurs inside `transaction()`
    with pytest.raises(RuntimeError):
        with database.transaction() as conn:
            conn.execute("INSERT INTO conversations (id, user_id, title, updated_at) VALUES ('tx-1','u-default','Rolled Back','now')")
            raise RuntimeError("Simulated mid-transaction crash")

    conn = database.get_conn()
    assert conn.execute("SELECT COUNT(*) AS n FROM conversations WHERE id = 'tx-1'").fetchone()["n"] == 0
    conn.close()

    # Verify SQLAlchemy 2.0 ORM Declarative models & relationships
    from sqlalchemy import select
    from orm_models import CourseORM, UserORM, build_orm_session_factory

    SessionLocal = build_orm_session_factory(f"sqlite:///{temp_db.as_posix()}")
    with SessionLocal() as session:
        user = session.scalar(select(UserORM).where(UserORM.id == "u-default"))
        assert user is not None and user.full_name == "Alex Rivera"
        courses = session.scalars(select(CourseORM)).all()
        assert len(courses) >= 1 and len(courses[0].quizzes) >= 1


def test_redis_cache_fallback_and_invalidation(env):
    env.setenv("REDIS_URL", "")
    from cache import CacheStore

    c = CacheStore()
    assert c.backend_name == "in-memory-ttl"
    c.set_json("notes:stats", {"pinned": 3}, ttl_seconds=60)
    assert c.get_json("notes:stats") == {"pinned": 3}
    assert c.invalidate_prefix("notes:") == 1
    assert c.get_json("notes:stats") is None


def test_input_sanitization_and_injection_guards():
    from sanitize import sanitize_filename, sanitize_mongo_filter, sanitize_text

    assert "<script>" not in sanitize_text("Hello <script>alert(1)</script> world")
    assert "javascript:" not in sanitize_text("javascript:alert(1)").lower()
    assert sanitize_filename("../../etc/passwd") == "passwd"
    assert sanitize_filename("..hidden.pdf") == "hidden.pdf"
    cleaned_filter = sanitize_mongo_filter({"category": "research", "$where": "1==1", "a.b": "bad"})
    assert cleaned_filter == {"category": "research"}


def test_scheduler_cron_and_websocket_manager():
    from realtime import ConnectionManager
    from scheduler import MaintenanceScheduler

    sched = MaintenanceScheduler(interval_seconds=60)
    summary = sched.run_once()
    assert "pruned_cache_keys" in summary
    assert sched.status()["runs_completed"] == 1

    sent = []

    class FakeWS:
        async def accept(self):
            pass

        async def send_json(self, data):
            sent.append(data)

    mgr = ConnectionManager()
    ws = FakeWS()
    run(mgr.connect(ws))
    assert mgr.active_count == 1
    run(mgr.broadcast("chat_completed", {"intent": "research"}))
    assert any(m.get("type") == "chat_completed" for m in sent)
    mgr.disconnect(ws)
    assert mgr.active_count == 0


def test_auth_middleware_and_ownership_403_and_409_conflicts(temp_db, env, tmp_path):
    from general_assistant.router import (
        NoteCollectionCreateRequest,
        NoteCreateRequest,
        NoteUpdateRequest,
        api_create_note,
        api_create_note_collection,
        api_delete_conversation,
        api_delete_note,
        api_update_note,
    )
    from middleware import AuthenticationMiddleware

    env.setattr(mongo_store, "MONGO_FALLBACK_FILE", tmp_path / "notes_auth.json")
    env.setattr(mongo_store, "MONGO_COLLECTIONS_FILE", tmp_path / "cols_auth.json")

    # 1. Create two distinct users with real signed JWTs
    alice = run(api_signup(SignupRequest(full_name="Alice Dev", email="alice@omni.io", password="Password1")))
    bob = run(api_signup(SignupRequest(full_name="Bob Dev", email="bob@omni.io", password="Password2")))
    alice_hdr = f"Bearer {alice['access_token']}"
    bob_hdr = f"Bearer {bob['access_token']}"

    # 2. AuthenticationMiddleware rejects bad token with 401 and sets request.state on valid JWT
    auth_mw = AuthenticationMiddleware(app=None)
    bad_scope = {
        "type": "http",
        "method": "GET",
        "path": "/api/notes",
        "headers": [(b"authorization", b"Bearer invalid.jwt.token")],
        "query_string": b"",
        "client": ("127.0.0.1", 5000),
        "server": ("127.0.0.1", 8000),
        "scheme": "http",
    }
    assert run(auth_mw.dispatch(Request(bad_scope), ok_next)).status_code == 401

    good_scope = {**bad_scope, "headers": [(b"authorization", alice_hdr.encode("utf-8"))]}
    good_req = Request(good_scope)
    assert run(auth_mw.dispatch(good_req, ok_next)).status_code == 200
    assert good_req.state.is_authenticated is True
    assert good_req.state.user_id == alice["user"]["id"]

    # 3. Duplicate MongoDB collection name -> 409 Conflict
    run(api_create_note_collection(NoteCollectionCreateRequest(name="Backend"), authorization=alice_hdr))
    with pytest.raises(HTTPException) as dup_col:
        run(api_create_note_collection(NoteCollectionCreateRequest(name="Backend"), authorization=alice_hdr))
    assert dup_col.value.status_code == 409

    # 4. Ownership authorization: Bob cannot update or delete Alice's note -> 403 Forbidden
    alice_note = run(
        api_create_note(
            NoteCreateRequest(title="Alice Private Note", content="Secret architecture notes"),
            authorization=alice_hdr,
        )
    )["note"]

    with pytest.raises(HTTPException) as bob_edit:
        run(api_update_note(alice_note["id"], NoteUpdateRequest(title="Hacked"), authorization=bob_hdr))
    assert bob_edit.value.status_code == 403

    with pytest.raises(HTTPException) as bob_del:
        run(api_delete_note(alice_note["id"], authorization=bob_hdr))
    assert bob_del.value.status_code == 403

    # Alice can delete her own note
    assert run(api_delete_note(alice_note["id"], authorization=alice_hdr))["deleted"] is True

    # 5. Deleting a nonexistent conversation -> 404 Not Found
    with pytest.raises(HTTPException) as missing_conv:
        run(api_delete_conversation("nonexistent-conv-id", authorization=alice_hdr))
    assert missing_conv.value.status_code == 404


def test_sql_explain_query_plan_uses_indexes_and_orm_route(temp_db):
    from edtech.router import api_get_course

    plan = database.explain_query_plan(
        "SELECT * FROM messages WHERE conversation_id = ? ORDER BY created_at ASC",
        ("c1",),
    )
    plan_text = " ".join(str(row) for row in plan)
    assert "idx_messages_conversation_created" in plan_text

    # Verify live SQLAlchemy ORM endpoint loads course + related quizzes/assignments
    res = run(api_get_course("course-1"))
    assert res["course"]["id"] == "course-1"
    assert res["course"]["quizzes_count"] >= 1
    assert res["course"]["assignments_count"] >= 1


def test_websocket_rejects_invalid_jwt_and_scheduler_overlap_guard(env):
    from realtime import websocket_telemetry
    from scheduler import MaintenanceScheduler

    closed = []

    class FakeBadWS:
        async def close(self, code=1000, reason=""):
            closed.append((code, reason))

    run(websocket_telemetry(FakeBadWS(), token="invalid.jwt.token"))
    assert closed and closed[0][0] == 1008

    sched = MaintenanceScheduler(interval_seconds=60)
    sched._is_executing = True
    overlap = sched.run_once()
    assert overlap["skipped"] is True and sched.skipped_overlaps == 1
