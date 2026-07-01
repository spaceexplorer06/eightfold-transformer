"""Source-specific extractors.

Each extractor takes a detected source and returns zero or more RawRecord
objects (zero/empty if the source is missing, empty, or malformed — per the
constraint "a missing or garbage source must not crash the run").

Extraction populates canonical *field names* but does NOT normalize values
(that's normalize.py's job, applied uniformly during merge) — keeping
extraction and normalization separate makes both easier to test and reason
about independently.
"""
from __future__ import annotations

import csv
import json
import os
import re
import urllib.request
import urllib.error
from typing import Any

from core.models import RawRecord
from core.detect import DetectedSource


def _safe_read_text(path: str) -> str | None:
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            return f.read()
    except OSError:
        return None


# --- CSV (structured) -------------------------------------------------

def extract_csv(src: DetectedSource) -> list[RawRecord]:
    text = _safe_read_text(src.path_or_url)
    if not text or not text.strip():
        return []
    records: list[RawRecord] = []
    try:
        reader = csv.DictReader(text.splitlines())
    except csv.Error:
        return []
    for row in reader:
        if not row or all((v is None or str(v).strip() == "") for v in row.values()):
            continue
        row = {(k or "").strip().lower(): (v.strip() if isinstance(v, str) else v) for k, v in row.items()}
        name = row.get("name") or row.get("full_name")
        email = row.get("email")
        phone = row.get("phone")
        company = row.get("current_company") or row.get("company")
        title = row.get("title")
        warnings = []
        fields: dict[str, Any] = {}
        conf: dict[str, float] = {}
        if name:
            fields["full_name"] = name
            conf["full_name"] = 0.9
        if email:
            fields["emails"] = [email]
            conf["emails"] = 0.95
        if phone:
            fields["phones"] = [phone]
            conf["phones"] = 0.85
        if company or title:
            fields["experience"] = [{"company": company, "title": title, "start": None, "end": "present"}]
            conf["experience"] = 0.7
        if not fields:
            warnings.append("row had no recognizable fields")
            continue
        records.append(RawRecord(
            source_type="csv",
            source_id=src.path_or_url,
            match_keys={"email": (email or "").lower()} if email else {"name": (name or "").lower()},
            fields=fields,
            field_confidence=conf,
            warnings=warnings,
        ))
    return records


# --- ATS JSON (structured, own field names) -----------------------------

# Maps several plausible ATS field-name spellings to our canonical names.
_ATS_FIELD_MAP = {
    "candidate_name": "full_name", "candidateName": "full_name", "name": "full_name",
    "email_address": "emails", "emailAddress": "emails", "email": "emails", "emails": "emails",
    "phone_number": "phones", "phoneNumber": "phones", "phone": "phones", "mobile": "phones",
    "current_title": "headline", "currentTitle": "headline", "title": "headline",
    "skill_set": "skills", "skillSet": "skills", "skills": "skills",
    "work_history": "experience", "workHistory": "experience", "experience": "experience",
    "city": "city", "location_city": "city",
    "country": "country", "location_country": "country",
}


def extract_ats_json(src: DetectedSource) -> list[RawRecord]:
    text = _safe_read_text(src.path_or_url)
    if not text or not text.strip():
        return []
    try:
        data = json.loads(text)
    except json.JSONDecodeError:
        return []
    candidates = data if isinstance(data, list) else [data]
    records: list[RawRecord] = []
    for cand in candidates:
        if not isinstance(cand, dict):
            continue
        fields: dict[str, Any] = {}
        conf: dict[str, float] = {}
        city = country = None
        for raw_key, value in cand.items():
            canon = _ATS_FIELD_MAP.get(raw_key)
            if canon is None:
                continue
            if value in (None, "", [], {}):
                continue
            if canon == "city":
                city = value
                continue
            if canon == "country":
                country = value
                continue
            if canon == "emails" and isinstance(value, str):
                value = [value]
            if canon == "phones" and isinstance(value, str):
                value = [value]
            if canon == "skills" and isinstance(value, list):
                value = [{"name": s, "confidence": 0.7, "sources": ["ats_json"]} if isinstance(s, str) else s for s in value]
            if canon == "experience" and isinstance(value, list):
                norm_exp = []
                for e in value:
                    if not isinstance(e, dict):
                        continue
                    norm_exp.append({
                        "company": e.get("company") or e.get("employer"),
                        "title": e.get("title") or e.get("role"),
                        "start": e.get("start") or e.get("from"),
                        "end": e.get("end") or e.get("to"),
                        "summary": e.get("summary") or e.get("description"),
                    })
                value = norm_exp
            fields[canon] = value
            conf[canon] = 0.85
        if city or country:
            fields["location"] = {"city": city, "country": country}
            conf["location"] = 0.8
        if not fields:
            continue
        emails = fields.get("emails") or []
        match_keys = {"email": emails[0].lower()} if emails else {"name": str(fields.get("full_name", "")).lower()}
        records.append(RawRecord(
            source_type="ats_json", source_id=src.path_or_url,
            match_keys=match_keys, fields=fields, field_confidence=conf,
        ))
    return records


