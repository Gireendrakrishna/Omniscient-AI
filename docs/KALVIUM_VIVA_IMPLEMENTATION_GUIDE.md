# Kalvium Viva Implementation Guide — OMNISCIENT AI

This guide maps all **10 technical concepts** directly to the real code, schemas, endpoints, middleware, and React components inside **OMNISCIENT AI**, along with step-by-step explanations, live demo scripts, and viva Q&A.

---

## 1. MongoDB Schema Modeling

1. **What it means**: Designing structured document schemas with explicit data types, required fields, enums, nested subdocuments, unique constraints, timestamps, and indexes so invalid data cannot enter the database.
2. **Why it is needed in Omniscient AI**: Research Notes (`research_notes`) and Note Collections (`note_collections`) store flexible user-created knowledge artifacts with dynamic tags and edit revision histories that map naturally to JSON/BSON documents.
3. **Exact file paths**:
   - `backend/mongo_store.py`
4. **Important classes, schemas & indexes**:
   - `RESEARCH_NOTE_COLLECTION_SCHEMA` & `NOTE_COLLECTION_SCHEMA` (`$jsonSchema` validators enforced with `validationLevel: "strict"`, `validationAction: "error"`)
   - Pydantic models: `ResearchNoteSchema`, `NoteMetadataSchema`, `NoteRevisionSchema`, `NoteCollectionSchema`
   - Indexes in `MongoNoteStore._get_db()`:
     - `idx_user_pinned_updated`: compound index `(user_id, metadata.pinned, updated_at)`
     - `idx_collection_ref`: single-field index `(collection_id)` for `$lookup` joins
     - `idx_tags`: multikey index `(tags)`
     - `idx_text_search`: full-text index `(title, content)`
     - `idx_owner_name_unique`: unique compound index `(owner_id, name)` on `note_collections`
5. **Step-by-step**:
   - Incoming request is validated by Pydantic (`NoteCreateRequest` -> `ResearchNoteSchema`), normalizing tags and computing `metadata.word_count`.
   - MongoDB enforces `$jsonSchema` server-side via `create_collection` / `collMod`.
   - Timestamps (`created_at`, `updated_at`) are generated automatically in UTC ISO-8601 format.
6. **Real example from the app**:
   ```python
   class ResearchNoteSchema(BaseModel):
       id: str = Field(default_factory=new_id)
       user_id: str = "u-default"
       collection_id: Optional[str] = None
       title: str = Field(min_length=1, max_length=200)
       content: str = Field(min_length=1)
       category: str = "research"
       tags: List[str] = Field(default_factory=list)
       metadata: NoteMetadataSchema = Field(default_factory=NoteMetadataSchema)
       revisions: List[NoteRevisionSchema] = Field(default_factory=list)
   ```
7. **How to demonstrate during viva**: Open `backend/mongo_store.py`, show `RESEARCH_NOTE_COLLECTION_SCHEMA`, explain why `metadata` is embedded and `collection_id` is referenced, and show the unique index `idx_owner_name_unique`.
8. **Possible follow-up questions & answers**:
   - *Q: Why validate with both Pydantic and `$jsonSchema`?*  
     A: Pydantic catches bad payloads at the API boundary with HTTP 422 before hitting the DB, while `$jsonSchema` protects data integrity even if another script writes directly to MongoDB.
   - *Q: Why use a compound index `(user_id, metadata.pinned, updated_at)`?*  
     A: The list view filters by user and sorts pinned notes first, then newest first — one compound index serves both filter and sort without an in-memory sort.

---

## 2. MongoDB CRUD Operations

1. **What it means**: Complete Create, Read (list + single + filter/search/pagination), Update (full + partial), and Delete operations with validation, ownership authorization, and error handling.
2. **Why it is needed in Omniscient AI**: Users capture, organize, search, pin, edit, and remove research findings in **Conversation History & Workspace Research Notes**.
3. **Exact file paths**:
   - `backend/mongo_store.py` (`create_note`, `list_notes`, `get_note`, `update_note`, `delete_note`, `stats`, `create_collection`, `list_collections`)
   - `backend/general_assistant/router.py` (`/api/notes`, `/api/notes/stats`, `/api/notes/{note_id}`, `/api/note-collections`)
   - `frontend/src/history/HistoryView.tsx`
