"""Merge RawRecords into CanonicalProfile objects.

Matching: records are grouped into one candidate when they share a match key
(email, github username, linkedin handle, or — last resort — a normalized
full name). Email is the strongest signal since it's least ambiguous; name
matching is a fallback and intentionally lower priority.

Conflict resolution policy (when two sources disagree on the same scalar
field): a fixed per-field source-priority order is used, chosen per how
reliable each source tends to be for that field. List-valued fields
(skills, experience, emails, phones) are unioned/deduplicated instead of
"won" by one source, since losing information there is worse than keeping
a slightly noisy list.
"""
from __future__ import annotations

import hashlib
import re
from typing import Any

from core.models import CanonicalProfile, Education, Experience, Links, Location, ProvenanceEntry, RawRecord, Skill
from core.normalize import normalize_country, normalize_date, normalize_phone, normalize_skill

# Lower index = higher trust, for *scalar* identity-ish fields.
_SOURCE_PRIORITY = {
    "full_name": ["csv", "ats_json", "resume", "linkedin", "github", "notes"],
    "headline": ["ats_json", "csv", "linkedin", "resume", "github", "notes"],
    "location": ["ats_json", "csv", "linkedin", "resume", "github", "notes"],
}


def _norm_name_key(name: str) -> str:
    return re.sub(r"\s+", " ", name.strip().lower())


def _group_records(records: list[RawRecord]) -> list[list[RawRecord]]:
    """Union-find style grouping by any shared match key."""
    groups: list[set[int]] = []
    key_to_group: dict[tuple[str, str], int] = {}

    for idx, rec in enumerate(records):
        keys = [(k, v) for k, v in rec.match_keys.items() if v]
        if not keys and rec.fields.get("full_name"):
            keys = [("name", _norm_name_key(rec.fields["full_name"]))]

        target_group = None
        for k in keys:
            if k in key_to_group:
                target_group = key_to_group[k]
                break

        if target_group is None:
            groups.append({idx})
            target_group = len(groups) - 1
        else:
            groups[target_group].add(idx)

        for k in keys:
            key_to_group[k] = target_group

    # Merge groups that got linked transitively via different keys discovered later.
    merged = True
    while merged:
        merged = False
        for i in range(len(groups)):
            for j in range(i + 1, len(groups)):
                if groups[i] & groups[j]:
                    groups[i] |= groups[j]
                    groups[j] = set()
                    merged = True
    groups = [g for g in groups if g]
    return [[records[i] for i in sorted(g)] for g in groups]


def _pick_scalar(field: str, group: list[RawRecord]) -> tuple[Any, str, float] | None:
    """Return (value, winning_source, confidence) for a scalar field, applying priority order."""
    candidates = [(r, r.fields[field], r.field_confidence.get(field, 0.5)) for r in group if field in r.fields and r.fields[field]]
    if not candidates:
        return None
    order = _SOURCE_PRIORITY.get(field, [])
    def rank(item):
        r, _, _ = item
        try:
            return order.index(r.source_type)
        except ValueError:
            return len(order)
    candidates.sort(key=rank)
    winner, value, conf = candidates[0]
    # Slight confidence boost if multiple sources agree.
    agree = sum(1 for _, v, _ in candidates if str(v).strip().lower() == str(value).strip().lower())
    if agree > 1:
        conf = min(0.99, conf + 0.1 * (agree - 1))
    return value, winner.source_type, conf


def _candidate_id(group: list[RawRecord]) -> str:
    seed = None
    for r in group:
        if r.match_keys.get("email"):
            seed = r.match_keys["email"]
            break
    if not seed:
        for r in group:
            if r.fields.get("full_name"):
                seed = _norm_name_key(r.fields["full_name"])
                break
    seed = seed or group[0].source_id
    return "cand_" + hashlib.sha1(seed.encode("utf-8")).hexdigest()[:10]


