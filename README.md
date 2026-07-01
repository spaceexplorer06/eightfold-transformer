# Eightfold Engineering Intern Assignment — Multi-Source Candidate Data Transformer

Turns messy candidate data from multiple sources into one clean, canonical
profile per candidate, with a config-driven projection layer for custom
output shapes. Pure Python standard library for the core pipeline; a few
small optional dependencies for resume parsing.

## Quick start

```bash
pip install -r requirements.txt   # only needed for resume PDF/DOCX parsing
python cli.py --sources sample_inputs/recruiter.csv sample_inputs/ats.json \
    sample_inputs/rohan_resume.pdf sample_inputs/meera_resume.docx \
    sample_inputs/notes.txt https://github.com/octocat \
    --out outputs/default_output.json
```

Run with a custom projection config (matches the example in the assignment):

```bash
python cli.py --sources sample_inputs/recruiter.csv sample_inputs/ats.json \
    --config sample_inputs/custom_config.json --out outputs/custom_output.json
```

Run tests:

```bash
python -m unittest discover -s tests -v
```

`sample_inputs/` covers both required source groups: **CSV** + **ATS JSON**
(structured), **GitHub profile URL** + **resume PDF/DOCX** + **recruiter
notes .txt** (unstructured) — plus deliberately broken inputs
(`empty.csv`, `corrupt.json`, a nonexistent GitHub user) to demonstrate
graceful degradation.

## Pipeline

`detect → extract → normalize → merge → confidence → project-to-output → validate`

- **detect** (`core/detect.py`) — classifies each input string (file path or
  URL) into a source kind by extension/URL pattern. Unknown sources are
  flagged and skipped, not guessed at.
- **extract** (`core/extract.py`) — one function per source kind, each
  returning zero or more `RawRecord`s with canonical *field names* but
  unnormalized values. Wrapped in a top-level try/except so a single bad
  source can never crash the run.
- **normalize** (`core/normalize.py`) — phone → E.164 (best-effort, defaults
  to `+91` for bare 10-digit numbers since the org is India-based; never
  invents digits for ambiguous input), dates → `YYYY-MM` or `"present"`,
  country names/codes → ISO-3166 alpha-2, skill names → a canonical alias
  table (`js` → `JavaScript`, `k8s` → `Kubernetes`, etc.), unknown skills
  pass through unchanged rather than being dropped.
- **merge** (`core/merge.py`) — groups `RawRecord`s into one candidate per
  shared match key (email first, then GitHub username / LinkedIn handle,
  then normalized full name as a last resort), then merges fields. See
  "Merge / conflict policy" below.
- **confidence** — computed per-field during merge (multi-source agreement
  boosts it) and averaged into `overall_confidence` per profile.
- **project** (`core/project.py`) — reads a runtime config and reshapes the
  canonical record into the requested output: subset/rename fields via a
  `from` path (supports `field[0]` indexing and `field[].subfield`
  projection), per-field normalization override, toggle
  confidence/provenance, and `on_missing` policy (`null` / `omit` / `error`).
  The canonical record itself never changes shape — only this layer does —
  which is what makes "no code changes" for new configs true.
- **validate** (`core/validate.py`) — checks the projected output against
  the same config's field list (presence for `required` fields, coarse type
  matches). Validation errors are reported per candidate; the run still
  completes and reports a non-zero exit code if any candidate fails.

## Canonical output schema

See `core/models.py::CanonicalProfile`. Matches the assignment's default
schema field-for-field (`candidate_id`, `full_name`, `emails[]`, `phones[]`,
`location{city,region,country}`, `links{linkedin,github,portfolio,other[]}`,
`headline`, `years_experience`, `skills[{name,confidence,sources}]`,
`experience[{company,title,start,end,summary}]`,
`education[{institution,degree,field,end_year}]`, `provenance`,
`overall_confidence`).

## Merge / conflict-resolution policy

- **Match keys**: email (case-insensitive) is the primary key since it's the
  least ambiguous signal across sources. GitHub username and LinkedIn handle
  are secondary keys. Normalized full name is a last-resort fallback used
  only when a record has no stronger key — explicitly lower priority because
  names collide.