4. **Step-by-step**:
   - **Create**: `POST /api/notes` -> sanitizes input -> `insert_one` -> invalidates cache -> returns `201 Created` + `Location` header.
   - **Read**: `GET /api/notes?q=&category=&collection_id=&limit=6&offset=0` -> `$match` + `$sort` + `$skip` + `$limit` + `$lookup`.
   - **Update**: `PUT /api/notes/{id}` (full edit) and `PATCH /api/notes/{id}` (pin toggle) -> checks existence (`404`) and ownership (`403`) -> `find_one_and_update(..., $set)`.
   - **Delete**: `DELETE /api/notes/{id}` -> checks existence (`404`) and ownership (`403`) -> `delete_one`.
5. **How to demonstrate during viva**: Navigate to `/history`, create a collection, create a note inside it, search by keyword, click the Edit icon to modify title/content (observe `rev 2`), click Pin, and click Delete.
6. **Follow-up Q&A**:
   - *Q: How do you stop User B from deleting User A's note?*  
     A: `api_delete_note` loads the note, resolves the caller from the verified JWT, and calls `assert_resource_owner(existing["user_id"], current["id"], "note")`, raising HTTP `403 Forbidden` if they differ.

---

## 3. SQL JOINs (PostgreSQL)

1. **What it means**: Combining normalized relational tables on primary/foreign keys using `INNER JOIN` and `LEFT JOIN` to fetch related data in a single parameterized query.
2. **Why it is needed in Omniscient AI**: Users, conversations, messages, documents, courses, quizzes, assignments, and submissions are relational entities stored in 3NF tables with foreign keys (`ON DELETE CASCADE` / `SET NULL`).
3. **Exact file paths**:
   - `backend/database.py` (PostgreSQL `psycopg` + SQLite dual layer, 3NF schema, 12 indexes, `transaction()`)
   - `backend/general_assistant/router.py` (`GET /api/conversations`, `GET /api/conversations/{conversation_id}`)
   - `backend/edtech/router.py` (`GET /api/quizzes`, `GET /api/submissions`, `GET /api/edtech/metrics`)
   - `backend/document_rag/router.py` (`GET /api/documents`)
4. **Real SQL query from the app** (`backend/general_assistant/router.py`):
   ```sql
   SELECT c.id, c.title, c.active_agent, c.updated_at,
          u.full_name AS author_name,
          COUNT(m.id) AS message_count
   FROM conversations c
   LEFT JOIN users u ON u.id = c.user_id
   LEFT JOIN messages m ON m.conversation_id = c.id
   GROUP BY c.id, c.title, c.active_agent, c.updated_at, u.full_name
   ORDER BY c.updated_at DESC
   LIMIT ? OFFSET ?
   ```
   And in `backend/edtech/router.py`:
   ```sql
   SELECT s.id, s.assignment_id, s.content, s.score, s.ai_evaluation_json, s.status, s.submitted_at,
          a.title AS assignment_title, a.max_score AS assignment_max_score,
          c.title AS course_title, u.full_name AS author_name
   FROM submissions s
   INNER JOIN assignments a ON a.id = s.assignment_id
   LEFT JOIN courses c ON c.id = a.course_id
   LEFT JOIN users u ON u.id = s.student_id
   ORDER BY s.submitted_at DESC
   ```
5. **How to demonstrate during viva**: Open `backend/general_assistant/router.py` and `backend/edtech/router.py`, explain why `LEFT JOIN` is used on `messages` (so empty conversations still appear with `message_count = 0`) while `INNER JOIN` is used on `submissions -> assignments` (every submission must belong to a valid assignment).
6. **Follow-up Q&A**:
   - *Q: What problem did replacing the loop with `LEFT JOIN` + `GROUP BY` solve?*  
     A: It eliminated the N+1 query problem (1 query instead of 1 + N queries per conversation).
   - *Q: How do you prevent SQL injection?*  
     A: Every dynamic value is passed via parameterized placeholders (`?` in SQLite, automatically translated to `%s` in `_PostgresCompatConnection` for PostgreSQL `psycopg`).

---

## 4. Environment Variables and Secrets Management

