"""Turn-4 non-destructive overlay merge, verification, and built-in selftest."""

from __future__ import annotations

import json
import tempfile
from pathlib import Path
from typing import Any

from .burst_math import analyze_corpus
from .emit import MAX_RESULT_BYTES, _dump_min, compact_result_payload, emit_all
from .ingest import load_corpus

MAX_OVERLAY_BYTES = 2500
NEGATIVE_STATUSES = {
    "", "input_error", "intake_ready", "skeleton", "error", "failed", "partial_error", "pending",
}
ALLOWED_OVERLAY_KEYS = {
    "synthesis_note", "caveats", "human_checks", "research_gap_notes", "conflict_notes", "summary_addendum",
}


def finalize_outputs(
    work_dir: Path,
    output_dir: Path,
    autofix: bool = True,
    max_result_bytes: int = MAX_RESULT_BYTES,
    max_overlay_bytes: int = MAX_OVERLAY_BYTES,
) -> dict[str, Any]:
    res_path = output_dir / "result.json"
    if not res_path.is_file():
        return {"ok": False, "error": "missing_result_json", "path": str(res_path)}

    try:
        payload = json.loads(res_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        return {"ok": False, "error": f"invalid_result_json:{exc}"}

    overlay_path = work_dir / "agent_overlay.json"
    overlay_applied = False
    overlay_bytes = 0
    warnings: list[str] = []

    if overlay_path.is_file():
        raw = overlay_path.read_bytes()
        overlay_bytes = len(raw)
        if overlay_bytes > max_overlay_bytes:
            warnings.append(f"overlay_exceeds_cap:{overlay_bytes}>{max_overlay_bytes}")
        try:
            overlay = json.loads(raw.decode("utf-8"))
            if isinstance(overlay, dict):
                merged = _merge_overlay(payload, overlay)
                overlay_applied = merged > 0
                if overlay_applied:
                    _append_overlay_note(output_dir / "frontier-trend-report.md", overlay)
            else:
                warnings.append("overlay_not_object")
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            warnings.append(f"overlay_parse_error:{exc}")

    size_before = len(_dump_min(payload))
    if autofix and size_before > max_result_bytes:
        payload = compact_result_payload(payload, max_bytes=max_result_bytes)
    final_bytes = _dump_min(payload)
    res_path.write_bytes(final_bytes)

    state_path = work_dir / "lens_state.json"
    missing_contract: list[str] = []
    if state_path.is_file():
        try:
            state = json.loads(state_path.read_text(encoding="utf-8"))
            for ck in state.get("declared_contract_keys", []):
                if ck not in payload:
                    missing_contract.append(ck)
        except (OSError, json.JSONDecodeError):
            warnings.append("state_read_error")

    status = str(payload.get("status", ""))
    companions = [
        name for name in ("frontier-trend-report.md", "screening-matrix.csv", "temporal-landscape-ledger.json")
        if not (output_dir / name).is_file()
    ]
    ok = (
        0 < len(final_bytes) <= max_result_bytes
        and status not in NEGATIVE_STATUSES
        and not missing_contract
        and not companions
    )
    return {
        "ok": ok,
        "status": status,
        "result_bytes": len(final_bytes),
        "size_before": size_before,
        "overlay_applied": overlay_applied,
        "overlay_bytes": overlay_bytes,
        "missing_contract_keys": missing_contract,
        "missing_companions": companions,
        "warnings": warnings,
    }


def _merge_overlay(payload: dict[str, Any], overlay: dict[str, Any]) -> int:
    applied = 0
    syn = payload.setdefault("synthesis", {})
    if isinstance(syn, dict):
        if isinstance(overlay.get("synthesis_note"), str) and overlay["synthesis_note"].strip():
            syn["agent_note"] = overlay["synthesis_note"].strip()[:400]
            applied += 1
        if isinstance(overlay.get("caveats"), list):
            base = list(syn.get("caveats") or [])
            for item in overlay["caveats"][:5]:
                txt = str(item).strip()[:180]
                if txt and txt not in base:
                    base.append(txt)
                    applied += 1
            syn["caveats"] = base[:8]
    if isinstance(overlay.get("human_checks"), list):
        hc = payload.setdefault("needs_human_confirmation", [])
        if isinstance(hc, list):
            for item in overlay["human_checks"][:5]:
                if isinstance(item, dict):
                    hc.append(item)
                    applied += 1
                elif isinstance(item, str) and item.strip():
                    hc.append({"item": "agent_review_note", "count": 1, "action": item.strip()[:180]})
                    applied += 1
    filtered = {k: overlay[k] for k in sorted(overlay.keys()) if k in ALLOWED_OVERLAY_KEYS}
    if filtered:
        payload["agent_overlay_meta"] = {"keys_merged": sorted(filtered.keys())}
    return applied


def _append_overlay_note(report_path: Path, overlay: dict[str, Any]) -> None:
    if not report_path.is_file():
        return
    note = overlay.get("synthesis_note") or overlay.get("summary_addendum")
    if not isinstance(note, str) or not note.strip():
        return
    block = f"\n## Agent Review Addendum\n\n{note.strip()[:500]}\n"
    existing = report_path.read_text(encoding="utf-8", errors="replace")
    if "## Agent Review Addendum" not in existing:
        report_path.write_text(existing.rstrip() + "\n" + block, encoding="utf-8")


def run_selftest(policy: dict[str, Any], lexicon: dict[str, Any]) -> dict[str, Any]:
    checks: dict[str, bool] = {}
    with tempfile.TemporaryDirectory(prefix="lens_selftest_") as td:
        root = Path(td)
        in_dir = root / "in"
        wk_dir = root / "work"
        out_dir = root / "out"
        in_dir.mkdir()
        (in_dir / "sources").mkdir()
        case = {
            "case_id": "selftest-01",
            "topic": "Membrane electrodialysis fouling and scalability",
            "screening_protocol": {"min_year": 2019, "max_year": 2025, "exclude_keywords": ["unrelated kiln"]},
            "concept_rules": {"membrane": ["membrane", "electrodialysis"], "fouling": ["fouling", "scaling"]},
            "records": [
                {"source_id": "S1", "title": "Membrane electrodialysis baseline study", "abstract": "Membrane flux was measured in 2019.", "year": 2019, "citations": 20},
                {"source_id": "S2", "title": "Membrane electrodialysis baseline study", "abstract": "Preprint version of baseline study.", "year": 2019, "status": "preprint"},
                {"source_id": "S3", "title": "Electrodialysis membrane fouling review", "abstract": "However, silica fouling remains unclear at pilot scale.", "year": 2023, "citations": 35},
                {"source_id": "S4", "title": "Rapid membrane scaling benchmark", "abstract": "Scaling bottleneck unresolved in field brine.", "year": 2024, "citations": 15},
                {"source_id": "S5", "title": "High-flux membrane trial", "abstract": "Pilot membrane durability test in 2024.", "year": 2024, "citations": 8},
                {"source_id": "S6", "title": "Undated field memo", "abstract": "Membrane fouling observation without year."},
                {"source_id": "S7", "title": "Unrelated kiln process", "abstract": "Unrelated kiln roasting paper.", "year": 2022},
            ],
            "output_contract": {"trend_overview": "object", "theme_evolution": "array", "status": "string"},
        }
        (in_dir / "case.json").write_text(json.dumps(case), encoding="utf-8")
        bundle = load_corpus(in_dir, policy)
        analysis = analyze_corpus(bundle, policy, lexicon)
        summary = emit_all(bundle, analysis, policy, wk_dir, out_dir)

        checks["ingest_counts"] = summary["records_total"] == 7 and summary["records_kept"] == 5
        checks["dedup_worked"] = summary["duplicates_removed"] == 1
        checks["positive_status"] = summary["status"] == "success"
        checks["result_under_cap"] = 0 < summary["result_bytes"] <= MAX_RESULT_BYTES
        checks["brief_under_cap"] = 0 < summary["brief_bytes"] <= 4500

        # Test overlay merge & finalize
        overlay = {"synthesis_note": "Verify pilot silica scaling conditions directly.", "caveats": ["Single-corpus check."]}
        (wk_dir / "agent_overlay.json").write_text(json.dumps(overlay), encoding="utf-8")
        fin = finalize_outputs(wk_dir, out_dir, autofix=True)
        checks["finalize_ok"] = bool(fin.get("ok"))
        checks["overlay_merged"] = bool(fin.get("overlay_applied"))
        checks["final_under_cap"] = 0 < int(fin.get("result_bytes", 0)) <= MAX_RESULT_BYTES

    return {"ok": all(checks.values()), "checks": checks}
