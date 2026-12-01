"""
Input Sanitization & Injection Awareness Utilities (backend/sanitize.py)
Protects against:
- XSS / dangerous HTML (`<script>`, `<iframe>`, inline `on*=` event handlers, `javascript:` URIs)
- Path traversal in uploaded filenames (`../`, null bytes, shell metacharacters)
- NoSQL operator injection (stripping `$`-prefixed keys & dotted paths from untrusted dicts)
- Control-character smuggling
"""

from pathlib import Path
import re
from typing import Any, Dict

_SCRIPT_TAG_RE = re.compile(r"<\s*(script|iframe|object|embed|style)[^>]*>.*?<\s*/\s*\1\s*>", re.I | re.S)
_EVENT_HANDLER_RE = re.compile(r"\bon[a-z]+\s*=", re.I)
_JS_PROTOCOL_RE = re.compile(r"javascript\s*:", re.I)
_CONTROL_CHARS_RE = re.compile(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f]")
_SAFE_FILENAME_RE = re.compile(r"[^A-Za-z0-9._ -]")


def sanitize_text(value: str, max_length: int = 20000) -> str:
    """Strip control bytes, executable script/iframe blocks, and inline JS handlers."""
    if not isinstance(value, str):
        return ""
    cleaned = _CONTROL_CHARS_RE.sub("", value)
    cleaned = _SCRIPT_TAG_RE.sub("", cleaned)
    cleaned = _EVENT_HANDLER_RE.sub("", cleaned)
    cleaned = _JS_PROTOCOL_RE.sub("", cleaned)
    return cleaned.strip()[:max_length]


def sanitize_filename(raw_name: str, fallback: str = "document.txt") -> str:
    """Prevent directory traversal (`../../etc/passwd`) and normalize uploaded filenames."""
    base = Path(raw_name or fallback).name
    base = base.replace("\x00", "").strip()
    safe = _SAFE_FILENAME_RE.sub("_", base)
    safe = safe.lstrip(".")
    return safe[:180] or fallback


def sanitize_mongo_filter(payload: Dict[str, Any]) -> Dict[str, Any]:
    """Strip MongoDB `$`-operator keys and dotted injection paths from untrusted dictionaries."""
    clean: Dict[str, Any] = {}
    for k, v in (payload or {}).items():
        if not isinstance(k, str) or k.startswith("$") or "." in k:
            continue
        if isinstance(v, dict):
            clean[k] = sanitize_mongo_filter(v)
        elif isinstance(v, str):
            clean[k] = sanitize_text(v, max_length=2000)
        else:
            clean[k] = v
    return clean
