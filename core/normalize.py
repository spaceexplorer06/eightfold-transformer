"""Normalization utilities.

Kept deliberately dependency-free (no phonenumbers / dateutil) so the project
has zero external runtime requirements beyond the standard library — easier
to run end-to-end in any environment.
"""
from __future__ import annotations

import re
from typing import Optional

# --- Phone -------------------------------------------------------------

# Very small country-calling-code table covering common cases in sample data.
# Not a substitute for a full libphonenumber-style library, but deterministic
# and good enough for the assignment's scope. Falls back to "+<digits>" when
# we can't confidently infer a country.
_DEFAULT_COUNTRY_CODE = "91"  # India, matches the recruiting org's locale


def normalize_phone(raw: Optional[str], default_country_code: str = _DEFAULT_COUNTRY_CODE) -> Optional[str]:
    """Best-effort normalization to E.164 (e.g. +14155551234)."""
    if not raw or not isinstance(raw, str):
        return None
    digits = re.sub(r"[^\d+]", "", raw.strip())
    if not digits:
        return None
    if digits.startswith("+"):
        digits = "+" + re.sub(r"\D", "", digits[1:])
        return digits if len(digits) >= 8 else None
    digits = re.sub(r"\D", "", digits)
    if not digits:
        return None
    # Already has a leading country code typed without '+', e.g. 919876543210
    if digits.startswith("00"):
        digits = digits[2:]
        return "+" + digits
    if len(digits) > 10:
        return "+" + digits
    if len(digits) == 10:
        return "+" + default_country_code + digits
    return "+" + digits  # short/odd numbers: pass through, don't invent digits


# --- Dates ---------------------------------------------------------------

_MONTHS = {
    m.lower(): i + 1
    for i, m in enumerate(
        ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"]
    )
}
_MONTHS_FULL = {
    m.lower(): i + 1
    for i, m in enumerate(
        [
            "January", "February", "March", "April", "May", "June",
            "July", "August", "September", "October", "November", "December",
        ]
    )
}


def normalize_date(raw) -> Optional[str]:
    """Normalize a date-ish value to 'YYYY-MM'. Returns None if not parseable
    and 'present' if the value clearly means ongoing."""
    if raw is None:
        return None
    if isinstance(raw, (int, float)):
        # bare year
        year = int(raw)
        if 1900 < year < 2100:
            return f"{year:04d}-01"
        return None
    s = str(raw).strip()
    if not s:
        return None
    if s.lower() in {"present", "current", "now", "ongoing", "till date", "to date"}:
        return "present"

    # YYYY-MM or YYYY/MM
    m = re.match(r"^(\d{4})[-/](\d{1,2})$", s)
    if m:
        y, mo = int(m.group(1)), int(m.group(2))
        if 1 <= mo <= 12:
            return f"{y:04d}-{mo:02d}"

    # YYYY-MM-DD
    m = re.match(r"^(\d{4})[-/](\d{1,2})[-/](\d{1,2})$", s)
    if m:
        y, mo = int(m.group(1)), int(m.group(2))
        if 1 <= mo <= 12:
            return f"{y:04d}-{mo:02d}"

    # MM/YYYY or MM-YYYY
    m = re.match(r"^(\d{1,2})[-/](\d{4})$", s)
    if m:
        mo, y = int(m.group(1)), int(m.group(2))
        if 1 <= mo <= 12:
            return f"{y:04d}-{mo:02d}"

    # "Jan 2020", "January 2020", "Jan, 2020"
    m = re.match(r"^([A-Za-z]{3,9})\.?,?\s+(\d{4})$", s)
    if m:
        mon_raw, y = m.group(1).lower(), int(m.group(2))
        mo = _MONTHS.get(mon_raw[:3]) or _MONTHS_FULL.get(mon_raw)
        if mo:
            return f"{y:04d}-{mo:02d}"

    # bare year "2020"
    m = re.match(r"^(\d{4})$", s)
    if m:
        return f"{int(m.group(1)):04d}-01"

    return None  # unparseable: caller should record null rather than guess


# --- Country codes ---------------------------------------------------------

_COUNTRY_ALIASES = {
    "india": "IN", "in": "IN", "bharat": "IN",
    "united states": "US", "usa": "US", "us": "US", "united states of america": "US",
    "united kingdom": "GB", "uk": "GB", "great britain": "GB", "england": "GB",
    "canada": "CA", "germany": "DE", "france": "FR", "australia": "AU",
    "singapore": "SG", "uae": "AE", "united arab emirates": "AE",
    "netherlands": "NL", "ireland": "IE", "japan": "JP", "china": "CN",
    "brazil": "BR", "mexico": "MX", "spain": "ES", "italy": "IT",
}


def normalize_country(raw: Optional[str]) -> Optional[str]:
    if not raw:
        return None
    s = raw.strip()
    if not s:
        return None
    if re.fullmatch(r"[A-Za-z]{2}", s):
        return s.upper()
    return _COUNTRY_ALIASES.get(s.lower())  # None if unknown — don't invent


# --- Skills ------------------------------------------------------------

# Canonical skill name -> aliases. Keeps the canonical record clean even when
# sources spell things inconsistently (case, punctuation, abbreviations).
_SKILL_CANON = {
    "JavaScript": {"javascript", "js", "java script"},
    "TypeScript": {"typescript", "ts"},
    "Python": {"python", "python3", "py"},
    "Java": {"java"},
    "C++": {"c++", "cpp", "c plus plus"},
    "C": {"c lang", "c programming"},
    "Go": {"go", "golang"},
    "Rust": {"rust", "rust-lang"},
    "SQL": {"sql"},
    "PostgreSQL": {"postgres", "postgresql"},
    "MySQL": {"mysql"},
    "MongoDB": {"mongo", "mongodb"},
    "React": {"react", "react.js", "reactjs"},
    "Node.js": {"node", "node.js", "nodejs"},
    "Docker": {"docker"},
    "Kubernetes": {"k8s", "kubernetes"},
    "AWS": {"aws", "amazon web services"},
    "Machine Learning": {"ml", "machine learning"},
    "Deep Learning": {"dl", "deep learning"},
    "Linux": {"linux", "unix/linux"},
}
_ALIAS_TO_CANON = {alias: canon for canon, aliases in _SKILL_CANON.items() for alias in aliases}


def normalize_skill(raw: str) -> str:
    if not raw:
        return raw
    s = re.sub(r"\s+", " ", raw.strip())
    key = s.lower().strip(".")
    if key in _ALIAS_TO_CANON:
        return _ALIAS_TO_CANON[key]
    # Title-case unknown skills consistently rather than leaving raw casing.
    if s.isupper() and len(s) <= 5:
        return s  # likely an acronym, e.g. "SQL" not in table
    return s
