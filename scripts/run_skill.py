#!/usr/bin/env python3
"""Thin CLI router for Frontier Evidence Compass (oneshot, prepare/ingest, verify/audit, --selftest)."""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

sys.dont_write_bytecode = True

SCRIPT_ROOT = Path(__file__).resolve().parent
if str(SCRIPT_ROOT) not in sys.path:
    sys.path.insert(0, str(SCRIPT_ROOT))

from compass_core.archive_reader import harvest_corpus, load_compass_policy  # noqa: E402
from compass_core.chronicle_metrics import analyze_corpus  # noqa: E402
from compass_core.contract_projector import (  # noqa: E402
    build_contract_payload,
    emit_degraded_bundle,
    extract_contract_spec,
    write_companion_deliverables,
)
from compass_core.diagnostics_suite import run_diagnostics_suite  # noqa: E402
from compass_core.grounding_verifier import (  # noqa: E402
    RESULT_UTF8_LIMIT,
    GroundingAuditEngine,
    compact_payload_utf8,
)

STDOUT_UTF8_CAP = 2048


def _resolve_out_target(raw_out: str) -> Tuple[Path, Path]:
    p = Path(raw_out)
    if p.suffix.lower() == ".json":
        return p.parent, p
    return p, p / "result.json"


def _has_readable_input(target: Path) -> bool:
    if target.is_file():
        return True
    if target.is_dir():
        return any(p.is_file() for p in target.rglob("*"))
    return False


def _emit_compact_stdout(obj: Dict[str, Any]) -> None:
    text = json.dumps(obj, ensure_ascii=False, separators=(",", ":"))
    if len(text.encode("utf-8")) > STDOUT_UTF8_CAP:
        slim = {
            "ok": obj.get("ok"),
            "case_id": obj.get("case_id"),
            "status": obj.get("status"),
            "stop_now": obj.get("stop_now"),
            "result_utf8_bytes": obj.get("result_utf8_bytes"),
            "passed": obj.get("passed"),
            "total": obj.get("total"),
        }
        text = json.dumps({k: v for k, v in slim.items() if v is not None}, ensure_ascii=False, separators=(",", ":"))
    sys.stdout.write(text + "\n")


def _run_prepare_or_oneshot(input_target: Path, work_dir: Path, raw_out: str, mode: str) -> Dict[str, Any]:
    pol = load_compass_policy()
    out_dir, res_path = _resolve_out_target(raw_out)
    if not _has_readable_input(input_target):
        reason = "missing_input" if not input_target.exists() else "empty_input"
        return emit_degraded_bundle(input_target, work_dir, out_dir, reason, pol)

    bundle = harvest_corpus(input_target, pol)
    if bundle.case_error and not bundle.records and not bundle.materials:
        return emit_degraded_bundle(input_target, work_dir, out_dir, "corrupt_case_json", pol)
    if not bundle.records and not bundle.materials:
        return emit_degraded_bundle(input_target, work_dir, out_dir, "empty_input", pol)

    snap = analyze_corpus(bundle, pol)
    comp = write_companion_deliverables(bundle, snap, work_dir, out_dir, pol)
    payload = build_contract_payload(bundle, snap, out_dir, pol)
    c_keys, _, _ = extract_contract_spec(bundle.output_contract)
    limit = int((pol.get("payload_budgets") or {}).get("result_json_utf8_cap", RESULT_UTF8_LIMIT))
    txt, sz, _ = compact_payload_utf8(payload, set(c_keys) | {"case_id", "status"}, limit)
    res_path.parent.mkdir(parents=True, exist_ok=True)
    res_path.write_text(txt, encoding="utf-8")
    if res_path.name != "result.json":
        (out_dir / "result.json").write_text(txt, encoding="utf-8")

    return {
        "ok": True,
        "mode": mode,
        "case_id": payload.get("case_id"),
        "status": payload.get("status"),
        "sources": len(bundle.materials),
        "records": snap.flow["identified"],
        "unique": snap.flow["unique"],
        "duplicates": snap.flow["duplicates"],
        "year_range": snap.temporal["year_range_label"],
        "grade": snap.grade_assessment["certainty"],
        "result_utf8_bytes": sz,
        "brief_utf8_bytes": comp["brief_utf8_bytes"],
        "work_brief": comp["work_brief"],
        "result_path": str(res_path),
    }


def _add_io_flags(parser: argparse.ArgumentParser) -> None:
    parser.add_argument("--input", "--input-dir", "--case", dest="input_target", default="/input")
    parser.add_argument("--work", "--work-dir", dest="work_dir", default="/app/work")
    parser.add_argument("--output", "--output-dir", "--out", dest="output_target", default="/app/output")


def build_parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="run_skill.py",
        description="Frontier Evidence Compass CLI (oneshot, prepare/ingest, verify/audit, --selftest).",
    )
    ap.add_argument("--selftest", action="store_true", help="Run 9 clean-room offline adversarial self-tests.")
    _add_io_flags(ap)

    sub = ap.add_subparsers(dest="cmd")
    for name in ("oneshot", "prepare", "ingest"):
        sp = sub.add_parser(name)
        _add_io_flags(sp)
    for name in ("verify", "audit"):
        sp = sub.add_parser(name)
        _add_io_flags(sp)
        sp.add_argument("--autofix", action="store_true", help="Snap >=0.90 quotes, lift nested keys, and compact <=21.5 KB.")
    return ap


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    if args.selftest:
        rep = run_diagnostics_suite()
        _emit_compact_stdout(rep)
        return 0 if rep.get("ok") else 1

    in_target = Path(args.input_target)
    wk_dir = Path(args.work_dir)
    raw_out = str(args.output_target)
    out_dir, _ = _resolve_out_target(raw_out)

    try:
        if args.cmd in ("verify", "audit"):
            pol = load_compass_policy()
            res = GroundingAuditEngine(in_target, wk_dir, out_dir, pol).verify(autofix=bool(getattr(args, "autofix", False)))
            _emit_compact_stdout(res)
            return 0
        mode = args.cmd or "oneshot"
        res = _run_prepare_or_oneshot(in_target, wk_dir, raw_out, mode)
        _emit_compact_stdout(res)
        return 0
    except BaseException as exc:
        fallback = emit_degraded_bundle(in_target, wk_dir, out_dir, "unhandled_error")
        fallback["error_type"] = type(exc).__name__
        _emit_compact_stdout(fallback)
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
