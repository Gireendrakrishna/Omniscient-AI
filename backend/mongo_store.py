"""
NoSQL MongoDB Schema Modeling, Embedding vs Referencing & CRUD Layer (backend/mongo_store.py)

Schema modeling decisions:
1. EMBEDDING (1:1 / bounded 1:few read together):
   - `metadata` subdocument (`word_count`, `pinned`, `source_conversation_id`)
   - `revisions` bounded array (last 5 edit snapshots)
   - `tags` array with multikey index
2. REFERENCING (1:many shared entity updated independently):
   - `collection_id` references `_id` in the `note_collections` collection.
   - Joined on demand via MongoDB `$lookup` aggregation in `list_notes_with_collections()`.

Server-side `$jsonSchema` validation (`strict` / `error`) + compound, multikey, and text indexes.
Transparently falls back to schema-validated local JSON files when `MONGODB_URI` is empty.
"""

import json
from typing import Any, Dict, List, Optional
from pydantic import BaseModel, Field, field_validator
from pymongo import ASCENDING, DESCENDING, MongoClient, ReturnDocument

from config import STORAGE_DIR
from database import new_id, now_iso
from settings import get_settings

MONGO_FALLBACK_FILE = STORAGE_DIR / "mongo_notes.json"
MONGO_COLLECTIONS_FILE = STORAGE_DIR / "mongo_collections.json"
NOTE_CATEGORIES = ["general", "code", "edtech", "research"]

# MongoDB $jsonSchema validator specification for `research_notes`
RESEARCH_NOTE_COLLECTION_SCHEMA: Dict[str, Any] = {
    "$jsonSchema": {
        "bsonType": "object",
        "required": [
            "_id",
            "user_id",
            "title",
            "content",
            "category",
            "tags",
            "metadata",
            "revisions",
            "created_at",
            "updated_at",
        ],
        "properties": {
            "_id": {"bsonType": "string"},
            "user_id": {"bsonType": "string"},
            "collection_id": {"bsonType": ["string", "null"]},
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
            "revisions": {
                "bsonType": "array",
                "items": {
                    "bsonType": "object",
                    "required": ["edited_at", "preview"],
                    "properties": {
                        "edited_at": {"bsonType": "string"},
                        "preview": {"bsonType": "string"},
                    },
                },
            },
            "created_at": {"bsonType": "string"},
            "updated_at": {"bsonType": "string"},
        },
    }
}

NOTE_COLLECTION_SCHEMA: Dict[str, Any] = {
    "$jsonSchema": {
        "bsonType": "object",
        "required": ["_id", "owner_id", "name", "created_at"],
        "properties": {
            "_id": {"bsonType": "string"},
            "owner_id": {"bsonType": "string"},
            "name": {"bsonType": "string", "minLength": 1, "maxLength": 100},
            "description": {"bsonType": "string"},
            "created_at": {"bsonType": "string"},
        },
    }
}


class NoteMetadataSchema(BaseModel):
    word_count: int = Field(ge=0, default=0)
    pinned: bool = False
    source_conversation_id: Optional[str] = None


class NoteRevisionSchema(BaseModel):
    edited_at: str = Field(default_factory=now_iso)
    preview: str = ""


class NoteCollectionSchema(BaseModel):
    id: str = Field(default_factory=new_id)
    owner_id: str = "u-default"
    name: str = Field(min_length=1, max_length=100)
    description: str = ""
    created_at: str = Field(default_factory=now_iso)


class ResearchNoteSchema(BaseModel):
    id: str = Field(default_factory=new_id)
    user_id: str = "u-default"
    collection_id: Optional[str] = None  # Referenced relationship -> note_collections._id
    title: str = Field(min_length=1, max_length=200)
    content: str = Field(min_length=1)
    category: str = "research"
    tags: List[str] = Field(default_factory=list)
    metadata: NoteMetadataSchema = Field(default_factory=NoteMetadataSchema)  # Embedded 1:1
    revisions: List[NoteRevisionSchema] = Field(default_factory=list)  # Embedded bounded 1:few
    created_at: str = Field(default_factory=now_iso)
    updated_at: str = Field(default_factory=now_iso)

    @field_validator("category")
    @classmethod
    def validate_category(cls, v: str) -> str:
        val = (v or "research").strip().lower()
        return val if val in NOTE_CATEGORIES else "research"