1. **What it means**: Keeping credentials and environment-specific settings outside source code, validating them at startup, and never exposing secrets to the frontend or Git.
2. **Exact file paths**:
   - `backend/settings.py` (`Settings` frozen dataclass + `get_settings()` fail-fast validation)
   - `backend/config.py` (`load_dotenv`, `mask_key`, `save_api_keys_to_env`)
   - `.env.example`, `.gitignore`
3. **Step-by-step**:
   - `main.py` calls `settings = get_settings()` on import, validating `APP_ENV`, `DATABASE_URL`, `MONGODB_URI`, numeric rate limits, `CORS_ORIGINS` (forbidding `*` in production), and `JWT_SECRET` (requiring `>= 32` chars in production).
   - `GET /api/settings/api-keys` returns only masked keys (`gsk_...PPKv`), never raw secrets.
4. **How to demonstrate during viva**: Show `.env.example`, `.gitignore`, `backend/settings.py`, and run `test_env_validation_fails_fast` in `backend/tests/test_security_and_data.py`.

---

## 5. React State Management Using `useState`

1. **What it means**: Managing local UI, form, async loading, error, filter, pagination, and API data states immutably with React's `useState` hook so state transitions trigger predictable re-renders.
2. **Exact file paths**:
   - `frontend/src/App.tsx` (conversations, messages, telemetry drawer, WebSocket live status)
   - `frontend/src/history/HistoryView.tsx` (notes list, pagination `page`, `loadingNotes`, `noteError`, `editingNoteId`, search/category/collection filters)
   - `frontend/src/settings/AuthModal.tsx` (`mode`, `fieldErrors`, `error`, `loading`, form inputs)
   - `frontend/src/general_ai/GeneralAiView.tsx` (multi-file upload chips with functional updates `setAttachedFiles(prev => ...)`)
3. **Real example** (`frontend/src/history/HistoryView.tsx`):
   ```tsx
   const [notes, setNotes] = useState<any[]>([]);
   const [loadingNotes, setLoadingNotes] = useState<boolean>(false);
   const [noteError, setNoteError] = useState<string | null>(null);
   const [editingNoteId, setEditingNoteId] = useState<string | null>(null);
   const [page, setPage] = useState<number>(0);
   ```
4. **Follow-up Q&A**:
   - *Q: Why use functional updates like `setPage((p) => Math.max(0, p - 1))`?*  
     A: It reads the guaranteed latest state value even when React batches multiple updates in the same render cycle.

---

## 6. RESTful Endpoint Design

1. **What it means**: Resource-oriented URLs using plural nouns, standard HTTP verbs (`GET`, `POST`, `PUT`, `PATCH`, `DELETE`), query parameters for filtering/pagination, path parameters for IDs, and consistent JSON envelopes.
2. **Exact file paths**:
   - `backend/general_assistant/router.py`
   - `backend/edtech/router.py`
   - `backend/document_rag/router.py`
3. **Resource Map**:
   - Conversations: `GET /api/conversations?limit=&offset=`, `GET /api/conversations/{id}`, `GET /api/conversations/{id}/messages`, `DELETE /api/conversations/{id}`
   - Notes (MongoDB): `GET /api/notes?q=&category=&collection_id=&limit=&offset=`, `POST /api/notes`, `GET /api/notes/{id}`, `PUT /api/notes/{id}`, `PATCH /api/notes/{id}`, `DELETE /api/notes/{id}`
   - Note Collections: `GET /api/note-collections`, `POST /api/note-collections`
   - Documents: `POST /api/files/upload`, `GET /api/documents`, `GET /api/documents/{id}`, `DELETE /api/documents/{id}`
   - Courses: `GET /api/courses`, `GET /api/courses/{id}`, `PATCH /api/courses/{id}`
4. **Follow-up Q&A**:
   - *Q: What is the difference between `PUT /api/notes/{id}` and `PATCH /api/notes/{id}`?*  
     A: `PUT` is used when saving the full edit form, while `PATCH` performs partial field updates like toggling `pinned`.

---

## 7. Correct HTTP Status Codes

1. **What it means**: Returning the exact HTTP status code matching the outcome of every request instead of returning `200` for everything.
2. **Exact file paths**:
   - `backend/errors.py` (`422` validation handler, `409` integrity handler)
   - `backend/middleware.py` (`401`, `429`, `500`)
   - `backend/security.py` (`401`, `403`)
   - All routers (`200`, `201`, `400`, `404`, `409`)
