"""
NoSQL MongoDB Schema Modeling & CRUD Persistence Layer (backend/mongo_store.py)

Schema design (collection `research_notes`):
- Embedded sub-document `metadata` (word_count, pinned, source_conversation_id) because it is
  always read together with the note and never queried on its own  -> no JOIN needed.
- `tags` is an array of strings (one note : many tags) with a multikey index.
- Server-side validation via `$jsonSchema` (`validationLevel: strict`, `validationAction: error`).
- Indexes: compound (user_id, metadata.pinned, updated_at) for the list view,
  multikey (tags) for tag filters, text index (title, content) for search.

Operations: insert_one / find (filter, sort, skip, limit) / find_one / update_one /
delete_one / aggregate (counts by category and by tag).

When `MONGODB_URI` is empty the same operations run against a schema-checked local JSON
file so the project still works offline during demos.
"""

import json
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field, field_validator
from pymongo import ASCENDING, DESCENDING, MongoClient, ReturnDocument

from config import STORAGE_DIR
from database import new_id, now_iso
from settings import get_settings

MONGO_FALLBACK_FILE = STORAGE_DIR / "mongo_notes.json"
NOTE_CATEGORIES = ["general", "code", "edtech", "research"]

# MongoDB $jsonSchema validator specification
RESEARCH_NOTE_COLLECTION_SCHEMA: Dict[str, Any] = {
    "$jsonSchema": {
        "bsonType": "object",
        "required": ["_id", "user_id", "title", "content", "category", "tags", "metadata", "created_at", "updated_at"],
        "properties": {
            "_id": {"bsonType": "string"},
            "user_id": {"bsonType": "string"},
            "title": {"bsonType": "string", "minLength": 1, "maxLength": 200},
            "content": {"bsonType": "string", "minLength": 1},
            "category": {"enum": NOTE_CATEGORIES},
            "tags": {"bsonType": "array", "items": {"bsonType": "string"}},
            "metadata": {
                "bsonType": "object",
                "required": ["word_count", "pinned"],
                "properties": {
                    "word_count": {"bsonType": "int", "minimum": 0},
                    "pinned": {"bsonType": "bool"},
                    "source_conversation_id": {"bsonType": ["string", "null"]},
                },
            },
            "created_at": {"bsonType": "string"},
            "updated_at": {"bsonType": "string"},
        },
    }
}


class NoteMetadataSchema(BaseModel):
    word_count: int = Field(ge=0, default=0)
    pinned: bool = False
    source_conversation_id: Optional[str] = None


class ResearchNoteSchema(BaseModel):
    id: str = Field(default_factory=new_id)
    user_id: str = "u-default"
    title: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1)
    category: str = "research"
    tags: List[str] = Field(default_factory=list)
    metadata: NoteMetadataSchema = Field(default_factory=NoteMetadataSchema)
    created_at: str = Field(default_factory=now_iso)
    updated_at: str = Field(default_factory=now_iso)

    @field_validator("category")
    @classmethod
    def validate_category(cls, v: str) -> str:
        val = (v or "research").strip().lower()
        return val if val in NOTE_CATEGORIES else "research"


def _public(doc: Dict[str, Any]) -> Dict[str, Any]:
    """Convert a stored document into the API shape (`_id` -> `id`)."""
    out = {k: v for k, v in doc.items() if k != "_id"}
    out["id"] = str(doc.get("_id", doc.get("id")))
    return out


