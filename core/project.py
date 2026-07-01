"""Projection layer: turns a CanonicalProfile (internal, fixed shape) into
whatever output shape a runtime config asks for.

This is deliberately kept separate from CanonicalProfile/merge.py — the
internal record never changes shape; only this layer reads a config and
re-projects it. That separation is what lets the engine support arbitrary
configs with zero code changes.
"""
from __future__ import annotations

import re
from typing import Any

from core.models import CanonicalProfile
from core.normalize import normalize_phone, normalize_skill

DEFAULT_CONFIG = {
    "fields": [
        {"path": "candidate_id", "type": "string"},
        {"path": "full_name", "type": "string"},
        {"path": "emails", "type": "string[]"},
        {"path": "phones", "type": "string[]"},
        {"path": "location", "type": "object"},
        {"path": "links", "type": "object"},
        {"path": "headline", "type": "string"},
        {"path": "years_experience", "type": "number"},
        {"path": "skills", "type": "object[]"},
        {"path": "experience", "type": "object[]"},
        {"path": "education", "type": "object[]"},
        {"path": "provenance", "type": "object[]"},
        {"path": "overall_confidence", "type": "number"},
    ],
    "include_confidence": True,
    "include_provenance": True,
    "on_missing": "null",  # "null" | "omit" | "error"
}


class ProjectionError(Exception):
    pass


def _get_nested(data: dict[str, Any], from_path: str) -> Any:
    """Resolve a dotted/bracketed path like 'emails[0]' or 'skills[].name'
    against the canonical dict. Supports a single trailing '[]' projection
    (collect a field across a list) since that's what the spec's example
    config uses ('skills[].name')."""
    # list projection: "skills[].name" -> map over data["skills"], pull "name"
    m = re.match(r"^([A-Za-z_]+)\[\]\.(.+)$", from_path)
    if m:
        list_field, sub = m.group(1), m.group(2)
        items = data.get(list_field)
        if not isinstance(items, list):
            return None
        return [item.get(sub) if isinstance(item, dict) else None for item in items]

    # indexed access: "emails[0]" or "phones[0]"
    m = re.match(r"^([A-Za-z_]+)\[(\d+)\]$", from_path)
    if m:
        list_field, idx = m.group(1), int(m.group(2))
        items = data.get(list_field)
        if isinstance(items, list) and idx < len(items):
            return items[idx]
        return None

    # dotted nested access: "location.city"
    cur: Any = data
    for part in from_path.split("."):
        if isinstance(cur, dict):
            cur = cur.get(part)
        else:
            return None
    return cur


def _apply_normalize(value: Any, normalize: str | None) -> Any:
    if normalize is None or value is None:
        return value
    if normalize.upper() == "E164":
        if isinstance(value, list):
            return [normalize_phone(v) for v in value]
        return normalize_phone(value)
    if normalize.lower() == "canonical":
        if isinstance(value, list):
            return [normalize_skill(v) for v in value]
        return normalize_skill(value)
    return value


def project(profile: CanonicalProfile, config: dict[str, Any] | None = None) -> dict[str, Any]:
    """Reshape one canonical profile per `config`. Raises ProjectionError if
    on_missing == "error" and a required field is missing."""
    cfg = config or DEFAULT_CONFIG
    data = profile.to_dict()
    on_missing = cfg.get("on_missing", "null")
    include_confidence = cfg.get("include_confidence", True)
    include_provenance = cfg.get("include_provenance", True)

    out: dict[str, Any] = {}
    for fdef in cfg.get("fields", []):
        out_path = fdef["path"]
        from_path = fdef.get("from", out_path)
        required = fdef.get("required", False)
        normalize = fdef.get("normalize")

        if out_path == "overall_confidence" and not include_confidence:
            continue
        if out_path == "provenance" and not include_provenance:
            continue

        value = _get_nested(data, from_path)
        value = _apply_normalize(value, normalize)

        if value is None or value == [] or value == {}:
            if required:
                if on_missing == "error":
                    raise ProjectionError(f"required field '{out_path}' (from '{from_path}') is missing")
                elif on_missing == "omit":
                    continue
                # else fall through and emit null
            elif on_missing == "omit" and value in (None, [], {}):
                continue

        _set_nested(out, out_path, value)

    return out


def _set_nested(out: dict[str, Any], path: str, value: Any) -> None:
    parts = path.split(".")
    cur = out
    for p in parts[:-1]:
        cur = cur.setdefault(p, {})
    cur[parts[-1]] = value