def merge_records(records: list[RawRecord]) -> list[CanonicalProfile]:
    groups = _group_records([r for r in records if r is not None])
    profiles: list[CanonicalProfile] = []

    for group in groups:
        if not any(r.fields for r in group):
            continue  # group with only warnings/no data contributes nothing
        profile = CanonicalProfile(candidate_id=_candidate_id(group))
        prov: list[ProvenanceEntry] = []
        field_confidences: list[float] = []

        # full_name / headline (scalar, priority order)
        for field, attr in (("full_name", "full_name"), ("headline", "headline")):
            picked = _pick_scalar(field, group)
            if picked:
                value, source, conf = picked
                setattr(profile, attr, value)
                prov.append(ProvenanceEntry(field=attr, source=source, method="priority_scalar"))
                field_confidences.append(conf)

        # location (scalar dict, priority order, then normalize)
        loc_picked = _pick_scalar("location", group)
        if loc_picked:
            raw_loc, source, conf = loc_picked
            city = raw_loc.get("city") if isinstance(raw_loc, dict) else None
            country_raw = raw_loc.get("country") if isinstance(raw_loc, dict) else None
            country = normalize_country(country_raw) if country_raw else None
            profile.location = Location(city=city, region=None, country=country)
            prov.append(ProvenanceEntry(field="location", source=source, method="priority_scalar+normalize"))
            field_confidences.append(conf if country or city else conf * 0.5)

        # emails: union, normalized to lowercase, dedup, preserve order of appearance
        emails: list[str] = []
        for r in group:
            for e in r.fields.get("emails", []) or []:
                e = e.strip().lower()
                if e and e not in emails:
                    emails.append(e)
                    prov.append(ProvenanceEntry(field="emails", source=r.source_type, method="union"))
        profile.emails = emails
        if emails:
            field_confidences.append(0.95 if len(emails) >= 1 else 0.5)

        # phones: union, normalized to E.164, dedup
        phones: list[str] = []
        for r in group:
            for p in r.fields.get("phones", []) or []:
                norm = normalize_phone(p)
                if norm and norm not in phones:
                    phones.append(norm)
                    prov.append(ProvenanceEntry(field="phones", source=r.source_type, method="union+normalize_e164"))
        profile.phones = phones
        if phones:
            field_confidences.append(0.85)

        # links: merge dict fields (linkedin/github/portfolio) + union "other"
        links = Links()
        other: list[str] = []
        for r in group:
            lk = r.fields.get("links")
            if not isinstance(lk, dict):
                continue
            if lk.get("linkedin") and not links.linkedin:
                links.linkedin = lk["linkedin"]
                prov.append(ProvenanceEntry(field="links.linkedin", source=r.source_type, method="first_present"))
            if lk.get("github") and not links.github:
                links.github = lk["github"]
                prov.append(ProvenanceEntry(field="links.github", source=r.source_type, method="first_present"))
            if lk.get("portfolio") and not links.portfolio:
                links.portfolio = lk["portfolio"]
                prov.append(ProvenanceEntry(field="links.portfolio", source=r.source_type, method="first_present"))
            for o in lk.get("other", []) or []:
                if o not in other:
                    other.append(o)
        links.other = other
        profile.links = links
        if links.linkedin or links.github or links.portfolio or other:
            field_confidences.append(0.9)

        # skills: union by canonical name, confidence = max across sources (capped), sources unioned
        skill_map: dict[str, Skill] = {}
        for r in group:
            for s in r.fields.get("skills", []) or []:
                if isinstance(s, dict):
                    name, conf = s.get("name"), s.get("confidence", 0.6)
                    sources = s.get("sources") or [r.source_type]
                else:
                    name, conf, sources = s, 0.6, [r.source_type]
                if not name:
                    continue
                canon = normalize_skill(name)
                existing = skill_map.get(canon)
                if existing:
                    existing.confidence = min(0.99, max(existing.confidence, conf) + (0.05 if r.source_type not in existing.sources else 0))
                    for src_name in sources:
                        if src_name not in existing.sources:
                            existing.sources.append(src_name)
                else:
                    skill_map[canon] = Skill(name=canon, confidence=conf, sources=list(dict.fromkeys(sources)))
        profile.skills = sorted(skill_map.values(), key=lambda sk: (-sk.confidence, sk.name))
        if profile.skills:
            prov.append(ProvenanceEntry(field="skills", source="multiple", method="union_by_canonical_name"))
            field_confidences.append(sum(s.confidence for s in profile.skills) / len(profile.skills))

        # experience: union entries, normalize dates, dedupe by (company,title,start)
        exp_list: list[Experience] = []
        seen_exp = set()
        for r in group:
            for e in r.fields.get("experience", []) or []:
                if not isinstance(e, dict):
                    continue
                start = normalize_date(e.get("start"))
                end_raw = e.get("end")
                end = "present" if (isinstance(end_raw, str) and end_raw.strip().lower() in {"present", "current", "now"}) else normalize_date(end_raw)
                key = ((e.get("company") or "").strip().lower(), (e.get("title") or "").strip().lower(), start)
                if key in seen_exp or key == ("", "", None):
                    continue
                seen_exp.add(key)
                exp_list.append(Experience(company=e.get("company"), title=e.get("title"), start=start, end=end, summary=e.get("summary")))
                prov.append(ProvenanceEntry(field="experience", source=r.source_type, method="union+normalize_dates"))
        profile.experience = exp_list
        if exp_list:
            field_confidences.append(0.75)

        # years_experience: derive from experience spans if not given directly, else take max from sources
        ye_picked = _pick_scalar("years_experience", group)
        if ye_picked:
            profile.years_experience = ye_picked[0]
            field_confidences.append(ye_picked[2])
        elif exp_list:
            months = 0
            from datetime import date
            today = date.today()
            for e in exp_list:
                if not e.start:
                    continue
                try:
                    sy, sm = map(int, e.start.split("-"))
                except ValueError:
                    continue
                if e.end == "present" or not e.end:
                    ey, em = today.year, today.month
                else:
                    try:
                        ey, em = map(int, e.end.split("-"))
                    except ValueError:
                        continue
                months += max(0, (ey - sy) * 12 + (em - sm))
            if months:
                profile.years_experience = round(months / 12, 1)
                prov.append(ProvenanceEntry(field="years_experience", source="derived", method="sum_experience_spans"))
                field_confidences.append(0.5)  # derived, not stated directly

        # education: union
        edu_list: list[Education] = []
        seen_edu = set()
        for r in group:
            for ed in r.fields.get("education", []) or []:
                if not isinstance(ed, dict):
                    continue
                key = ((ed.get("institution") or "").strip().lower(), (ed.get("degree") or "").strip().lower())
                if key in seen_edu or key == ("", ""):
                    continue
                seen_edu.add(key)
                edu_list.append(Education(institution=ed.get("institution"), degree=ed.get("degree"), field=ed.get("field"), end_year=ed.get("end_year")))
                prov.append(ProvenanceEntry(field="education", source=r.source_type, method="union"))
        profile.education = edu_list

        profile.provenance = prov
        profile.overall_confidence = round(sum(field_confidences) / len(field_confidences), 3) if field_confidences else 0.0

        profiles.append(profile)

    return profiles
