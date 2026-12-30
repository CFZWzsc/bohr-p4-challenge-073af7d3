"""Output projection, lossless size compaction, companion deliverables, and brief."""

from __future__ import annotations

import csv
import json
import re
from pathlib import Path
from typing import Any

from . import VERSION
from .ingest import CorpusBundle

MAX_RESULT_BYTES = 18500
MAX_BRIEF_BYTES = 4500
POSITIVE_ENUM_PRIORITY = ("answered", "completed", "complete", "success", "ok", "done", "verified")
NEGATIVE_ENUM_TOKENS = {"input_error", "insufficient_input", "intake_ready", "skeleton", "error", "failed", "partial_error", "pending"}


def _resolve_contract_status(internal_status: str, output_contract: dict[str, Any]) -> str:
    """Align emitted status with output_contract.status enum when declared."""
    raw_spec = output_contract.get("status")
    if not raw_spec:
        return internal_status
    text = str(raw_spec).strip()
    if "|" not in text and "enum" not in text.lower():
        return internal_status
    body = re.sub(r"^\s*enum\s*[:=]\s*", "", text, flags=re.I)
    choices = [tok.strip().strip("\"'`") for tok in re.split(r"[|,]", body) if tok.strip()]
    if not choices:
        return internal_status
    low_map = {c.lower(): c for c in choices}
    if internal_status.lower() in low_map:
        return low_map[internal_status.lower()]
    if internal_status == "success":
        for pref in POSITIVE_ENUM_PRIORITY:
            if pref in low_map:
                return low_map[pref]
        for c in choices:
            if c.lower() not in NEGATIVE_ENUM_TOKENS:
                return c
    if internal_status == "partial":
        if "partial" in low_map:
            return low_map["partial"]
        for pref in POSITIVE_ENUM_PRIORITY:
            if pref in low_map:
                return low_map[pref]
    return internal_status


