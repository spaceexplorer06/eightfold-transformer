"""Validate a projected output dict against the requested config's field
list. Deliberately simple/explicit (no jsonschema dependency) — checks
presence (when required) and coarse type matches."""
from __future__ import annotations

from typing import Any


def _type_ok(value: Any, expected: str) -> bool:
    if value is None:
        return True  # null is always acceptable; required-ness is checked separately
    if expected == "string":
        return isinstance(value, str)
    if expected == "number":
        return isinstance(value, (int, float)) and not isinstance(value, bool)
    if expected == "object":
        return isinstance(value, dict)
    if expected.endswith("[]"):
        base = expected[:-2]
        if not isinstance(value, list):
            return False
        if base == "object":
            return all(isinstance(v, dict) for v in value)
        if base == "string":
            return all(v is None or isinstance(v, str) for v in value)
        return True
    return True  # unknown declared type: don't block on it


def validate_output(projected: dict[str, Any], config: dict[str, Any]) -> list[str]:
    """Returns a list of human-readable validation errors (empty = valid)."""
    errors: list[str] = []
    for fdef in config.get("fields", []):
        path = fdef["path"]
        required = fdef.get("required", False)
        expected_type = fdef.get("type", "")

        parts = path.split(".")
        cur = projected
        present = True
        for p in parts:
            if isinstance(cur, dict) and p in cur:
                cur = cur[p]
            else:
                present = False
                break

        if not present:
            if config.get("on_missing") != "omit" and required:
                errors.append(f"required field '{path}' missing from output")
            continue

        if required and cur is None:
            if config.get("on_missing") == "error":
                errors.append(f"required field '{path}' is null")

        if expected_type and not _type_ok(cur, expected_type):
            errors.append(f"field '{path}' expected type '{expected_type}', got {type(cur).__name__}")

    return errors