# --- GitHub profile (unstructured-ish: public REST API) -----------------

def extract_github(src: DetectedSource, timeout: float = 6.0) -> list[RawRecord]:
    m = re.search(r"github\.com/([A-Za-z0-9-]+)/?$", src.path_or_url.rstrip("/"))
    if not m:
        m = re.search(r"github\.com/([A-Za-z0-9-]+)", src.path_or_url)
    if not m:
        return []
    username = m.group(1)
    api_url = f"https://api.github.com/users/{username}"
    try:
        req = urllib.request.Request(api_url, headers={"User-Agent": "eightfold-transformer", "Accept": "application/vnd.github+json"})
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8"))
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, json.JSONDecodeError, OSError):
        # Network unavailable, rate-limited, or user not found: degrade gracefully.
        return [RawRecord(
            source_type="github", source_id=src.path_or_url,
            match_keys={"github_user": username.lower()},
            fields={"links": {"github": f"https://github.com/{username}"}},
            field_confidence={"links": 0.6},
            warnings=[f"GitHub API unreachable or returned an error for '{username}'; only the profile URL was kept"],
        )]

    fields: dict[str, Any] = {"links": {"github": data.get("html_url") or f"https://github.com/{username}"}}
    conf: dict[str, float] = {"links": 0.9}
    if data.get("name"):
        fields["full_name"] = data["name"]
        conf["full_name"] = 0.6  # GitHub display names are often informal
    if data.get("bio"):
        bio = re.sub(r"\s+", " ", data["bio"]).strip()
        if bio:
            fields["headline"] = bio
            conf["headline"] = 0.5
    if data.get("location"):
        loc_raw = data["location"].strip()
        # GitHub's free-text location field is sometimes just a country
        # ("India") rather than a city — try country normalization first so
        # we don't mislabel a country as a city.
        from core.normalize import normalize_country
        as_country = normalize_country(loc_raw)
        if as_country:
            fields["location"] = {"city": None, "country": as_country}
        else:
            fields["location"] = {"city": loc_raw, "country": None}
        conf["location"] = 0.4  # free text, low confidence until normalized

    # Pull languages from repos as a weak signal for skills.
    languages: dict[str, int] = {}
    try:
        repos_req = urllib.request.Request(
            f"https://api.github.com/users/{username}/repos?per_page=100&sort=updated",
            headers={"User-Agent": "eightfold-transformer", "Accept": "application/vnd.github+json"},
        )
        with urllib.request.urlopen(repos_req, timeout=timeout) as resp:
            repos = json.loads(resp.read().decode("utf-8"))
        if isinstance(repos, list):
            for r in repos:
                lang = r.get("language") if isinstance(r, dict) else None
                if lang:
                    languages[lang] = languages.get(lang, 0) + 1
    except (urllib.error.URLError, urllib.error.HTTPError, TimeoutError, json.JSONDecodeError, OSError):
        pass

    if languages:
        total = sum(languages.values())
        fields["skills"] = [
            {"name": lang, "confidence": round(0.4 + 0.4 * (count / total), 2), "sources": ["github_repos"]}
            for lang, count in sorted(languages.items(), key=lambda kv: -kv[1])
        ]
        conf["skills"] = 0.6

    return [RawRecord(
        source_type="github", source_id=src.path_or_url,
        match_keys={"github_user": username.lower()},
        fields=fields, field_confidence=conf,
    )]


# --- LinkedIn (unstructured-ish, but no public API: only URL is reliable) -

def extract_linkedin(src: DetectedSource) -> list[RawRecord]:
    # LinkedIn has no public unauthenticated API; scraping is against ToS and
    # unreliable. We deliberately only capture the profile URL itself and
    # flag the rest as unavailable rather than fabricating data.
    m = re.search(r"linkedin\.com/in/([A-Za-z0-9-]+)", src.path_or_url)
    handle = m.group(1) if m else None
    return [RawRecord(
        source_type="linkedin", source_id=src.path_or_url,
        match_keys={"linkedin_handle": (handle or "").lower()} if handle else {},
        fields={"links": {"linkedin": src.path_or_url}},
        field_confidence={"links": 0.9},
        warnings=["LinkedIn has no public API; only the profile URL was extracted, not profile fields"],
    )]


# --- Resume (unstructured prose: PDF / DOCX) -----------------------------

_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_PHONE_RE = re.compile(r"(\+?\d[\d\-\s()]{8,}\d)")


def _resume_text_from_pdf(path: str) -> str:
    try:
        import pdfplumber
    except ImportError:
        return ""
    text = []
    try:
        with pdfplumber.open(path) as pdf:
            for page in pdf.pages:
                t = page.extract_text() or ""
                text.append(t)
    except Exception:
        return ""
    return "\n".join(text)


def _resume_text_from_docx(path: str) -> str:
    try:
        import docx
    except ImportError:
        return ""
    try:
        d = docx.Document(path)
        return "\n".join(p.text for p in d.paragraphs)
    except Exception:
        return ""