- **Scalar fields** (`full_name`, `headline`, `location`) use a fixed
  per-field source-priority order (e.g. CSV/ATS JSON outrank resume text,
  which outranks GitHub bio/location, since structured recruiter-entered
  data is more reliable than free text or informal profile fields). If
  multiple sources agree on the winning value, confidence gets a small
  boost.
- **List fields** (`emails`, `phones`, `skills`, `experience`, `education`)
  are **unioned and deduplicated**, never "won" by one source — losing a
  second email/skill because another source didn't mention it is worse than
  a slightly noisy union. Skills are deduplicated by canonical name after
  normalization (so `"js"` from one source and `"JavaScript"` from another
  collapse into one entry with `sources: ["csv", "github"]`).
- Every field in the canonical record carries a `provenance` entry recording
  which source(s) and method produced it.

## Confidence

Per-field confidence starts from how directly each extractor trusts a value
for that field (e.g. a CSV's `email` column → 0.95; a GitHub bio's inferred
headline → 0.5, since it's often informal/stale). During merge, agreement
across multiple independent sources nudges confidence up (capped at 0.99).
`overall_confidence` is the mean of all populated field confidences for that
candidate — not a single hardcoded number — so a candidate built from three
agreeing sources scores higher than one stitched together from a single
thin resume.

## Edge cases handled

1. **Missing/empty source file** (`empty.csv`) — extractor returns `[]`,
   pipeline logs a warning, run continues.
2. **Malformed source** (`corrupt.json`) — `json.JSONDecodeError` is caught,
   treated as zero records, not a crash.
3. **GitHub API unreachable / rate-limited / user not found** — the GitHub
   extractor catches all network/HTTP errors and falls back to keeping just
   the profile URL (with a warning), rather than failing the whole run. This
   is demonstrated live in the sample run (`https://github.com/octocat`
   actually hits a real rate limit in this sandboxed environment, which is a
   genuine instance of this edge case, not a simulated one).
4. **Same candidate, conflicting values across sources** (Priya Sharma: CSV
   says "Senior ML Engineer" / Acme Robotics, ATS JSON says "Staff ML
   Engineer" + Bengaluru location) — `headline`/`location` resolve via
   source priority; differing experience-title rows are kept as separate
   (deduplicated-by-key) experience entries rather than silently dropped.
5. **Resume-only candidate with no structured-source match** (Meera Iyer,
   DOCX-only) — still produces a valid profile; emails/phones/skills are
   regex/heuristic-extracted from prose text with lower confidence than
   structured sources.

## What was deliberately descoped (time-boxed)

- **LinkedIn**: no public unauthenticated API exists, and scraping violates
  ToS, so only the profile URL is captured — no name/headline/experience
  fields are fabricated from it. This is the system being honest about a
  source it genuinely can't read, per the "wrong-but-confident is worse than
  honestly-empty" framing in the brief.
- **Resume experience/education extraction**: only `full_name`, `emails`,
  `phones`, and a `skills` section are parsed from resume prose. Reliable
  generic experience/education section parsing (varying formats, bullet
  styles, date ranges) is a much larger NLP problem than the assignment's
  time budget allows; the CSV/ATS sources already cover those fields for
  the "at least one structured + one unstructured" requirement.
- **Phone normalization** is a lightweight digit-count heuristic, not a full
  `libphonenumber`-equivalent — deliberate, to keep the project
  dependency-free for its core logic. It defaults ambiguous 10-digit numbers
  to `+91` (India) since that's the recruiting org's locale; this is called
  out explicitly rather than left as a silent assumption.
- **UI**: CLI only, per the brief's explicit lower-priority note on this.

## Files

```
core/
  models.py      canonical data model
  detect.py      source-type detection
  extract.py     per-source extractors (csv, ats_json, github, linkedin, resume, notes)
  normalize.py   phone/date/country/skill normalization
  merge.py       matching + conflict resolution + confidence
  project.py     runtime-config-driven output projection
  validate.py    output schema validation
  pipeline.py    orchestrates the full flow
cli.py           command-line entry point
sample_inputs/   CSV, ATS JSON, resume PDF + DOCX, notes, custom config, broken inputs
tests/           unittest suite (30 tests: normalize, merge, project, validate, robustness)
outputs/         sample run outputs (default schema + custom config)
```