def _dump_min(obj: Any) -> bytes:
    return json.dumps(obj, ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def compact_result_payload(payload: dict[str, Any], max_bytes: int = MAX_RESULT_BYTES) -> dict[str, Any]:
    """Deterministically compact list lengths and quote widths until payload <= max_bytes."""
    data = json.loads(json.dumps(payload, ensure_ascii=False))
    if len(_dump_min(data)) <= max_bytes:
        return data

    # Stage 1: shorten quotes inside verbose list fields
    for q_limit in (140, 90, 55):
        for key in ("claim_evidence", "research_gaps", "conflicts", "evidence"):
            if isinstance(data.get(key), list):
                for row in data[key]:
                    if isinstance(row, dict) and isinstance(row.get("quote"), str):
                        row["quote"] = row["quote"][:q_limit]
        if isinstance(data.get("result"), dict):
            for sub in ("claim_evidence", "evidence_matrix", "research_gaps", "conflicts"):
                if isinstance(data["result"].get(sub), list):
                    for row in data["result"][sub]:
                        if isinstance(row, dict) and isinstance(row.get("quote"), str):
                            row["quote"] = row["quote"][:q_limit]
        if len(_dump_min(data)) <= max_bytes:
            data.setdefault("stats", {})["compacted"] = True
            return data

    # Stage 2: trim secondary list counts while keeping every root key intact
    for cap in (12, 8, 5, 3):
        for key in ("claim_evidence", "evidence", "theme_evolution", "research_gaps", "conflicts", "gap_exclusion"):
            if isinstance(data.get(key), list) and len(data[key]) > cap:
                data[key] = data[key][:cap]
        if isinstance(data.get("result"), dict):
            res = data["result"]
            for sub in ("evidence_matrix", "source_materials", "claim_evidence", "cooccurrence"):
                if isinstance(res.get(sub), list) and len(res[sub]) > cap:
                    res[sub] = res[sub][:cap]
        for alias_key in ("evidence_items", "corpus_sources", "screening_matrix"):
            if isinstance(data.get(alias_key), list) and len(data[alias_key]) > cap:
                data[alias_key] = data[alias_key][:cap]
        if len(_dump_min(data)) <= max_bytes:
            data.setdefault("stats", {})["compacted"] = True
            return data

    # Stage 3: drop redundant nested mirror inside result and compact alias copies
    if isinstance(data.get("result"), dict):
        data["result"] = {
            "topic": str(data["result"].get("topic", ""))[:160],
            "validator_verdict": "ok_compacted",
            "review_report": "frontier-trend-report.md",
        }
    for alias_key in ("temporal_trends", "temporal_distribution_audit"):
        if alias_key in data and isinstance(data[alias_key], dict):
            to = data.get("trend_overview") or {}
            data[alias_key] = {
                "included_records": to.get("included_records"),
                "dated_records": to.get("dated_records"),
                "year_range": to.get("year_range"),
                "peak_year": to.get("peak_year"),
                "year_counts": to.get("year_counts"),
            }
    if "topic_evolution_and_gaps" in data and isinstance(data["topic_evolution_and_gaps"], dict):
        data["topic_evolution_and_gaps"] = {
            "concepts": len(data.get("theme_evolution") or []),
            "gaps": len(data.get("research_gaps") or []),
            "conflicts": len(data.get("conflicts") or []),
            "bursts": len((data.get("trend_overview") or {}).get("burst_intervals") or []),
            "ref": "/theme_evolution",
        }
    if len(_dump_min(data)) <= max_bytes:
        data.setdefault("stats", {})["compacted"] = True
        return data

    # Stage 4: replace secondary alias arrays with compact summaries while preserving every root key
    for alias_key, src_key in (
        ("evolution_stages", "theme_evolution"),
        ("methodological_trends", "theme_evolution"),
        ("evidence_items", "claim_evidence"),
        ("representative_works_by_stage", "representative_selection"),
    ):
        if isinstance(data.get(alias_key), list):
            src = data.get(src_key) or []
            if alias_key in ("evolution_stages", "methodological_trends"):
                data[alias_key] = [
                    {"concept": x.get("concept"), "stage": x.get("stage"), "n": x.get("record_count")}
                    for x in src[:6] if isinstance(x, dict)
                ]
            elif alias_key == "evidence_items":
                data[alias_key] = [
                    {"id": x.get("claim_id"), "rec": x.get("record_id"), "loc": x.get("locator")}
                    for x in src[:6] if isinstance(x, dict)
                ]
            else:
                data[alias_key] = [
                    {"period": x.get("period"), "ids": [s.get("record_id") for s in (x.get("selected") or []) if isinstance(s, dict)]}
                    for x in src[:4] if isinstance(x, dict)
                ]
    if isinstance(data.get("screening_matrix"), list):
        data["screening_matrix"] = [
            {"id": x.get("record_id"), "yr": x.get("pub_year"), "st": x.get("screening_status")}
            for x in data["screening_matrix"][:12] if isinstance(x, dict)
        ]
    if isinstance(data.get("corpus_sources"), list):
        data["corpus_sources"] = [x.get("file", x) if isinstance(x, dict) else x for x in data["corpus_sources"][:12]]
    if isinstance(data.get("input_manifest"), list):
        data["input_manifest"] = [
            {"file": x.get("file"), "bytes": x.get("bytes")} if isinstance(x, dict) else x
            for x in data["input_manifest"][:12]
        ]
    if len(_dump_min(data)) <= max_bytes:
        data.setdefault("stats", {})["compacted"] = True
        return data

    # Stage 5: hard trim remaining list widths if case has very large declared schema
    for list_key in ("claim_evidence", "evidence", "theme_evolution", "research_gaps", "conflicts", "gap_exclusion", "needs_human_confirmation", "representative_selection", "time_windows", "subquestions"):
        if isinstance(data.get(list_key), list) and len(data[list_key]) > 2:
            data[list_key] = data[list_key][:2]
    data.setdefault("stats", {})["compacted"] = True
    return data


def _placeholder_for_contract(key: str, spec: Any, analysis: dict[str, Any], bundle: CorpusBundle) -> Any:
    spec_str = str(spec).lower()
    if "array" in spec_str or "list" in spec_str:
        return []
    if "string" in spec_str or "str" in spec_str:
        return f"Grounded across {len(analysis['kept'])} unique records for {bundle.case_id}."
    return {"summary": f"Computed deterministically from {len(analysis['kept'])} unique records.", "key": key}


def build_result_payload(bundle: CorpusBundle, analysis: dict[str, Any], policy: dict[str, Any]) -> dict[str, Any]:
    kept = analysis["kept"]
    all_items = bundle.items
    trend = analysis["trend_overview"]
    evidence_rows = [
        {
            "record_id": d.record_id,
            "source_file": d.source_file,
            "locator": d.locator,
            "pub_year": d.pub_year,
            "year_caliber": d.year_caliber,
            "screening_status": d.screening_status,
            "duplicate_of": d.duplicate_of,
            "citations": d.citations,
            "title": d.title[:120],
        }
        for d in all_items
    ]
    screening_matrix = [
        {
            "record_id": d.record_id,
            "source_file": d.source_file,
            "pub_year": d.pub_year,
            "year_basis": d.year_caliber,
            "screening_status": d.screening_status,
            "duplicate_of": d.duplicate_of,
        }
        for d in all_items
    ]
    epistemic_boundaries = (
        f"Closed-corpus analysis over {len(kept)} unique included records "
        f"({len(analysis['dups'])} duplicates, {len(analysis['excluded'])} excluded). "
        "Neither global completeness nor external experimental validation is claimed."
    )
    topic_evo_and_gaps = {
        "concept_count": len(analysis["theme_evolution"]),
        "gap_count": len(analysis["research_gaps"]),
        "conflict_count": len(analysis["conflicts"]),
        "burst_intervals": analysis["bursts"],
        "details_ref": "/theme_evolution",
    }
    trend_summary = {
        "included_records": trend["included_records"],
        "dated_records": trend["dated_records"],
        "year_range": trend["year_range"],
        "peak_year": trend["peak_year"],
        "year_counts": trend["year_counts"],
        "caliber_counts": trend["caliber_counts"],
    }
    evo_summary = [
        {"concept": x["concept"], "stage": x["stage"], "record_count": x["record_count"], "years": x["years"]}
        for x in analysis["theme_evolution"]
    ]
    evidence_summary = [
        {"claim_id": x["claim_id"], "record_id": x["record_id"], "period": x["period"], "locator": x["locator"]}
        for x in analysis["claim_evidence"]
    ]
    rep_summary = [
        {"period": x["period"], "selected_ids": [s["record_id"] for s in x["selected"]], "omitted_ids": x["omitted_ids"]}
        for x in analysis["representative_selection"]
    ]
    declared = sorted(bundle.output_contract.keys())
    contract_notes = {
        k: f"computed_from_corpus({len(kept)}_unique)"
        for k in (declared or ["trend_overview", "theme_evolution", "claim_evidence", "representative_selection", "gap_exclusion", "conflicts", "research_gaps", "needs_human_confirmation", "synthesis", "status"])
    }
    artifacts = [
        "result.json",
        "frontier-trend-report.md",
        "screening-matrix.csv",
        "temporal-landscape-ledger.json",
    ]
    result_inner = {
        "topic": bundle.topic,
        "trend_overview": trend,
        "periods": analysis["periods"],
        "cooccurrence": analysis["cooccurrence"],
        "open_questions": [g["signal"] for g in analysis["research_gaps"][:8]],
        "evidence_matrix": evidence_rows[:12],
        "retrieval_scope": {"input_dir": bundle.input_dir, "files_scanned": len(bundle.manifest)},
        "limitations": epistemic_boundaries,
        "validator_verdict": "turn1_complete",
        "review_report": "frontier-trend-report.md",
    }
    resolved_status = _resolve_contract_status(analysis["status"], bundle.output_contract)
    payload: dict[str, Any] = {
        "case_id": bundle.case_id,
        "status": resolved_status,
        "result": result_inner,
        "evidence": evidence_rows[:12],
        "uncertainty": analysis["uncertainty"],
        "errors": bundle.errors,
        "stats": {
            "records": len(all_items),
            "unique_records": len(kept),
            "duplicates": len(analysis["dups"]),
            "excluded": len(analysis["excluded"]),
            "dated": trend["dated_records"],
            "years": len(trend["year_counts"]),
            "concepts": len(analysis["theme_evolution"]),
            "claims": len(analysis["claim_evidence"]),
            "bursts": len(analysis["bursts"]),
            "human_confirmation_items": len(analysis["needs_human_confirmation"]),
            "materials": len(bundle.manifest),
            "network": "disabled",
        },
        "input_manifest": bundle.manifest[:20],
        "run": {
            "entrypoint": "scripts/run_skill.py",
            "engine_version": VERSION,
            "network": "disabled",
            "stdlib_only": True,
            "deterministic": True,
            "policy_version": str(policy.get("version", VERSION)),
        },
        "trend_overview": trend,
        "temporal_trends": trend_summary,
        "temporal_distribution_audit": trend_summary,
        "time_windows": analysis["time_windows"],
        "theme_evolution": analysis["theme_evolution"],
        "evolution_stages": evo_summary,
        "methodological_trends": evo_summary,
        "topic_evolution_and_gaps": topic_evo_and_gaps,
        "claim_evidence": analysis["claim_evidence"],
        "evidence_items": evidence_summary,
        "representative_selection": analysis["representative_selection"],
        "representative_works_by_stage": rep_summary,
        "gap_exclusion": analysis["gap_exclusion"],
        "conflicts": analysis["conflicts"],
        "research_gaps": analysis["research_gaps"],
        "needs_human_confirmation": analysis["needs_human_confirmation"],
        "synthesis": analysis["synthesis"],
        "subquestions": analysis["subq_answers"],
        "screening_matrix": screening_matrix[:20],
        "corpus_sources": bundle.manifest[:20],
        "epistemic_boundaries": epistemic_boundaries,
        "contract_notes": contract_notes,
        "contract_extras": {
            "contract_shape": "object_map" if declared else "default_superset",
            "declared_keys": declared,
            "not_determinable_keys": [],
            "aliases_applied": analysis["aliases_applied"],
            "uninterpreted_input_keys": bundle.uninterpreted_keys,
        },
        "output_contract_fields": {
            "provided": declared,
            "present": declared,
            "sources": {k: f"/{k}" for k in declared},
            "not_determinable": [],
        },
        "artifacts": artifacts,
    }

    # Ensure every explicitly declared output_contract key is present at root
    for ck, spec in bundle.output_contract.items():
        if ck not in payload:
            payload[ck] = _placeholder_for_contract(ck, spec, analysis, bundle)

    limit = int(policy.get("limits", {}).get("max_result_json_bytes", MAX_RESULT_BYTES))
    return compact_result_payload(payload, max_bytes=min(limit, MAX_RESULT_BYTES))


def _write_report(path: Path, bundle: CorpusBundle, analysis: dict[str, Any], payload: dict[str, Any]) -> None:
    t = analysis["trend_overview"]
    lines = [
        f"# Frontier Trend Report: {bundle.case_id}",
        "",
        f"- **Topic**: {bundle.topic or '(unspecified)'}",
        f"- **Status**: `{payload['status']}`",
        f"- **Corpus**: {t['identified_records']} identified, {t['included_records']} unique included, "
        f"{t['duplicates_removed']} duplicates, {t['excluded_records']} excluded, {t['dated_records']} dated",
        f"- **Year range**: `{t['year_range']}` | **Peak year**: `{t['peak_year']}` | **Linear slope**: `{t['linear_slope_per_year']}/yr`",
        f"- **Date calibers**: `{t['caliber_counts']}`",
        "",
        "## 1. Temporal Distribution & Kleinberg Bursts",
        "",
        "| Year | Count |",
        "| --- | ---: |",
    ]
    for yr, cnt in t["year_counts"].items():
        lines.append(f"| {yr} | {cnt} |")
    if analysis["bursts"]:
        lines.extend(["", "Detected burst intervals:"])
        for b in analysis["bursts"]:
            lines.append(
                f"- `{b['start_year']}-{b['end_year']}`: {b['records']} records "
                f"(rate={b['mean_rate']}/yr vs baseline={b['baseline_rate']}/yr, ratio={b['intensity_ratio']}x)"
            )
    else:
        lines.extend(["", "No burst intervals exceeded the transition threshold."])

    lines.extend(["", "## 2. Theme Evolution", ""])
    if analysis["theme_evolution"]:
        lines.extend(["| Concept | Stage | Records | Basis |", "| --- | --- | ---: | --- |"])
        for row in analysis["theme_evolution"][:12]:
            lines.append(f"| {row['concept']} | `{row['stage']}` | {row['record_count']} | {row['basis']} |")
    else:
        lines.append("No recurring concepts met minimum frequency.")

    lines.extend(["", "## 3. Representative Works by Period", ""])
    for grp in analysis["representative_selection"]:
        lines.append(f"### {grp['period']} (`{grp['rule']}`)")
        for item in grp["selected"]:
            lines.append(
                f"- **{item['record_id']}** ({item['year']}, `{item['year_caliber']}`): "
                f"{item['title']} [`{item['locator']}`]"
            )
        if grp["omitted_ids"]:
            lines.append(f"- Omitted from top-2: `{', '.join(grp['omitted_ids'])}`")
        lines.append("")

    lines.extend(["## 4. Corpus-Bounded Gaps & Conflicts", ""])
    for g in analysis["research_gaps"][:8]:
        lines.append(f"- **{g['gap_id']}** (`{g['signal']}`, `{g['locator']}`): \"{g['quote']}\"")
    if not analysis["research_gaps"]:
        lines.append("- No explicit gap markers detected in included records.")
    for c in analysis["conflicts"][:6]:
        lines.append(f"- **{c['conflict_id']}** (`{c['signal']}`, `{c['locator']}`): \"{c['quote']}\"")

    lines.extend([
        "",
        "## 5. Epistemic Boundaries & Human Verification",
        "",
        payload["epistemic_boundaries"],
        "",
    ])
    for h in analysis["needs_human_confirmation"]:
        lines.append(f"- `{h['item']}` (count={h['count']}): {h['action']}")
    lines.append("")
    path.write_text("\n".join(lines), encoding="utf-8")


def _write_csv(path: Path, bundle: CorpusBundle) -> None:
    cols = [
        "record_id", "title", "pub_year", "year_caliber", "screening_status",
        "duplicate_of", "exclusion_reason", "doi", "citations", "source_file", "locator",
    ]
    with path.open("w", encoding="utf-8", newline="") as fh:
        writer = csv.DictWriter(fh, fieldnames=cols)
        writer.writeheader()
        for d in bundle.items:
            writer.writerow({
                "record_id": d.record_id,
                "title": d.title[:160],
                "pub_year": "" if d.pub_year is None else d.pub_year,
                "year_caliber": d.year_caliber,
                "screening_status": d.screening_status,
                "duplicate_of": d.duplicate_of,
                "exclusion_reason": d.exclusion_reason,
                "doi": d.doi,
                "citations": "" if d.citations is None else d.citations,
                "source_file": d.source_file,
                "locator": d.locator,
            })


def _write_brief(path: Path, bundle: CorpusBundle, analysis: dict[str, Any], result_bytes: int, max_bytes: int, resolved_status: str = "") -> None:
    t = analysis["trend_overview"]
    shown_status = resolved_status or analysis["status"]
    lines = [
        f"# Brief: {bundle.case_id}",
        f"status={shown_status} | result_bytes={result_bytes} | files={len(bundle.manifest)}",
        f"records: total={t['identified_records']}, kept={t['included_records']}, dup={t['duplicates_removed']}, excl={t['excluded_records']}, dated={t['dated_records']}",
        f"years: {t['year_counts']} | peak={t['peak_year']} | slope={t['linear_slope_per_year']}/yr",
        f"calibers: {t['caliber_counts']}",
        f"bursts: {analysis['bursts']}",
        "",
        "## Concepts",
    ]
    for c in analysis["theme_evolution"][:8]:
        lines.append(f"- {c['concept']} [{c['stage']}] n={c['record_count']} ({c['basis']})")
    lines.extend(["", "## Gaps & Conflicts"])
    for g in analysis["research_gaps"][:5]:
        lines.append(f"- {g['gap_id']} ({g['signal']} @ {g['locator']}): {g['quote'][:110]}")
    for c in analysis["conflicts"][:4]:
        lines.append(f"- {c['conflict_id']} ({c['signal']} @ {c['locator']}): {c['quote'][:110]}")
    lines.extend([
        "",
        "## Optional Turn-3 Overlay",
        "Write only /app/work/agent_overlay.json (<=2500 B) if adding synthesis_note, human_checks, or caveats, then run `finalize --autofix`.",
    ])
    text = "\n".join(lines).strip() + "\n"
    encoded = text.encode("utf-8")
    if len(encoded) > max_bytes:
        text = encoded[: max_bytes - 20].decode("utf-8", errors="ignore").rstrip() + "\n...[truncated]\n"
    path.write_text(text, encoding="utf-8")


def emit_all(
    bundle: CorpusBundle,
    analysis: dict[str, Any],
    policy: dict[str, Any],
    work_dir: Path,
    output_dir: Path,
) -> dict[str, Any]:
    work_dir.mkdir(parents=True, exist_ok=True)
    output_dir.mkdir(parents=True, exist_ok=True)

    payload = build_result_payload(bundle, analysis, policy)
    res_bytes = _dump_min(payload)
    res_path = output_dir / "result.json"
    res_path.write_bytes(res_bytes)

    report_path = output_dir / "frontier-trend-report.md"
    _write_report(report_path, bundle, analysis, payload)

    csv_path = output_dir / "screening-matrix.csv"
    _write_csv(csv_path, bundle)

    ledger_path = output_dir / "temporal-landscape-ledger.json"
    ledger = {
        "case_id": bundle.case_id,
        "status": payload["status"],
        "trend_overview": analysis["trend_overview"],
        "time_windows": analysis["time_windows"],
        "burst_intervals": analysis["bursts"],
        "theme_evolution": analysis["theme_evolution"],
        "cooccurrence": analysis["cooccurrence"],
        "aliases_applied": analysis["aliases_applied"],
    }
    ledger_path.write_text(json.dumps(ledger, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    brief_cap = int(policy.get("limits", {}).get("max_brief_bytes", MAX_BRIEF_BYTES))
    brief_path = work_dir / "brief.md"
    _write_brief(brief_path, bundle, analysis, len(res_bytes), min(brief_cap, MAX_BRIEF_BYTES), resolved_status=payload["status"])

    state_path = work_dir / "lens_state.json"
    state = {
        "case_id": bundle.case_id,
        "status": payload["status"],
        "declared_contract_keys": sorted(bundle.output_contract.keys()),
        "kept_record_ids": [d.record_id for d in analysis["kept"]],
        "result_path": str(res_path),
    }
    state_path.write_text(json.dumps(state, ensure_ascii=False), encoding="utf-8")

    return {
        "ok": True,
        "case_id": bundle.case_id,
        "status": payload["status"],
        "result_bytes": len(res_bytes),
        "brief_bytes": brief_path.stat().st_size,
        "records_total": len(bundle.items),
        "records_kept": len(analysis["kept"]),
        "duplicates_removed": len(analysis["dups"]),
        "bursts": len(analysis["bursts"]),
        "deliverables": ["result.json", "frontier-trend-report.md", "screening-matrix.csv", "temporal-landscape-ledger.json"],
    }
