"""End-to-end pipeline: detect -> extract -> normalize -> merge -> confidence
-> project-to-output -> validate.

Normalization is applied inline inside merge.py (per-field, as values are
merged) rather than as a separate global pass, since the right normalization
for a field depends on knowing which field it is — doing it during merge
avoids a second pass over every record.
"""
from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from core.detect import detect_source
from core.extract import extract
from core.merge import merge_records
from core.project import DEFAULT_CONFIG, project, ProjectionError
from core.validate import validate_output


@dataclass
class PipelineResult:
    profiles_count: int
    output: list[dict[str, Any]]
    validation_errors: dict[str, list[str]]  # candidate_id -> errors
    source_warnings: list[str]


def run_pipeline(sources: list[str], config: dict[str, Any] | None = None) -> PipelineResult:
    cfg = config or DEFAULT_CONFIG
    all_records = []
    source_warnings: list[str] = []

    for item in sources:
        detected = detect_source(item)
        if detected.kind == "unknown":
            source_warnings.append(f"could not detect source type for '{item}' ({detected.reason}); skipped")
            continue
        records = extract(detected)
        if not records:
            source_warnings.append(f"source '{item}' ({detected.kind}) produced no usable records")
        for r in records:
            source_warnings.extend(f"[{r.source_type}:{r.source_id}] {w}" for w in r.warnings)
        all_records.extend(records)

    profiles = merge_records(all_records)

    output = []
    validation_errors: dict[str, list[str]] = {}
    for profile in profiles:
        try:
            projected = project(profile, cfg)
        except ProjectionError as e:
            validation_errors[profile.candidate_id] = [str(e)]
            continue
        errors = validate_output(projected, cfg)
        if errors:
            validation_errors[profile.candidate_id] = errors
        output.append(projected)

    return PipelineResult(
        profiles_count=len(profiles),
        output=output,
        validation_errors=validation_errors,
        source_warnings=source_warnings,
    )


def load_config(path: str | None) -> dict[str, Any]:
    if not path:
        return DEFAULT_CONFIG
    with open(path, "r", encoding="utf-8") as f:
        return json.load(f)