def extract_resume(src: DetectedSource) -> list[RawRecord]:
    ext = os.path.splitext(src.path_or_url)[1].lower()
    if ext == ".pdf":
        text = _resume_text_from_pdf(src.path_or_url)
    elif ext == ".docx":
        text = _resume_text_from_docx(src.path_or_url)
    else:
        text = _safe_read_text(src.path_or_url) or ""

    if not text or not text.strip():
        return [RawRecord(
            source_type="resume", source_id=src.path_or_url, match_keys={},
            fields={}, warnings=["resume file was empty or could not be parsed"],
        )]

    fields: dict[str, Any] = {}
    conf: dict[str, float] = {}

    emails = _EMAIL_RE.findall(text)
    if emails:
        fields["emails"] = list(dict.fromkeys(emails))
        conf["emails"] = 0.8

    phones = _PHONE_RE.findall(text)
    phones = [p.strip() for p in phones if len(re.sub(r"\D", "", p)) >= 8]
    if phones:
        fields["phones"] = list(dict.fromkeys(phones))[:3]
        conf["phones"] = 0.6

    # Name: assume first non-empty line that looks like a name (1-4 capitalized words).
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        words = line.split()
        if 1 <= len(words) <= 4 and all(w[:1].isupper() for w in words if w[:1].isalpha()):
            fields["full_name"] = line
            conf["full_name"] = 0.5
            break

    # Skills: look for a "Skills" section, ending at the next recognized
    # section header or a blank line (whichever comes first). PDF text
    # extraction often drops blank lines entirely, so a known-header
    # boundary is the more reliable terminator in practice.
    _SECTION_HEADERS = {"summary", "experience", "work experience", "education",
                         "projects", "certifications", "languages", "awards", "interests"}
    skills_match = re.search(r"(?im)^\s*skills?\s*[:\-]?\s*$", text)
    if skills_match:
        after = text[skills_match.end():]
        lines = after.split("\n")
        if lines and not lines[0].strip():
            lines = lines[1:]
        chunk_lines = []
        for ln in lines:
            if ln.strip().lower().rstrip(":") in _SECTION_HEADERS:
                break
            if not ln.strip():
                break
            chunk_lines.append(ln)
        chunk = "\n".join(chunk_lines)
        # Stop at the first colon-led sub-label (e.g. "Soft Skills:") — what
        # follows it is prose, not a flat skill list, and comma-splitting it
        # produces garbage fragments.
        candidates = re.split(r"[,\n•·|]", chunk)
        skills = []
        for c in candidates:
            c = c.strip(" -\t")
            if not c or ":" in c:
                continue
            # Reject fragments that look like a PDF line-wrap merge, e.g.
            # "PythonforAI(NumPy" — long word with no spaces containing a
            # parenthesis, or a short orphan tail like "tion".
            if "(" in c and " " not in c.split("(")[0]:
                continue
            if len(c) <= 4 and c.isalpha() and c.islower():
                continue
            skills.append(c)
        skills = [s for s in skills if 1 <= len(s) <= 30][:25]
        if skills:
            fields["skills"] = [{"name": s, "confidence": 0.55, "sources": ["resume"]} for s in skills]
            conf["skills"] = 0.55

    match_keys = {"email": fields["emails"][0].lower()} if fields.get("emails") else (
        {"name": fields["full_name"].lower()} if fields.get("full_name") else {}
    )
    warnings = [] if fields else ["could not extract any recognizable fields from resume text"]
    return [RawRecord(
        source_type="resume", source_id=src.path_or_url,
        match_keys=match_keys, fields=fields, field_confidence=conf, warnings=warnings,
    )]


# --- Recruiter notes (free text) -----------------------------------------

def extract_notes(src: DetectedSource) -> list[RawRecord]:
    text = _safe_read_text(src.path_or_url)
    if not text or not text.strip():
        return []
    fields: dict[str, Any] = {}
    conf: dict[str, float] = {}
    emails = _EMAIL_RE.findall(text)
    if emails:
        fields["emails"] = list(dict.fromkeys(emails))
        conf["emails"] = 0.7
    # Notes rarely carry structured fields reliably; we mainly keep them as
    # a free-text headline supplement when nothing else is present.
    first_line = next((l.strip() for l in text.splitlines() if l.strip()), None)
    if first_line and "headline" not in fields:
        fields["headline"] = first_line[:200]
        conf["headline"] = 0.3
    match_keys = {"email": fields["emails"][0].lower()} if fields.get("emails") else {}
    return [RawRecord(
        source_type="notes", source_id=src.path_or_url,
        match_keys=match_keys, fields=fields, field_confidence=conf,
    )]


EXTRACTORS = {
    "csv": extract_csv,
    "ats_json": extract_ats_json,
    "github": extract_github,
    "linkedin": extract_linkedin,
    "resume": extract_resume,
    "notes": extract_notes,
}


def extract(src: DetectedSource) -> list[RawRecord]:
    fn = EXTRACTORS.get(src.kind)
    if fn is None:
        return []
    try:
        return fn(src)
    except Exception as e:  # noqa: BLE001 - last-resort guard per "must not crash"
        return [RawRecord(
            source_type=src.kind, source_id=src.path_or_url, match_keys={},
            fields={}, warnings=[f"extractor raised an unexpected error: {e!r}"],
        )]
