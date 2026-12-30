#!/usr/bin/env python3
"""CLI entrypoint for chrono-frontier-lens (Turn-1 run, Turn-4 finalize, --selftest)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any

sys.dont_write_bytecode = True

SCRIPT_DIR = Path(__file__).resolve().parent
SKILL_ROOT = SCRIPT_DIR.parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from lens_engine.burst_math import analyze_corpus  # noqa: E402
from lens_engine.emit import emit_all  # noqa: E402
from lens_engine.finalize import finalize_outputs, run_selftest  # noqa: E402
from lens_engine.ingest import load_corpus  # noqa: E402


def _load_json_asset(name: str) -> dict[str, Any]:
    path = SKILL_ROOT / "assets" / name
    if not path.is_file():
        return {}
    return json.loads(path.read_text(encoding="utf-8"))


def _add_io_args(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--input", "--input-dir", dest="input_dir", default="/input")
    parser.add_argument("--work", "--work-dir", dest="work_dir", default="/app/work")
    parser.add_argument("--out", "--output", "--output-dir", dest="output_dir", default="/app/output")
    parser.add_argument("--case", dest="case_path", default="")


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="run_skill.py",
        description="chrono-frontier-lens v3.0.0: deterministic temporal research-frontier engine.",
    )
    _add_io_args(parser)
    parser.add_argument("--selftest", action="store_true", help="Run built-in verification checks.")
    parser.add_argument("--finalize", action="store_true", help="Run Turn-4 overlay merge & validation.")
    parser.add_argument("--autofix", action="store_true", help="Compact oversized result.json losslessly.")
    subs = parser.add_subparsers(dest="command")
    sp_run = subs.add_parser("run", help="Execute Turn-1 deterministic analysis and emit all deliverables.")
    _add_io_args(sp_run)
    sp_fin = subs.add_parser("finalize", help="Merge optional agent_overlay.json and validate outputs.")
    _add_io_args(sp_fin)
    sp_fin.add_argument("--autofix", action="store_true", help="Compact oversized result.json losslessly.")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _build_parser().parse_args(argv)
    policy = _load_json_asset("lens_policy.json")
    lexicon = _load_json_asset("alias_lexicon.json")

    if args.selftest:
        report = run_selftest(policy, lexicon)
        print(json.dumps(report, ensure_ascii=False))
        return 0 if report.get("ok") else 1

    in_dir = Path(args.input_dir)
    wk_dir = Path(args.work_dir)
    out_dir = Path(args.output_dir)
    if out_dir.suffix.lower() == ".json":
        out_dir = out_dir.parent

    if args.command == "finalize" or args.finalize:
        res = finalize_outputs(
            work_dir=wk_dir,
            output_dir=out_dir,
            autofix=bool(args.autofix),
            max_result_bytes=int(policy.get("limits", {}).get("max_result_json_bytes", 18500)),
            max_overlay_bytes=int(policy.get("limits", {}).get("max_overlay_bytes", 2500)),
        )
        print(json.dumps(res, ensure_ascii=False))
        return 0 if res.get("ok") else 1

    explicit_case = Path(args.case_path) if args.case_path else None
    bundle = load_corpus(in_dir, policy, explicit_case=explicit_case)
    analysis = analyze_corpus(bundle, policy, lexicon)
    summary = emit_all(bundle, analysis, policy, wk_dir, out_dir)
    print(json.dumps(summary, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