def _public(doc: Dict[str, Any]) -> Dict[str, Any]:
    out = {k: v for k, v in doc.items() if k != "_id"}
    out["id"] = str(doc.get("_id", doc.get("id")))
    return out


class MongoNoteStore:
    """Repository encapsulating MongoDB schema validation, indexes, embedding/referencing, and CRUD."""

    def __init__(self) -> None:
        self._client: Optional[MongoClient] = None
        self._db = None

    def _get_db(self):
        if self._db is not None:
            return self._db
        settings = get_settings()
        if not settings.mongodb_uri:
            return None
        try:
            self._client = MongoClient(settings.mongodb_uri, serverSelectionTimeoutMS=2000)
            db = self._client[settings.mongodb_db_name]
            existing = set(db.list_collection_names())

            for col_name, schema in (
                ("research_notes", RESEARCH_NOTE_COLLECTION_SCHEMA),
                ("note_collections", NOTE_COLLECTION_SCHEMA),
            ):
                opts = {"validator": schema, "validationLevel": "strict", "validationAction": "error"}
                if col_name not in existing:
                    db.create_collection(col_name, **opts)
                else:
                    db.command({"collMod": col_name, **opts})

            notes_col = db["research_notes"]
            notes_col.create_index(
                [("user_id", ASCENDING), ("metadata.pinned", DESCENDING), ("updated_at", DESCENDING)],
                name="idx_user_pinned_updated",
            )
            notes_col.create_index([("collection_id", ASCENDING)], name="idx_collection_ref")
            notes_col.create_index([("tags", ASCENDING)], name="idx_tags")
            notes_col.create_index([("title", "text"), ("content", "text")], name="idx_text_search")
            db["note_collections"].create_index(
                [("owner_id", ASCENDING), ("name", ASCENDING)],
                name="idx_owner_name_unique",
                unique=True,
            )
            self._db = db
            return db
        except Exception:
            self._client = None
            return None

    def _read_json(self, path) -> List[Dict[str, Any]]:
        if not path.exists():
            return []
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except Exception:
            return []

    def _write_json(self, path, docs: List[Dict[str, Any]]) -> None:
        path.write_text(json.dumps(docs, indent=2), encoding="utf-8")

    # ---------------------------------------------------- REFERENCED COLLECTIONS
    def create_collection(self, name: str, description: str = "", owner_id: str = "u-default") -> Dict[str, Any]:
        clean_name = name.strip()
        model = NoteCollectionSchema(owner_id=owner_id, name=clean_name, description=description.strip())
        db = self._get_db()
        if db is not None:
            existing = db["note_collections"].find_one({"owner_id": owner_id, "name": clean_name})
            if existing:
                raise ValueError(f"A collection named '{clean_name}' already exists.")
            db["note_collections"].insert_one({"_id": model.id, **model.model_dump(exclude={"id"})})
            return {"storage": "mongodb", "collection": model.model_dump()}

        cols = self._read_json(MONGO_COLLECTIONS_FILE)
        if any(c.get("owner_id") == owner_id and c.get("name", "").lower() == clean_name.lower() for c in cols):
            raise ValueError(f"A collection named '{clean_name}' already exists.")
        cols.insert(0, model.model_dump())
        self._write_json(MONGO_COLLECTIONS_FILE, cols)
        return {"storage": "mongo-schema-local", "collection": model.model_dump()}

    def list_collections(self) -> List[Dict[str, Any]]:
        db = self._get_db()
        if db is not None:
            return [_public(d) for d in db["note_collections"].find().sort("created_at", DESCENDING)]
        return self._read_json(MONGO_COLLECTIONS_FILE)

    # ------------------------------------------------------------------ CREATE
    def create_note(
        self,
        title: str,
        content: str,
        category: str = "research",
        tags: Optional[List[str]] = None,
        pinned: bool = False,
        user_id: str = "u-default",
        collection_id: Optional[str] = None,
    ) -> Dict[str, Any]:
        clean_tags = sorted({t.strip().lower() for t in (tags or []) if t.strip()})
        model = ResearchNoteSchema(
            user_id=user_id,
            collection_id=collection_id,
            title=title.strip(),
            content=content.strip(),
            category=category,
            tags=clean_tags,
            metadata=NoteMetadataSchema(word_count=len(content.split()), pinned=pinned),
            revisions=[NoteRevisionSchema(preview=content.strip()[:120])],
        )
        db = self._get_db()
        if db is not None:
            db["research_notes"].insert_one({"_id": model.id, **model.model_dump(exclude={"id"})})
            return {"storage": "mongodb", "note": model.model_dump()}

        docs = self._read_json(MONGO_FALLBACK_FILE)
        docs.insert(0, model.model_dump())
        self._write_json(MONGO_FALLBACK_FILE, docs)
        return {"storage": "mongo-schema-local", "note": model.model_dump()}

    # -------------------------------------------------------------------- READ
    def list_notes(
        self,
        category: str = "",
        tag: str = "",
        query: str = "",
        collection_id: str = "",
        limit: int = 50,
        offset: int = 0,
    ) -> Dict[str, Any]:
        limit = max(1, min(int(limit), 200))
        offset = max(0, int(offset))
        mongo_filter: Dict[str, Any] = {}
        if category:
            mongo_filter["category"] = category.lower()
        if tag:
            mongo_filter["tags"] = tag.lower()
        if collection_id:
            mongo_filter["collection_id"] = collection_id

        db = self._get_db()
        if db is not None:
            col = db["research_notes"]
            if query:
                mongo_filter["$text"] = {"$search": query}
            total = col.count_documents(mongo_filter)
            # Aggregation pipeline with $lookup to resolve referenced `collection_id`
            pipeline: List[Dict[str, Any]] = [
                {"$match": mongo_filter},
                {"$sort": {"metadata.pinned": DESCENDING, "updated_at": DESCENDING}},
                {"$skip": offset},
                {"$limit": limit},
                {
                    "$lookup": {
                        "from": "note_collections",
                        "localField": "collection_id",
                        "foreignField": "_id",
                        "as": "collection_doc",
                    }
                },
                {
                    "$addFields": {
                        "collection_name": {"$arrayElemAt": ["$collection_doc.name", 0]},
                    }
                },
                {"$project": {"collection_doc": 0}},
            ]
            items = [_public(d) for d in col.aggregate(pipeline)]
            return {
                "storage": "mongodb",
                "schema": RESEARCH_NOTE_COLLECTION_SCHEMA,
                "total": total,
                "limit": limit,
                "offset": offset,
                "notes": items,
            }

        docs = self._read_json(MONGO_FALLBACK_FILE)
        cols_by_id = {c["id"]: c["name"] for c in self._read_json(MONGO_COLLECTIONS_FILE)}
        if category:
            docs = [d for d in docs if d.get("category") == category.lower()]
        if tag:
            docs = [d for d in docs if tag.lower() in d.get("tags", [])]
        if collection_id:
            docs = [d for d in docs if d.get("collection_id") == collection_id]
        if query:
            needle = query.lower()
            docs = [d for d in docs if needle in d.get("title", "").lower() or needle in d.get("content", "").lower()]
        docs.sort(key=lambda d: (d.get("metadata", {}).get("pinned", False), d.get("updated_at", "")), reverse=True)
        page = [
            {**d, "collection_name": cols_by_id.get(d.get("collection_id") or "")}
            for d in docs[offset : offset + limit]
        ]
        return {
            "storage": "mongo-schema-local",
            "schema": RESEARCH_NOTE_COLLECTION_SCHEMA,
            "total": len(docs),
            "limit": limit,
            "offset": offset,
            "notes": page,
        }

    def get_note(self, note_id: str) -> Optional[Dict[str, Any]]:
        db = self._get_db()
        if db is not None:
            doc = db["research_notes"].find_one({"_id": note_id})
            return _public(doc) if doc else None
        return next((d for d in self._read_json(MONGO_FALLBACK_FILE) if d.get("id") == note_id), None)

    def stats(self) -> Dict[str, Any]:
        """Aggregation pipeline: counts per category and per tag, plus pinned total."""
        db = self._get_db()
        if db is not None:
            col = db["research_notes"]
            by_category = list(col.aggregate([{"$group": {"_id": "$category", "count": {"$sum": 1}}}, {"$sort": {"count": -1}}]))
            by_tag = list(
                col.aggregate(
                    [{"$unwind": "$tags"}, {"$group": {"_id": "$tags", "count": {"$sum": 1}}}, {"$sort": {"count": -1}}, {"$limit": 20}]
                )
            )
            pinned = col.count_documents({"metadata.pinned": True})
            return {
                "storage": "mongodb",
                "pinned": pinned,
                "by_category": [{"category": d["_id"], "count": d["count"]} for d in by_category],
                "by_tag": [{"tag": d["_id"], "count": d["count"]} for d in by_tag],
            }

        docs = self._read_json(MONGO_FALLBACK_FILE)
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
        collection_id: Optional[str] = None,
    ) -> Optional[Dict[str, Any]]:
        existing = self.get_note(note_id)
        if not existing:
            return None

        new_content = content.strip() if content is not None else existing["content"]
        prev_revisions = list(existing.get("revisions", []))[-4:]
        prev_revisions.append({"edited_at": now_iso(), "preview": new_content[:120]})

        updated = ResearchNoteSchema(
            id=note_id,
            user_id=existing.get("user_id", "u-default"),
            collection_id=collection_id if collection_id is not None else existing.get("collection_id"),
            title=title.strip() if title is not None else existing["title"],
            content=new_content,
            category=category if category is not None else existing["category"],
            tags=sorted({t.strip().lower() for t in tags if t.strip()}) if tags is not None else existing.get("tags", []),
            metadata=NoteMetadataSchema(
                word_count=len(new_content.split()),
                pinned=pinned if pinned is not None else existing.get("metadata", {}).get("pinned", False),
                source_conversation_id=existing.get("metadata", {}).get("source_conversation_id"),
            ),
            revisions=[NoteRevisionSchema(**r) for r in prev_revisions],
            created_at=existing.get("created_at", now_iso()),
            updated_at=now_iso(),
        )
        payload = updated.model_dump()

        db = self._get_db()
        if db is not None:
            doc = db["research_notes"].find_one_and_update(
                {"_id": note_id},
                {"$set": {k: v for k, v in payload.items() if k != "id"}},
                return_document=ReturnDocument.AFTER,
            )
            return _public(doc) if doc else None

        self._write_json(MONGO_FALLBACK_FILE, [payload if d.get("id") == note_id else d for d in self._read_json(MONGO_FALLBACK_FILE)])
        return payload

    def explain_notes_query(self, user_id: str = "u-default") -> Dict[str, Any]:
        """Return MongoDB `.explain()` execution stats for the compound index query."""
        db = self._get_db()
        if db is not None:
            plan = (
                db["research_notes"]
                .find({"user_id": user_id})
                .sort([("metadata.pinned", DESCENDING), ("updated_at", DESCENDING)])
                .explain()
            )
            return {"storage": "mongodb", "query_planner": plan.get("queryPlanner", {})}
        return {
            "storage": "mongo-schema-local",
            "expected_index": "idx_user_pinned_updated",
            "keys": ["user_id", "metadata.pinned", "updated_at"],
        }

    # ------------------------------------------------------------------ DELETE
    def delete_note(self, note_id: str) -> bool:
        db = self._get_db()
        if db is not None:
            return db["research_notes"].delete_one({"_id": note_id}).deleted_count > 0

        docs = self._read_json(MONGO_FALLBACK_FILE)
        remaining = [d for d in docs if d.get("id") != note_id]
        if len(remaining) == len(docs):
            return False
        self._write_json(MONGO_FALLBACK_FILE, remaining)
        return True


note_store = MongoNoteStore()
