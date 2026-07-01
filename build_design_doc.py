from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
from reportlab.lib.units import inch
from reportlab.lib import colors
from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, ListFlowable, ListItem, Table, TableStyle

styles = getSampleStyleSheet()
title_style = ParagraphStyle("TitleX", parent=styles["Title"], fontSize=15, spaceAfter=4)
h2 = ParagraphStyle("H2", parent=styles["Heading2"], fontSize=10.5, spaceBefore=6, spaceAfter=2, textColor=colors.HexColor("#1a3c6e"))
body = ParagraphStyle("BodyX", parent=styles["Normal"], fontSize=8.3, leading=10.6, spaceAfter=2)
small = ParagraphStyle("SmallX", parent=styles["Normal"], fontSize=8.3, leading=10.6)

doc = SimpleDocTemplate(
    "design_doc/Moinak_Dey_Eightfold.pdf",
    pagesize=letter,
    topMargin=0.45 * inch, bottomMargin=0.45 * inch,
    leftMargin=0.55 * inch, rightMargin=0.55 * inch,
)

story = []
story.append(Paragraph("Multi-Source Candidate Data Transformer — Technical Design", title_style))
story.append(Paragraph("Moinak Dey", small))
story.append(Spacer(1, 6))

story.append(Paragraph("Pipeline", h2))
story.append(Paragraph(
    "<b>detect &rarr; extract &rarr; normalize &rarr; merge &rarr; confidence &rarr; project-to-output &rarr; validate.</b> "
    "<b>detect</b> classifies each input (file path / URL) by extension or URL host into a source kind; unrecognized "
    "sources are flagged and skipped rather than guessed at. <b>extract</b> is one function per source kind (CSV, ATS "
    "JSON, GitHub REST API, LinkedIn URL-only, resume PDF/DOCX, recruiter notes), each producing zero or more raw "
    "records with canonical field names but unnormalized values; every extractor is wrapped so a bad source degrades "
    "to zero records instead of crashing the run. <b>normalize</b> applies per-field rules (below) uniformly. "
    "<b>merge</b> groups records into one candidate per shared match key and resolves conflicts. <b>confidence</b> is "
    "computed per field during merge and averaged into an overall score. <b>project-to-output</b> reshapes the fixed "
    "internal record per a runtime config (no code changes). <b>validate</b> checks the projected output against that "
    "same config.", body))

story.append(Paragraph("Canonical Schema &amp; Normalized Formats", h2))
story.append(Paragraph(
    "candidate_id, full_name, emails[], phones[], location{city,region,country}, links{linkedin,github,portfolio,"
    "other[]}, headline, years_experience, skills[{name,confidence,sources}], experience[{company,title,start,end,"
    "summary}], education[{institution,degree,field,end_year}], provenance[], overall_confidence. "
    "<b>Dates</b> &rarr; YYYY-MM (or \"present\"); unparseable values stay null rather than guessed. <b>Phones</b> &rarr; "
    "E.164, with a documented default of +91 for ambiguous bare 10-digit numbers (the recruiting org's locale) and no "
    "digit-inventing for anything shorter/garbled. <b>Country</b> &rarr; ISO-3166 alpha-2 via an alias table (\"India\"/"
    "\"USA\"/2-letter codes); unknown names stay null. <b>Skills</b> &rarr; canonicalized via an alias table (\"js\" &rarr; "
    "\"JavaScript\", \"k8s\" &rarr; \"Kubernetes\"); unrecognized skills pass through unchanged rather than being dropped.",
    body))

story.append(Paragraph("Merge / Conflict-Resolution Policy &amp; Confidence", h2))
story.append(Paragraph(
    "<b>Matching:</b> email (case-insensitive) is the primary key — least ambiguous across sources. GitHub username / "
    "LinkedIn handle are secondary keys. Normalized full name is a last-resort fallback, used only when nothing "
    "stronger is available, since names collide. <b>Scalars</b> (full_name, headline, location) resolve via a fixed "
    "per-field source-priority order — structured recruiter-entered data (CSV, ATS JSON) outranks resume prose, which "
    "outranks informal profile fields (GitHub bio/location). Agreement across multiple sources nudges confidence up. "
    "<b>Lists</b> (emails, phones, skills, experience, education) are unioned and deduplicated rather than \"won\" by "
    "one source — losing a second email because only one source mentioned it is worse than a slightly noisy union. "
    "Skills dedupe by canonical name post-normalization, merging their source lists. <b>Confidence</b> starts from how "
    "directly each extractor trusts a value for that field (e.g. a CSV email column ~0.95 vs. a GitHub bio-derived "
    "headline ~0.5), and overall_confidence is the mean across a candidate's populated fields — so a candidate built "
    "from three agreeing sources scores higher than one from a single thin resume. Every field carries a provenance "
    "entry recording its winning source(s) and method.", body))

story.append(Paragraph("Runtime Custom-Output Config", h2))
story.append(Paragraph(
    "The canonical record never changes shape; a separate projection layer reads a JSON config and reshapes it: "
    "subset/rename fields via a <i>from</i> path (supports <i>field[0]</i> indexing and <i>field[].subfield</i> "
    "list-projection, e.g. \"skills[].name\"), per-field normalization override (E164 / canonical), toggle "
    "confidence/provenance, and an on_missing policy (null / omit / error). Validation re-checks the projected output "
    "against the same config's required fields and coarse types — so a bad config produces a clear error, not silent "
    "data loss.", body))

story.append(Paragraph("Edge Cases Handled (and one deliberate trade-off)", h2))
items = [
    "Missing/empty source file &rarr; extractor returns [], pipeline logs a warning, run continues.",
    "Malformed source (corrupt JSON) &rarr; JSONDecodeError caught, treated as zero records, not a crash.",
    "GitHub API unreachable / rate-limited / user not found &rarr; falls back to keeping just the profile URL with a warning, instead of failing the run (verified live against a real rate limit, not simulated).",
    "Same candidate, conflicting values across sources &rarr; scalars resolve via priority order; differing experience-title rows are kept as separate deduplicated entries rather than silently dropped.",
    "Resume-only candidate with no structured-source match &rarr; still produces a valid profile, with lower-confidence regex/heuristic-extracted fields.",
    "<b>Descoped under time pressure:</b> LinkedIn fields beyond the profile URL (no public API, scraping violates ToS &mdash; honestly-empty over wrong-but-confident); full resume experience/education section parsing (format variance is a much larger NLP problem than this budget allows; CSV/ATS already covers the \"one structured + one unstructured\" requirement); a UI beyond the CLI (explicitly lower priority per the brief).",
]
story.append(ListFlowable([ListItem(Paragraph(t, body), leftIndent=4) for t in items], bulletType="bullet", start="circle", leftIndent=10, spaceBefore=1, bulletFontSize=6))

doc.build(story)
print("built")
