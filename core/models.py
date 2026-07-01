"""Canonical candidate profile data model.

This is the *internal* representation produced by merge.py. It is
intentionally richer than any single output schema — the projection layer
(project.py) reshapes it into whatever the runtime config asks for.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Optional


@dataclass
class Skill:
    name: str
    confidence: float
    sources: list[str] = field(default_factory=list)


@dataclass
class Experience:
    company: Optional[str] = None
    title: Optional[str] = None
    start: Optional[str] = None  # YYYY-MM
    end: Optional[str] = None    # YYYY-MM or "present"
    summary: Optional[str] = None


@dataclass
class Education:
    institution: Optional[str] = None
    degree: Optional[str] = None
    field: Optional[str] = None
    end_year: Optional[int] = None


@dataclass
class Location:
    city: Optional[str] = None
    region: Optional[str] = None
    country: Optional[str] = None  # ISO-3166 alpha-2


@dataclass
class Links:
    linkedin: Optional[str] = None
    github: Optional[str] = None
    portfolio: Optional[str] = None
    other: list[str] = field(default_factory=list)


@dataclass
class ProvenanceEntry:
    field: str
    source: str
    method: str  # e.g. "direct", "merged:csv+github", "inferred"


@dataclass
class CanonicalProfile:
    candidate_id: str
    full_name: Optional[str] = None
    emails: list[str] = field(default_factory=list)
    phones: list[str] = field(default_factory=list)
    location: Location = field(default_factory=Location)
    links: Links = field(default_factory=Links)
    headline: Optional[str] = None
    years_experience: Optional[float] = None
    skills: list[Skill] = field(default_factory=list)
    experience: list[Experience] = field(default_factory=list)
    education: list[Education] = field(default_factory=list)
    provenance: list[ProvenanceEntry] = field(default_factory=list)
    overall_confidence: float = 0.0

    def to_dict(self) -> dict[str, Any]:
        return {
            "candidate_id": self.candidate_id,
            "full_name": self.full_name,
            "emails": self.emails,
            "phones": self.phones,
            "location": {
                "city": self.location.city,
                "region": self.location.region,
                "country": self.location.country,
            },
            "links": {
                "linkedin": self.links.linkedin,
                "github": self.links.github,
                "portfolio": self.links.portfolio,
                "other": self.links.other,
            },
            "headline": self.headline,
            "years_experience": self.years_experience,
            "skills": [
                {"name": s.name, "confidence": s.confidence, "sources": s.sources}
                for s in self.skills
            ],
            "experience": [
                {
                    "company": e.company,
                    "title": e.title,
                    "start": e.start,
                    "end": e.end,
                    "summary": e.summary,
                }
                for e in self.experience
            ],
            "education": [
                {
                    "institution": ed.institution,
                    "degree": ed.degree,
                    "field": ed.field,
                    "end_year": ed.end_year,
                }
                for ed in self.education
            ],
            "provenance": [
                {"field": p.field, "source": p.source, "method": p.method}
                for p in self.provenance
            ],
            "overall_confidence": round(self.overall_confidence, 3),
        }


@dataclass
class RawRecord:
    """One record extracted from one source, *before* merging.

    Field values are stored under canonical field names already, but are not
    yet normalized or merged with other sources. Each value carries its own
    per-field confidence (set during extraction, based on how directly the
    source supports that field).
    """
    source_type: str            # "csv" | "ats_json" | "github" | "linkedin" | "resume" | "notes"
    source_id: str              # e.g. file path or URL, for traceability
    match_keys: dict[str, str]  # e.g. {"email": "...", "github_user": "..."}
    fields: dict[str, Any] = field(default_factory=dict)
    field_confidence: dict[str, float] = field(default_factory=dict)
    warnings: list[str] = field(default_factory=list)