3. **Status Code Matrix in Omniscient AI**:
   - `200 OK`: Successful reads, updates, deletes
   - `201 Created` + `Location` header: `POST /api/auth/signup`, `POST /api/notes`, `POST /api/note-collections`, `POST /api/memory`, `POST /api/files/upload`
   - `400 Bad Request`: Empty code/query/file or sanitized empty title
   - `401 Unauthorized` + `WWW-Authenticate: Bearer`: Invalid credentials, malformed/expired JWT
   - `403 Forbidden`: Attempting to edit or delete another user's note or conversation
   - `404 Not Found`: Missing conversation, note, document, memory, course, or quiz ID
   - `409 Conflict`: Duplicate email signup, duplicate collection name, or SQL constraint violation
   - `422 Unprocessable Entity`: Invalid email format or weak password failing Pydantic validation
   - `429 Too Many Requests` + `Retry-After`: Exceeding `RateLimitMiddleware` bucket
   - `500 Internal Server Error`: Unexpected server error caught cleanly without leaking stack traces

---

## 8. Middleware

1. **What it means**: Cross-cutting HTTP interceptors that run on every request before route handlers execute and on every response before it leaves the server.
2. **Exact file paths**:
   - `backend/middleware.py` (`RequestContextMiddleware`, `AuthenticationMiddleware`, `RateLimitMiddleware`)
   - `backend/main.py` (middleware stack registration)
3. **Execution Order**:
   `Client -> CORSMiddleware -> RateLimitMiddleware -> AuthenticationMiddleware -> RequestContextMiddleware -> Route Handler`
   - `CORSMiddleware` is outermost so even `401`/`429`/`500` responses include valid CORS headers.
   - `RateLimitMiddleware` blocks abusive bursts early (`429`).
   - `AuthenticationMiddleware` verifies `Authorization: Bearer <JWT>` once and sets `request.state.user_id` (rejecting bad tokens with `401` before hitting the route).
   - `RequestContextMiddleware` attaches `X-Request-ID`, `X-Process-Time-Ms`, security headers, and safe logging (never logging tokens, passwords, or cookies).
4. **How to demonstrate during viva**: Open browser DevTools Network tab on any `/api/*` request and show `X-Request-ID`, `X-Process-Time-Ms`, `X-RateLimit-Remaining`, and `X-Content-Type-Options: nosniff` headers.

---

## 9. Git Workflow

1. **What it means**: Structured branching, clean `.gitignore`, secret-free history, and descriptive commits.
2. **Exact file paths**:
   - `.gitignore`
   - `docs/GIT_WORKFLOW.md`
3. **How to demonstrate during viva**: Run `git log --oneline` and `git status`, open `.gitignore` and `docs/GIT_WORKFLOW.md`, and explain why `node_modules/`, `dist/`, `.env`, `*.db`, and `storage/` are excluded from version control.

---

## 10. MongoDB Embedding vs Referencing Relationships

1. **What it means**: Choosing when to nest related data directly inside a parent document (embedding) versus storing it in a separate collection linked by ID (referencing + `$lookup`).
2. **Exact file paths**:
   - `backend/mongo_store.py` (`NoteMetadataSchema`, `NoteRevisionSchema`, `NoteCollectionSchema`, `ResearchNoteSchema`, `list_notes` `$lookup` pipeline)
   - `frontend/src/history/HistoryView.tsx` (creating collections, linking notes to collections, displaying `collection_name` and `rev N`)
3. **Trade-off Implemented in Omniscient AI**:
   - **Embedded (`metadata` & `revisions` inside `research_notes`)**: `metadata` (`word_count`, `pinned`) is 1:1 and always displayed with the note; `revisions` is bounded to the last 5 edits. Embedding avoids extra round trips.
   - **Referenced (`collection_id` -> `note_collections._id`)**: Many notes can belong to one collection (`"System Design"`). Storing collections in their own collection prevents duplicating collection descriptions across hundreds of notes and lets a rename update a single document; `list_notes()` resolves `collection_name` via MongoDB `$lookup`.
4. **How to demonstrate during viva**: In `/history`, create a new collection (`"Viva Prep"`), save a note assigned to `"Viva Prep"`, edit the note once to show `rev 2` (embedded), and filter by `"Viva Prep"` (referenced `$lookup`).
