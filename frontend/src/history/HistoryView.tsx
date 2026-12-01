import React, { useEffect, useState } from "react";
import {
  Edit3,
  FolderPlus,
  History,
  Pin,
  Plus,
  Search,
  StickyNote,
  Trash2,
  X,
} from "lucide-react";
import { apiRequest } from "../api";

interface Props {
  conversations: any[];
  onSelectConversation: (convId: string) => void;
  onDeleteConversation: (convId: string) => void;
  onClearAllConversations: () => void;
  onStartNewChat: () => void;
}

const PAGE_SIZE = 6;

export const HistoryView: React.FC<Props> = ({
  conversations,
  onSelectConversation,
  onDeleteConversation,
  onClearAllConversations,
  onStartNewChat,
}) => {
  // MongoDB NoSQL Schema-Validated Research Notes & Referenced Collections state
  const [notes, setNotes] = useState<any[]>([]);
  const [totalNotes, setTotalNotes] = useState<number>(0);
  const [page, setPage] = useState<number>(0);
  const [collections, setCollections] = useState<any[]>([]);
  const [noteStats, setNoteStats] = useState<any | null>(null);
  const [noteStorage, setNoteStorage] = useState<string>("mongo-schema-local");
  const [loadingNotes, setLoadingNotes] = useState<boolean>(false);
  const [noteError, setNoteError] = useState<string | null>(null);

  // Filters & search
  const [noteQuery, setNoteQuery] = useState<string>("");
  const [noteFilterCategory, setNoteFilterCategory] = useState<string>("");
  const [noteFilterCollection, setNoteFilterCollection] = useState<string>("");

  // Create / Edit Note form state
  const [editingNoteId, setEditingNoteId] = useState<string | null>(null);
  const [noteTitle, setNoteTitle] = useState<string>("");
  const [noteContent, setNoteContent] = useState<string>("");
  const [noteCategory, setNoteCategory] = useState<string>("research");
  const [noteTags, setNoteTags] = useState<string>("ai, architecture");
  const [noteCollectionId, setNoteCollectionId] = useState<string>("");

  // Referenced Collection creation form state
  const [newCollectionName, setNewCollectionName] = useState<string>("");

  const loadNotesAndCollections = async (
    q = noteQuery,
    cat = noteFilterCategory,
    colId = noteFilterCollection,
    pageIdx = page
  ) => {
    setLoadingNotes(true);
    setNoteError(null);
    try {
      const params = new URLSearchParams();
      if (q.trim()) params.set("q", q.trim());
      if (cat) params.set("category", cat);
      if (colId) params.set("collection_id", colId);
      params.set("limit", String(PAGE_SIZE));
      params.set("offset", String(pageIdx * PAGE_SIZE));

      const [res, statsRes, colsRes] = await Promise.all([
        apiRequest(`/api/notes?${params.toString()}`),
        apiRequest("/api/notes/stats"),
        apiRequest("/api/note-collections"),
      ]);
      setNotes(res.notes || []);
      setTotalNotes(res.total ?? (res.notes || []).length);
      setNoteStats(statsRes);
      setCollections(colsRes.collections || []);
      if (res.storage) setNoteStorage(res.storage);
    } catch (err: any) {
      setNoteError(err.message || "Failed to load research notes.");
    } finally {
      setLoadingNotes(false);
    }
  };

  useEffect(() => {
    loadNotesAndCollections(noteQuery, noteFilterCategory, noteFilterCollection, page);
  }, [noteQuery, noteFilterCategory, noteFilterCollection, page]);

  const resetForm = () => {
    setEditingNoteId(null);
    setNoteTitle("");
    setNoteContent("");
    setNoteCategory("research");
    setNoteTags("ai, architecture");
    setNoteCollectionId("");
  };

  const handleSaveNote = async (e: React.FormEvent) => {
    e.preventDefault();
    setNoteError(null);
    if (!noteTitle.trim() || !noteContent.trim()) {
      setNoteError("Both title and content are required.");
      return;
    }

    const payload = {
      title: noteTitle.trim(),
      content: noteContent.trim(),
      category: noteCategory,
      tags: noteTags
        .split(",")
        .map((t) => t.trim())
        .filter(Boolean),
      collection_id: noteCollectionId || null,
    };

    try {
      if (editingNoteId) {
        await apiRequest(`/api/notes/${editingNoteId}`, {
          method: "PUT",
          body: JSON.stringify(payload),
        });
      } else {
        await apiRequest("/api/notes", {
          method: "POST",
          body: JSON.stringify({ ...payload, pinned: false }),
        });
      }
      resetForm();
      await loadNotesAndCollections();
    } catch (err: any) {
      setNoteError(err.message || "Could not save note.");
    }
  };

  const handleCreateCollection = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!newCollectionName.trim()) return;
    setNoteError(null);
    try {
      const res = await apiRequest("/api/note-collections", {
        method: "POST",
        body: JSON.stringify({ name: newCollectionName.trim(), description: "Workspace folder" }),
      });
      setNewCollectionName("");
      if (res.collection?.id) {
        setNoteCollectionId(res.collection.id);
      }
      await loadNotesAndCollections();
    } catch (err: any) {
      setNoteError(err.message || "Could not create collection.");
    }
  };

  const handleStartEdit = (note: any) => {
    setEditingNoteId(note.id);
    setNoteTitle(note.title || "");
    setNoteContent(note.content || "");
    setNoteCategory(note.category || "research");
    setNoteTags((note.tags || []).join(", "));
    setNoteCollectionId(note.collection_id || "");
  };

  const handleTogglePinNote = async (note: any) => {
    setNoteError(null);
    try {
      await apiRequest(`/api/notes/${note.id}`, {
        method: "PATCH",
        body: JSON.stringify({ pinned: !note.metadata?.pinned }),
      });
      await loadNotesAndCollections();
    } catch (err: any) {
      setNoteError(err.message || "Could not update note.");
    }
  };

  const handleDeleteNote = async (noteId: string) => {
    setNoteError(null);
    try {
      await apiRequest(`/api/notes/${noteId}`, { method: "DELETE" });
      if (editingNoteId === noteId) resetForm();
      await loadNotesAndCollections();
    } catch (err: any) {
      setNoteError(err.message || "Could not delete note.");
    }
  };

  const totalPages = Math.max(1, Math.ceil(totalNotes / PAGE_SIZE));

  return (
    <div className="space-y-8 max-w-5xl mx-auto">
      {/* 1. SQL Conversation History (PostgreSQL / SQLite LEFT JOIN) */}
      <div className="space-y-5">
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-[#D4AF37]/25 pb-4">
          <div>
            <h2 className="text-xl font-bold text-[#FFFFFF] flex items-center gap-2.5">
              <History className="w-5 h-5 text-[#D4AF37]" />
              Conversation History ({conversations.length})
            </h2>
            <p className="text-xs text-[#BDBDBD] mt-0.5">
              Resume any saved General AI session or delete individual / all chat history.
            </p>
          </div>

          {conversations.length > 0 && (
            <button onClick={onClearAllConversations} className="btn-destructive">
              <Trash2 className="w-4 h-4" />
              Clear All Chat History
            </button>
          )}
        </div>

        {conversations.length === 0 ? (
          <div className="surface-card text-center py-12 space-y-3">
            <p className="text-sm text-[#BDBDBD]">No saved chat sessions in history.</p>
            <button onClick={onStartNewChat} className="btn-primary">
              Start a New Chat
            </button>
          </div>
        ) : (
          <div className="space-y-3">
            {conversations.map((c) => (
              <div
                key={c.id}
                className="surface-card flex flex-wrap items-center justify-between gap-3 py-4"
              >
                <div>
                  <div className="text-sm font-bold text-[#FFFFFF]">{c.title}</div>
                  <div className="text-xs text-[#BDBDBD] mt-0.5">
                    {c.message_count} messages • {c.author_name || "Omniscient User"}
                  </div>
                </div>
                <div className="flex items-center gap-2">
                  <button onClick={() => onSelectConversation(c.id)} className="btn-primary">
                    Open Session
                  </button>
                  <button
                    onClick={() => onDeleteConversation(c.id)}
                    className="btn-destructive"
                    title="Delete this conversation"
                  >
                    <Trash2 className="w-4 h-4" />
                    Delete
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>

      {/* 2. NoSQL MongoDB Research Notes CRUD + Referenced Collections */}
      <div className="surface-card space-y-4">
        <div className="flex flex-wrap items-center justify-between gap-2 border-b border-[#D4AF37]/20 pb-3">
          <div>
            <h3 className="text-base font-bold text-[#FFFFFF] flex items-center gap-2">
              <StickyNote className="w-4 h-4 text-[#D4AF37]" />
              Workspace Research Notes ({totalNotes})
            </h3>
            <p className="text-xs text-[#BDBDBD] mt-0.5">
              MongoDB embedded metadata & revisions + referenced collections ({noteStorage}).
            </p>
          </div>
          {noteStats && (
            <div className="flex flex-wrap items-center gap-2 text-[11px] font-mono text-[#D4AF37]">
              <span>Pinned: {noteStats.pinned || 0}</span>
              {noteStats.by_category?.map((c: any) => (
                <span
                  key={c.category}
                  className="px-2 py-0.5 rounded bg-[#0A0A0A] border border-[#D4AF37]/30"
                >
                  {c.category}: {c.count}
                </span>
              ))}
            </div>
          )}
        </div>

        {noteError && (
          <div className="p-3 rounded-lg bg-[#000000] border border-[#B22222] text-xs text-[#B22222] flex items-center justify-between">
            <span>{noteError}</span>
            <button type="button" onClick={() => setNoteError(null)} className="text-[#FFFFFF]">
              <X className="w-3.5 h-3.5" />
            </button>
          </div>
        )}

        {/* Create Referenced Collection */}
        <form onSubmit={handleCreateCollection} className="flex flex-wrap gap-2">
          <input
            type="text"
            value={newCollectionName}
            onChange={(e) => setNewCollectionName(e.target.value)}
            placeholder="New note collection / folder (referenced entity)..."
            className="input-field flex-1 min-w-[220px]"
          />
          <button type="submit" className="btn-secondary">
            <FolderPlus className="w-3.5 h-3.5 text-[#D4AF37]" />
            Add Collection
          </button>
        </form>

        {/* Create or Edit Note Form */}
        <form onSubmit={handleSaveNote} className="space-y-3 p-4 rounded-xl bg-[#0A0A0A] border border-[#D4AF37]/20">
          <div className="flex items-center justify-between">
            <span className="text-[11px] font-mono uppercase text-[#D4AF37]">
              {editingNoteId ? "Editing Note" : "Create New Note"}
            </span>
            {editingNoteId && (
              <button type="button" onClick={resetForm} className="text-xs text-[#BDBDBD] hover:text-[#FFFFFF]">
                Cancel Edit
              </button>
            )}
          </div>
          <div className="grid grid-cols-1 md:grid-cols-4 gap-3">
            <input
              type="text"
              required
              value={noteTitle}
              onChange={(e) => setNoteTitle(e.target.value)}
              placeholder="Note title..."
              className="input-field"
            />
            <select
              value={noteCategory}
              onChange={(e) => setNoteCategory(e.target.value)}
              className="input-field"
            >
              <option value="research">research</option>
              <option value="general">general</option>
              <option value="code">code</option>
              <option value="edtech">edtech</option>
            </select>
            <select
              value={noteCollectionId}
              onChange={(e) => setNoteCollectionId(e.target.value)}
              className="input-field"
            >
              <option value="">No Collection</option>
              {collections.map((col) => (
                <option key={col.id} value={col.id}>
                  {col.name}
                </option>
              ))}
            </select>
            <input
              type="text"
              value={noteTags}
              onChange={(e) => setNoteTags(e.target.value)}
              placeholder="Tags (comma separated)..."
              className="input-field"
            />
          </div>
          <div className="flex flex-col sm:flex-row gap-3">
            <textarea
              required
              rows={2}
              value={noteContent}
              onChange={(e) => setNoteContent(e.target.value)}
              placeholder="Capture research findings, code snippets, or key takeaways..."
              className="input-field flex-1"
            />
            <button type="submit" className="btn-primary self-end">
              <Plus className="w-4 h-4" />
              {editingNoteId ? "Update Note" : "Save Note"}
            </button>
          </div>
        </form>

        {/* Search, Category & Collection Filters */}
        <div className="flex flex-wrap gap-2">
          <div className="relative flex-1 min-w-[200px]">
            <Search className="w-3.5 h-3.5 text-[#777777] absolute left-3 top-2.5" />
            <input
              type="text"
              value={noteQuery}
              onChange={(e) => {
                setPage(0);
                setNoteQuery(e.target.value);
              }}
              placeholder="Search notes by keyword..."
              className="input-field w-full pl-8"
            />
          </div>
          <select
            value={noteFilterCategory}
            onChange={(e) => {
              setPage(0);
              setNoteFilterCategory(e.target.value);
            }}
            className="input-field"
          >
            <option value="">All Categories</option>
            <option value="research">research</option>
            <option value="general">general</option>
            <option value="code">code</option>
            <option value="edtech">edtech</option>
          </select>
          <select
            value={noteFilterCollection}
            onChange={(e) => {
              setPage(0);
              setNoteFilterCollection(e.target.value);
            }}
            className="input-field"
          >
            <option value="">All Collections</option>
            {collections.map((col) => (
              <option key={col.id} value={col.id}>
                {col.name}
              </option>
            ))}
          </select>
        </div>

        {/* Notes Grid (Loading / Empty / Data states) */}
        {loadingNotes ? (
          <div className="py-8 text-center text-xs text-[#BDBDBD]">Loading notes...</div>
        ) : notes.length === 0 ? (
          <div className="py-8 text-center text-xs text-[#777777]">
            No matching notes found. Create your first research note above.
          </div>
        ) : (
          <div className="grid grid-cols-1 md:grid-cols-2 gap-3">
            {notes.map((n) => (
              <div
                key={n.id}
                className="p-4 rounded-xl border border-[#D4AF37]/25 bg-[#0A0A0A] space-y-2"
              >
                <div className="flex items-start justify-between gap-2">
                  <div>
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="text-[10px] font-mono uppercase px-2 py-0.5 rounded bg-[#000000] border border-[#D4AF37]/30 text-[#D4AF37]">
                        {n.category} • {n.metadata?.word_count || 0} words
                      </span>
                      {n.collection_name && (
                        <span className="text-[10px] font-mono px-2 py-0.5 rounded bg-[#111111] border border-[#D4AF37]/25 text-[#FFFFFF]">
                          {n.collection_name}
                        </span>
                      )}
                      {n.revisions?.length > 0 && (
                        <span className="text-[10px] font-mono text-[#777777]">
                          rev {n.revisions.length}
                        </span>
                      )}
                    </div>
                    <h4 className="text-sm font-bold text-[#FFFFFF] mt-1">{n.title}</h4>
                  </div>
                  <div className="flex items-center gap-1">
                    <button
                      type="button"
                      onClick={() => handleStartEdit(n)}
                      className="p-1.5 rounded border border-[#D4AF37]/20 text-[#BDBDBD] hover:text-[#D4AF37]"
                      title="Edit note"
                    >
                      <Edit3 className="w-3.5 h-3.5" />
                    </button>
                    <button
                      type="button"
                      onClick={() => handleTogglePinNote(n)}
                      className={`p-1.5 rounded border ${
                        n.metadata?.pinned
                          ? "border-[#D4AF37] text-[#D4AF37] bg-[#111111]"
                          : "border-[#D4AF37]/20 text-[#777777] hover:text-[#FFFFFF]"
                      }`}
                      title="Pin / Unpin note"
                    >
                      <Pin className="w-3.5 h-3.5" />
                    </button>
                    <button
                      type="button"
                      onClick={() => handleDeleteNote(n.id)}
                      className="p-1.5 rounded border border-[#B22222]/40 text-[#B22222] hover:bg-[#B22222]/15"
                      title="Delete note"
                    >
                      <Trash2 className="w-3.5 h-3.5" />
                    </button>
                  </div>
                </div>
                <p className="text-xs text-[#BDBDBD] whitespace-pre-wrap">{n.content}</p>
                {n.tags?.length > 0 && (
                  <div className="flex flex-wrap gap-1.5 pt-1">
                    {n.tags.map((t: string, idx: number) => (
                      <span
                        key={idx}
                        className="text-[10px] font-mono px-2 py-0.5 rounded bg-[#111111] text-[#D4AF37]"
                      >
                        #{t}
                      </span>
                    ))}
                  </div>
                )}
              </div>
            ))}
          </div>
        )}

        {/* Pagination Controls */}
        {totalPages > 1 && (
          <div className="flex items-center justify-between pt-2 border-t border-[#D4AF37]/15 text-xs text-[#BDBDBD]">
            <span>
              Page {page + 1} of {totalPages} ({totalNotes} total)
            </span>
            <div className="flex items-center gap-2">
              <button
                type="button"
                disabled={page === 0}
                onClick={() => setPage((p) => Math.max(0, p - 1))}
                className="btn-secondary py-1 px-3 disabled:opacity-40"
              >
                Previous
              </button>
              <button
                type="button"
                disabled={page + 1 >= totalPages}
                onClick={() => setPage((p) => p + 1)}
                className="btn-secondary py-1 px-3 disabled:opacity-40"
              >
                Next
              </button>
            </div>
          </div>
        )}
      </div>
    </div>
  );
};