class MongoNoteStore:
    """Repository encapsulating MongoDB schema initialization, indexes and CRUD operations."""

    def __init__(self) -> None:
        self._client: Optional[MongoClient] = None
        self._collection = None

    def _get_collection(self):
        if self._collection is not None:
            return self._collection
        settings = get_settings()
        if not settings.mongodb_uri:
            return None
        try:
            self._client = MongoClient(settings.mongodb_uri, serverSelectionTimeoutMS=2000)
            db = self._client[settings.mongodb_db_name]
            options = {"validator": RESEARCH_NOTE_COLLECTION_SCHEMA, "validationLevel": "strict", "validationAction": "error"}
            if "research_notes" not in db.list_collection_names():
                db.create_collection("research_notes", **options)
            else:
                db.command({"collMod": "research_notes", **options})
            col = db["research_notes"]
            col.create_index([("user_id", ASCENDING), ("metadata.pinned", DESCENDING), ("updated_at", DESCENDING)], name="idx_user_pinned_updated")
            col.create_index([("tags", ASCENDING)], name="idx_tags")
            col.create_index([("title", "text"), ("content", "text")], name="idx_text_search")
            self._collection = col
            return col
        except Exception:
            self._client = None
            return None

    def _read_local(self) -> List[Dict[str, Any]]:
        if not MONGO_FALLBACK_FILE.exists():
            return []
        try:
            return json.loads(MONGO_FALLBACK_FILE.read_text(encoding="utf-8"))
        except Exception:
            return []

    def _write_local(self, docs: List[Dict[str, Any]]) -> None:
        MONGO_FALLBACK_FILE.write_text(json.dumps(docs, indent=2), encoding="utf-8")

    # ------------------------------------------------------------------ CREATE
    def create_note(
        self,
        title: str,
        content: str,
        category: str = "research",
        tags: Optional[List[str]] = None,
        pinned: bool = False,
        user_id: str = "u-default",
    ) -> Dict[str, Any]:
        clean_tags = sorted({t.strip().lower() for t in (tags or []) if t.strip()})
        model = ResearchNoteSchema(
            user_id=user_id,
            title=title.strip(),
            content=content.strip(),
            category=category,
            tags=clean_tags,
            metadata=NoteMetadataSchema(word_count=len(content.split()), pinned=pinned),
        )
        col = self._get_collection()
        if col is not None:
            col.insert_one({"_id": model.id, **model.model_dump(exclude={"id"})})
            return {"storage": "mongodb", "note": model.model_dump()}

        docs = self._read_local()
        docs.insert(0, model.model_dump())
        self._write_local(docs)
        return {"storage": "mongo-schema-local", "note": model.model_dump()}

    # -------------------------------------------------------------------- READ
    def list_notes(
        self, category: str = "", tag: str = "", query: str = "", limit: int = 50, offset: int = 0
    ) -> Dict[str, Any]:
        limit = max(1, min(int(limit), 200))
        offset = max(0, int(offset))
        mongo_filter: Dict[str, Any] = {}
        if category:
            mongo_filter["category"] = category.lower()
        if tag:
            mongo_filter["tags"] = tag.lower()

        col = self._get_collection()
        if col is not None:
            if query:
                mongo_filter["$text"] = {"$search": query}
            total = col.count_documents(mongo_filter)
            cursor = (
                col.find(mongo_filter)
                .sort([("metadata.pinned", DESCENDING), ("updated_at", DESCENDING)])
                .skip(offset)
                .limit(limit)
            )
            return {
                "storage": "mongodb",
                "schema": RESEARCH_NOTE_COLLECTION_SCHEMA,
                "total": total,
                "limit": limit,
                "offset": offset,
                "notes": [_public(d) for d in cursor],
            }

        docs = self._read_local()
        if category:
            docs = [d for d in docs if d.get("category") == category.lower()]
        if tag:
            docs = [d for d in docs if tag.lower() in d.get("tags", [])]
        if query:
            needle = query.lower()
            docs = [d for d in docs if needle in d.get("title", "").lower() or needle in d.get("content", "").lower()]
        docs.sort(key=lambda d: (d.get("metadata", {}).get("pinned", False), d.get("updated_at", "")), reverse=True)
        return {
            "storage": "mongo-schema-local",
            "schema": RESEARCH_NOTE_COLLECTION_SCHEMA,
            "total": len(docs),
            "limit": limit,
            "offset": offset,
            "notes": docs[offset : offset + limit],
        }

    def get_note(self, note_id: str) -> Optional[Dict[str, Any]]:
        col = self._get_collection()
        if col is not None:
            doc = col.find_one({"_id": note_id})
            return _public(doc) if doc else None
        return next((d for d in self._read_local() if d.get("id") == note_id), None)

    def stats(self) -> Dict[str, Any]:
        """Aggregation pipeline: counts per category and per tag, plus pinned total."""
        col = self._get_collection()
        if col is not None:
            by_category = list(col.aggregate([{"$group": {"_id": "$category", "count": {"$sum": 1}}}, {"$sort": {"count": -1}}]))
            by_tag = list(col.aggregate([{"$unwind": "$tags"}, {"$group": {"_id": "$tags", "count": {"$sum": 1}}}, {"$sort": {"count": -1}}, {"$limit": 20}]))
            pinned = col.count_documents({"metadata.pinned": True})
            return {
                "storage": "mongodb",
                "pinned": pinned,
                "by_category": [{"category": d["_id"], "count": d["count"]} for d in by_category],
                "by_tag": [{"tag": d["_id"], "count": d["count"]} for d in by_tag],
            }

        docs = self._read_local()
        cat_counts: Dict[str, int] = {}
        tag_counts: Dict[str, int] = {}
        for d in docs:
            cat_counts[d.get("category", "research")] = cat_counts.get(d.get("category", "research"), 0) + 1
            for t in d.get("tags", []):
                tag_counts[t] = tag_counts.get(t, 0) + 1
        return {
            "storage": "mongo-schema-local",
            "pinned": sum(1 for d in docs if d.get("metadata", {}).get("pinned")),
            "by_category": [{"category": k, "count": v} for k, v in sorted(cat_counts.items(), key=lambda x: -x[1])],
            "by_tag": [{"tag": k, "count": v} for k, v in sorted(tag_counts.items(), key=lambda x: -x[1])][:20],
        }

    # ------------------------------------------------------------------ UPDATE
    def update_note(
        self,
        note_id: str,
        title: Optional[str] = None,
        content: Optional[str] = None,
        category: Optional[str] = None,
        tags: Optional[List[str]] = None,
        pinned: Optional[bool] = None,
    ) -> Optional[Dict[str, Any]]:
        existing = self.get_note(note_id)
        if not existing:
            return None

        new_content = content.strip() if content is not None else existing["content"]
        updated = ResearchNoteSchema(
            id=note_id,
            user_id=existing.get("user_id", "u-default"),
            title=title.strip() if title is not None else existing["title"],
            content=new_content,
            category=category if category is not None else existing["category"],
            tags=sorted({t.strip().lower() for t in tags if t.strip()}) if tags is not None else existing.get("tags", []),
            metadata=NoteMetadataSchema(
                word_count=len(new_content.split()),
                pinned=pinned if pinned is not None else existing.get("metadata", {}).get("pinned", False),
                source_conversation_id=existing.get("metadata", {}).get("source_conversation_id"),
            ),
            created_at=existing.get("created_at", now_iso()),
            updated_at=now_iso(),
        )
        payload = updated.model_dump()

        col = self._get_collection()
        if col is not None:
            doc = col.find_one_and_update(
                {"_id": note_id},
                {"$set": {k: v for k, v in payload.items() if k != "id"}},
                return_document=ReturnDocument.AFTER,
            )
            return _public(doc) if doc else None

        self._write_local([payload if d.get("id") == note_id else d for d in self._read_local()])
        return payload

    # ------------------------------------------------------------------ DELETE
    def delete_note(self, note_id: str) -> bool:
        col = self._get_collection()
        if col is not None:
            return col.delete_one({"_id": note_id}).deleted_count > 0

        docs = self._read_local()
        remaining = [d for d in docs if d.get("id") != note_id]
        if len(remaining) == len(docs):
            return False
        self._write_local(remaining)
        return True


note_store = MongoNoteStore()
