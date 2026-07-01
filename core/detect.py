"""Detect what kind of source a given input string is.

Inputs can be: a local file path (csv/json/txt/pdf/docx) or a URL
(github.com profile, linkedin.com profile). Detection is based on extension
and simple URL pattern matching — kept explicit and inspectable rather than
"smart", since wrong detection silently corrupts the pipeline.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass


@dataclass
class DetectedSource:
    kind: str          # "csv" | "ats_json" | "github" | "linkedin" | "resume" | "notes" | "unknown"
    path_or_url: str
    reason: str


def detect_source(item: str) -> DetectedSource:
    s = item.strip()

    if re.match(r"^https?://", s, re.IGNORECASE):
        if "github.com" in s:
            return DetectedSource("github", s, "URL host matches github.com")
        if "linkedin.com" in s:
            return DetectedSource("linkedin", s, "URL host matches linkedin.com")
        return DetectedSource("unknown", s, "unrecognized URL host")

    if not os.path.exists(s):
        return DetectedSource("unknown", s, "not a URL and file does not exist")

    ext = os.path.splitext(s)[1].lower()
    if ext == ".csv":
        return DetectedSource("csv", s, "extension .csv")
    if ext == ".pdf":
        return DetectedSource("resume", s, "extension .pdf")
    if ext == ".docx":
        return DetectedSource("resume", s, "extension .docx")
    if ext == ".json":
        return DetectedSource("ats_json", s, "extension .json")
    if ext == ".txt":
        # Disambiguate: ATS-style free-text dumps vs recruiter notes.
        # Heuristic: recruiter notes are prose; ATS-ish .txt is rare in this
        # assignment (ATS source is JSON) so default .txt -> notes.
        return DetectedSource("notes", s, "extension .txt, treated as recruiter notes")

    return DetectedSource("unknown", s, f"unhandled extension '{ext}'")
