#!/usr/bin/env python3
"""CLI for the Multi-Source Candidate Data Transformer.

Usage:
    python cli.py --sources sample_inputs/recruiter.csv sample_inputs/ats.json https://github.com/octocat sample_inputs/resume.pdf
    python cli.py --sources ... --config sample_inputs/custom_config.json
    python cli.py --sources ... --out outputs/profiles.json
"""
from __future__ import annotations

import argparse
import json
import sys

from core.pipeline import load_config, run_pipeline


def main() -> int:
    parser = argparse.ArgumentParser(description="Multi-source candidate data transformer")
    parser.add_argument("--sources", nargs="+", required=True, help="File paths and/or URLs (CSV, ATS JSON, GitHub/LinkedIn URL, resume PDF/DOCX, notes .txt)")
    parser.add_argument("--config", default=None, help="Path to a runtime projection config JSON. Omit for the default schema.")
    parser.add_argument("--out", default=None, help="Write JSON output to this path instead of stdout")
    parser.add_argument("--quiet", action="store_true", help="Suppress warnings/summary on stderr")
    args = parser.parse_args()

    config = load_config(args.config)
    result = run_pipeline(args.sources, config)

    if not args.quiet:
        print(f"[info] sources processed: {len(args.sources)}", file=sys.stderr)
        print(f"[info] candidates merged: {result.profiles_count}", file=sys.stderr)
        for w in result.source_warnings:
            print(f"[warn] {w}", file=sys.stderr)
        for cid, errs in result.validation_errors.items():
            for e in errs:
                print(f"[validation:{cid}] {e}", file=sys.stderr)

    payload = json.dumps(result.output, indent=2, ensure_ascii=False)
    if args.out:
        with open(args.out, "w", encoding="utf-8") as f:
            f.write(payload + "\n")
        if not args.quiet:
            print(f"[info] wrote output to {args.out}", file=sys.stderr)
    else:
        print(payload)

    return 0 if not result.validation_errors else 1


if __name__ == "__main__":
    raise SystemExit(main())
