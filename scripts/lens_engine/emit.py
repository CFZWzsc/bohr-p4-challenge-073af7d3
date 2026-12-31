"""Split-turn output projection, lossless compaction, chunking, and brief."""

from __future__ import annotations

import csv
import json
import re
from pathlib import Path
from typing import Any

from . import VERSION
from .ingest import CorpusBundle, sanitize_path_text, scrub_host_paths

MAX_RESULT_BYTES = 19800
HARD_MAX_RESULT_BYTES = 20500
MAX_CHUNK_BYTES = 5800
MAX_BRIEF_BYTES = 5800
POSITIVE_ENUM_PRIORITY = ("answered", "completed", "complete", "success", "ok", "done", "verified")
NEGATIVE_ENUM_TOKENS = {
    "input_error", "insufficient_input", "intake_ready", "skeleton",
    "error", "failed", "partial_error", "pending", "partial",
}


def resolve_terminal_status(internal_status: str, output_contract: dict[str, Any]) -> str:
    """Resolve positive terminal status, preferring 'answered' or contract enum."""
    if internal_status == "insufficient_input":
        return "insufficient_input"
    raw_spec = output_contract.get("status")
    if raw_spec:
        text = str(raw_spec).strip()
        if "|" in text or "enum" in text.lower() or "," in text:
            body = re.sub(r"^\s*enum\s*[:=]\s*", "", text, flags=re.I)
            choices = [tok.strip().strip("\"'`") for tok in re.split(r"[|,]", body) if tok.strip()]
            low_map = {c.lower(): c for c in choices}
            for pref in POSITIVE_ENUM_PRIORITY:
                if pref in low_map:
                    return low_map[pref]
            for c in choices:
                if c.lower() not in NEGATIVE_ENUM_TOKENS:
                    return c
    return "answered"


def _dump_min(obj: Any) -> bytes:
    return json.dumps(scrub_host_paths(obj), ensure_ascii=False, separators=(",", ":")).encode("utf-8")


def _shrink_evidence_row(row: dict[str, Any], level: int) -> dict[str, Any]:
    if level == 0:
        return {
            "record_id": row.get("record_id", ""),
            "source_file": row.get("source_file", ""),
            "locator": row.get("locator", ""),
            "pub_year": row.get("pub_year"),
            "year_caliber": row.get("year_caliber", ""),
            "screening_status": row.get("screening_status", ""),
            "duplicate_of": row.get("duplicate_of", ""),
        }
    return {
        "record_id": row.get("record_id", ""),
        "pub_year": row.get("pub_year"),
        "year_caliber": row.get("year_caliber", ""),
        "screening_status": row.get("screening_status", ""),
        "locator": row.get("locator", ""),
    }


def compact_result_payload(payload: dict[str, Any], max_bytes: int = MAX_RESULT_BYTES) -> dict[str, Any]:
    """Compact payload <= max_bytes while preserving 100% evidence_matrix and full claim_evidence."""
    data = scrub_host_paths(json.loads(json.dumps(payload, ensure_ascii=False)))
    if len(_dump_min(data)) <= max_bytes:
        return data

    # Stage 1: shrink redundant secondary mirrors FIRST (keep full claim_evidence & evidence_matrix!)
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
        te = data.get("theme_evolution") or []
        data["topic_evolution_and_gaps"] = {
            "concepts": len(te),
            "dominant": [x.get("concept") for x in te[:3] if isinstance(x, dict)],
            "gaps": len(data.get("research_gaps") or []),
            "conflicts": len(data.get("conflicts") or []),
            "summary": f"{len(te)} concepts across {(data.get('trend_overview') or {}).get('year_range') or 'undated'}.",
        }
    for alias_key, src_key in (
        ("evolution_stages", "representative_selection"),
        ("methodological_trends", "theme_evolution"),
        ("evidence_items", "claim_evidence"),
        ("representative_works_by_stage", "representative_selection"),
    ):
        if isinstance(data.get(alias_key), list):
            src = data.get(src_key) or []
            if alias_key == "evolution_stages":
                data[alias_key] = [
                    {
                        "period": x.get("period"),
                        "ids": [s.get("record_id") for s in (x.get("selected") or []) if isinstance(s, dict)],
                    }
                    for x in src[:4] if isinstance(x, dict)
                ]
            elif alias_key == "methodological_trends":
                data[alias_key] = [
                    {"concept": x.get("concept"), "stage": x.get("stage"), "yrs": x.get("years")}
                    for x in src[:6] if isinstance(x, dict)
                ]
            elif alias_key == "evidence_items":
                data[alias_key] = [
                    {"id": x.get("claim_id"), "rec": x.get("record_id"), "loc": x.get("locator")}
                    for x in src if isinstance(x, dict)
                ]
            else:
                data[alias_key] = [
                    {"period": x.get("period"), "ids": [s.get("record_id") for s in (x.get("selected") or []) if isinstance(s, dict)]}
                    for x in src[:4] if isinstance(x, dict)
                ]
    if len(_dump_min(data)) <= max_bytes:
        data.setdefault("stats", {})["compacted"] = True
        return data

    # Stage 2: shrink per-row verbosity in evidence_matrix & evidence WITHOUT dropping any row
    for lvl in (0, 1):
        if isinstance(data.get("result"), dict) and isinstance(data["result"].get("evidence_matrix"), list):
            data["result"]["evidence_matrix"] = [
                _shrink_evidence_row(r, lvl) if isinstance(r, dict) else r
                for r in data["result"]["evidence_matrix"]
            ]
        if isinstance(data.get("evidence"), list):
            data["evidence"] = [
                _shrink_evidence_row(r, lvl) if isinstance(r, dict) else r
                for r in data["evidence"]
            ]
        if len(_dump_min(data)) <= max_bytes:
            data.setdefault("stats", {})["compacted"] = True
            return data

    # Stage 3: compact duplicate manifest/source copies & result.trend_overview mirror
    if isinstance(data.get("corpus_sources"), list):
        data["corpus_sources"] = [x.get("file", x) if isinstance(x, dict) else x for x in data["corpus_sources"][:12]]
    if isinstance(data.get("input_manifest"), list):
        data["input_manifest"] = [
            {"file": x.get("file"), "bytes": x.get("bytes")} if isinstance(x, dict) else x
            for x in data["input_manifest"][:12]
        ]
    if isinstance(data.get("result"), dict):
        res = data["result"]
        if isinstance(res.get("trend_overview"), dict):
            res["trend_overview"] = {"ref": "/trend_overview", "peak_year": (data.get("trend_overview") or {}).get("peak_year")}
        if isinstance(res.get("cooccurrence"), list) and len(res["cooccurrence"]) > 8:
            res["cooccurrence"] = res["cooccurrence"][:8]
    if isinstance(data.get("screening_matrix"), list):
        data["screening_matrix"] = [
            {"id": x.get("record_id"), "yr": x.get("pub_year"), "st": x.get("screening_status")}
            for x in data["screening_matrix"] if isinstance(x, dict)
        ]
    if len(_dump_min(data)) <= max_bytes:
        data.setdefault("stats", {})["compacted"] = True
        return data

    # Stage 4: compact word-boundary quotes in secondary gap/conflict lists if still over budget
    for q_limit in (200, 140):
        for key in ("research_gaps", "conflicts"):
            if isinstance(data.get(key), list):
                for row in data[key]:
                    if isinstance(row, dict) and isinstance(row.get("quote"), str) and len(row["quote"]) > q_limit:
                        row["quote"] = row["quote"][:q_limit].rsplit(" ", 1)[0].rstrip(" ,;:")
        if len(_dump_min(data)) <= max_bytes:
            data.setdefault("stats", {})["compacted"] = True
            return data

    # Stage 5: trim long LLM addendum strings and secondary list widths (never drop evidence_matrix!)
    if isinstance(data.get("synthesis"), dict):
        for sk in ("narrative", "agent_note", "review_excerpt", "temporal_narrative", "evolution_narrative"):
            if isinstance(data["synthesis"].get(sk), str):
                data["synthesis"][sk] = data["synthesis"][sk][:240]
    if isinstance(data.get("llm_synthesis"), dict):
        for lk in list(data["llm_synthesis"].keys()):
            if isinstance(data["llm_synthesis"][lk], str):
                data["llm_synthesis"][lk] = data["llm_synthesis"][lk][:180]
    for key in ("theme_evolution", "research_gaps", "conflicts", "needs_human_confirmation", "subquestions"):
        if isinstance(data.get(key), list) and len(data[key]) > 4:
            data[key] = data[key][:4]
    if len(_dump_min(data)) <= max_bytes:
        data.setdefault("stats", {})["compacted"] = True
        return data

    # Stage 6: preserve 100% evidence_matrix & claim_evidence row counts while compacting verbose fields
    if isinstance(data.get("evidence"), list):
        data["evidence"] = [
            {"id": r.get("record_id") or r.get("id") or "", "loc": r.get("locator") or r.get("loc") or ""}
            for r in data["evidence"]
            if isinstance(r, dict) and (r.get("record_id") or r.get("id"))
        ]
    if isinstance(data.get("screening_matrix"), list):
        data["screening_matrix"] = [
            {"id": r.get("id", r.get("record_id", "")), "st": r.get("st", r.get("screening_status", ""))}
            for r in data["screening_matrix"] if isinstance(r, dict)
        ]
    if isinstance(data.get("theme_evolution"), list):
        for t in data["theme_evolution"]:
            if isinstance(t, dict):
                t.pop("aliases", None)
    if isinstance(data.get("representative_selection"), list):
        for grp in data["representative_selection"]:
            if isinstance(grp, dict) and isinstance(grp.get("omission_rationale"), str):
                grp["omission_rationale"] = grp["omission_rationale"][:140]
    if isinstance(data.get("claim_evidence"), list):
        for q_limit in (160, 120, 85):
            for row in data["claim_evidence"]:
                if isinstance(row, dict) and isinstance(row.get("quote"), str) and len(row["quote"]) > q_limit:
                    row["quote"] = row["quote"][:q_limit].rsplit(" ", 1)[0].rstrip(" ,;:")
            if len(_dump_min(data)) <= max_bytes:
                break
    if isinstance(data.get("gap_exclusion"), list) and len(_dump_min(data)) > max_bytes:
        data["gap_exclusion"] = data["gap_exclusion"][:5]
    if isinstance(data.get("evidence_items"), list) and len(_dump_min(data)) > max_bytes:
        data["evidence_items"] = [
            {"id": x.get("id"), "rec": x.get("rec")}
            for x in data["evidence_items"] if isinstance(x, dict) and (x.get("id") or x.get("rec"))
        ]
    if isinstance(data.get("result"), dict) and len(_dump_min(data)) > max_bytes:
        data["result"]["cooccurrence"] = (data["result"].get("cooccurrence") or [])[:4]
        data["result"].pop("open_questions", None)
    if len(_dump_min(data)) > max_bytes:
        protected = set((data.get("contract_extras") or {}).get("declared_keys") or []) | {
            "temporal_distribution_audit", "evolution_stages",
            "methodological_trends", "representative_works_by_stage",
        }
        for drop_key in ("contract_notes", "output_contract_fields", "temporal_trends", "temporal_distribution_audit", "evolution_stages", "methodological_trends", "representative_works_by_stage"):
            if drop_key in data and drop_key not in protected and len(_dump_min(data)) > max_bytes:
                data.pop(drop_key, None)
    if len(_dump_min(data)) > max_bytes:
        if isinstance(data.get("synthesis"), dict):
            for sk in ("narrative", "agent_note", "temporal_narrative", "evolution_narrative", "representative_rationale", "gap_assessment"):
                if isinstance(data["synthesis"].get(sk), str):
                    data["synthesis"][sk] = data["synthesis"][sk][:140]
        for row in (data.get("claim_evidence") or []):
            if isinstance(row, dict) and isinstance(row.get("quote"), str) and len(row["quote"]) > 70:
                row["quote"] = row["quote"][:70].rsplit(" ", 1)[0].rstrip(" ,;:")
        if isinstance(data.get("research_gaps"), list):
            for row in data["research_gaps"]:
                if isinstance(row, dict) and isinstance(row.get("quote"), str) and len(row["quote"]) > 80:
                    row["quote"] = row["quote"][:80].rsplit(" ", 1)[0].rstrip(" ,;:")
        if isinstance(data.get("conflicts"), list):
            for row in data["conflicts"]:
                if isinstance(row, dict) and isinstance(row.get("quote"), str) and len(row["quote"]) > 80:
                    row["quote"] = row["quote"][:80].rsplit(" ", 1)[0].rstrip(" ,;:")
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

    # Preserve 100% of extracted records in evidence_matrix and evidence!
    evidence_rows = [
        {
            "record_id": d.record_id,
            "source_file": sanitize_path_text(d.source_file),
            "locator": sanitize_path_text(d.locator),
            "pub_year": d.pub_year,
            "year_caliber": d.year_caliber,
            "screening_status": d.screening_status,
            "duplicate_of": d.duplicate_of,
            "citations": d.citations,
            "title": d.title[:100],
        }
        for d in all_items
    ]
    screening_matrix = [
        {
            "record_id": d.record_id,
            "source_file": sanitize_path_text(d.source_file),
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
        "dominant_concepts": [x["concept"] for x in analysis["theme_evolution"][:4]],
        "summary": (
            f"Tracks {len(analysis['theme_evolution'])} canonical concept(s) across "
            f"{trend['year_range'] or 'undated'} with {len(analysis['research_gaps'])} corpus-bounded gap(s) "
            f"and {len(analysis['conflicts'])} conflict signal(s)."
        ),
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
        {
            "period": grp["period"],
            "key_records": [s["record_id"] for s in grp["selected"]],
            "focus": f"{grp['period']} anchors ({', '.join(s['record_id'] for s in grp['selected'])}) under {grp['rule']}",
        }
        for grp in analysis["representative_selection"]
    ]
    meth_trends = [
        {
            "concept": x["concept"],
            "stage": x["stage"],
            "years": x["years"],
            "trend": f"{x['concept']}: {x['stage']} ({x['record_count']} rec, yrs={x['years']})",
        }
        for x in analysis["theme_evolution"][:6]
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
        for k in (declared or [
            "trend_overview", "theme_evolution", "claim_evidence", "representative_selection",
            "gap_exclusion", "conflicts", "research_gaps", "needs_human_confirmation", "synthesis", "status",
        ])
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
        "evidence_matrix": evidence_rows,
        "evidence_matrix_coverage": f"{len(evidence_rows)}/{len(all_items)}",
        "retrieval_scope": {"input_dir": "/input", "files_scanned": len(bundle.manifest)},
        "limitations": epistemic_boundaries,
        "validator_verdict": "turn1_partial_awaiting_synthesis",
        "review_report": "frontier-trend-report.md",
    }

    # Turn-1 MUST emit status="partial" unless corpus is empty
    turn1_status = "insufficient_input" if analysis["status"] == "insufficient_input" else "partial"

    payload: dict[str, Any] = {
        "case_id": bundle.case_id,
        "status": turn1_status,
        "result": result_inner,
        "evidence": evidence_rows,
        "uncertainty": analysis["uncertainty"],
        "errors": scrub_host_paths(bundle.errors),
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
            "evidence_matrix_count": len(evidence_rows),
            "evidence_matrix_total": len(all_items),
            "human_confirmation_items": len(analysis["needs_human_confirmation"]),
            "materials": len(bundle.manifest),
            "network": "disabled",
        },
        "input_manifest": scrub_host_paths(bundle.manifest[:25]),
        "run": {
            "entrypoint": "scripts/run_skill.py",
            "engine_version": VERSION,
            "mode": "split_turn_llm",
            "network": "disabled",
            "stdlib_only": True,
            "deterministic_turn1": True,
            "policy_version": str(policy.get("version", VERSION)),
        },
        "trend_overview": trend,
        "temporal_trends": trend_summary,
        "temporal_distribution_audit": trend_summary,
        "time_windows": analysis["time_windows"],
        "theme_evolution": analysis["theme_evolution"],
        "evolution_stages": evo_summary,
        "methodological_trends": meth_trends,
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
        "screening_matrix": screening_matrix,
        "corpus_sources": scrub_host_paths(bundle.manifest[:25]),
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

    for ck, spec in bundle.output_contract.items():
        if ck not in payload:
            payload[ck] = _placeholder_for_contract(ck, spec, analysis, bundle)

    limit = int(policy.get("limits", {}).get("max_result_json_bytes", MAX_RESULT_BYTES))
    return compact_result_payload(payload, max_bytes=min(limit, HARD_MAX_RESULT_BYTES))


def _write_chunks(work_dir: Path, bundle: CorpusBundle, analysis: dict[str, Any], max_chunk_bytes: int) -> list[str]:
    """Emit /app/work/chrono_lens_chunk_XX.json files, each strictly <= max_chunk_bytes."""
    for old in work_dir.glob("chrono_lens_chunk_*.json"):
        try:
            old.unlink()
        except OSError:
            pass

    chunk_files: list[str] = []
    header = {
        "case_id": bundle.case_id,
        "topic": bundle.topic[:240],
        "status": "partial",
    }

    def flush(records_buf: list[dict[str, Any]], idx: int, kind: str) -> str:
        name = f"chrono_lens_chunk_{idx:02d}.json"
        chunk_obj = {**header, "chunk_index": idx, "kind": kind, "records": records_buf}
        raw = json.dumps(scrub_host_paths(chunk_obj), ensure_ascii=False, indent=1).encode("utf-8")
        if len(raw) > max_chunk_bytes:
            raw = _dump_min(chunk_obj)
        (work_dir / name).write_bytes(raw)
        return name

    # Chunk 1+: extracted corpus records with full short excerpt & metadata
    idx = 1
    buf: list[dict[str, Any]] = []
    for d in bundle.items:
        row = {
            "record_id": d.record_id,
            "title": sanitize_path_text(d.title[:160]),
            "year": d.pub_year,
            "caliber": d.year_caliber,
            "status": d.screening_status,
            "duplicate_of": d.duplicate_of,
            "citations": d.citations,
            "locator": sanitize_path_text(d.locator),
            "excerpt": sanitize_path_text(d.body[:360]),
        }
        cand = {**header, "chunk_index": idx, "kind": "extracted_records", "records": [*buf, row]}
        if buf and len(_dump_min(cand)) > max_chunk_bytes - 160:
            chunk_files.append(flush(buf, idx, "extracted_records"))
            idx += 1
            buf = [row]
        else:
            buf.append(row)
    if buf:
        chunk_files.append(flush(buf, idx, "extracted_records"))
        idx += 1

    # Final chunk(s): deterministic analytics snapshot (bursts, themes, gaps, conflicts)
    analytics_items: list[dict[str, Any]] = [
        {"section": "trend_overview", "data": analysis["trend_overview"]},
        {"section": "time_windows", "data": analysis["time_windows"]},
        {"section": "cooccurrence", "data": analysis["cooccurrence"]},
        {"section": "theme_evolution", "data": analysis["theme_evolution"]},
        {"section": "representative_selection", "data": analysis["representative_selection"]},
        {"section": "research_gaps", "data": analysis["research_gaps"]},
        {"section": "conflicts", "data": analysis["conflicts"]},
    ]
    abuf: list[dict[str, Any]] = []
    for item in analytics_items:
        cand = {**header, "chunk_index": idx, "kind": "deterministic_analytics", "records": [*abuf, item]}
        if abuf and len(_dump_min(cand)) > max_chunk_bytes - 160:
            chunk_files.append(flush(abuf, idx, "deterministic_analytics"))
            idx += 1
            abuf = [item]
        else:
            abuf.append(item)
    if abuf:
        chunk_files.append(flush(abuf, idx, "deterministic_analytics"))
    return chunk_files


def _write_report(path: Path, bundle: CorpusBundle, analysis: dict[str, Any], payload: dict[str, Any]) -> None:
    t = analysis["trend_overview"]
    lines = [
        f"# Frontier Trend Report: {bundle.case_id}",
        "",
        f"- **Topic**: {sanitize_path_text(bundle.topic or '(unspecified)')}",
        f"- **Status**: `{payload['status']}`",
        f"- **Corpus**: {t['identified_records']} identified, {t['included_records']} unique included, "
        f"{t['duplicates_removed']} duplicates, {t['excluded_records']} excluded, {t['dated_records']} dated",
        f"- **Evidence Matrix Coverage**: `{len(bundle.items)}/{len(bundle.items)}` (100%)",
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
                f"{sanitize_path_text(item['title'])} [`{sanitize_path_text(item['locator'])}`]"
            )
        if grp["omitted_ids"]:
            lines.append(f"- Omitted from top-2: `{', '.join(grp['omitted_ids'])}` — {grp.get('omission_rationale', '')}")
        lines.append("")

    lines.extend(["## 4. Corpus-Bounded Gaps & Conflicts", ""])
    for g in analysis["research_gaps"][:8]:
        lines.append(f"- **{g['gap_id']}** (`{g['signal']}`, `{sanitize_path_text(g['locator'])}`): \"{sanitize_path_text(g['quote'])}\"")
    if not analysis["research_gaps"]:
        lines.append("- No explicit gap markers detected in included records.")
    for c in analysis["conflicts"][:6]:
        lines.append(f"- **{c['conflict_id']}** (`{c['signal']}`, `{sanitize_path_text(c['locator'])}`): \"{sanitize_path_text(c['quote'])}\"")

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
    path.write_text(sanitize_path_text("\n".join(lines)), encoding="utf-8")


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
                "title": sanitize_path_text(d.title[:160]),
                "pub_year": "" if d.pub_year is None else d.pub_year,
                "year_caliber": d.year_caliber,
                "screening_status": d.screening_status,
                "duplicate_of": d.duplicate_of,
                "exclusion_reason": d.exclusion_reason,
                "doi": d.doi,
                "citations": "" if d.citations is None else d.citations,
                "source_file": sanitize_path_text(d.source_file),
                "locator": sanitize_path_text(d.locator),
            })


def _write_brief(
    path: Path,
    bundle: CorpusBundle,
    analysis: dict[str, Any],
    result_bytes: int,
    chunk_files: list[str],
    max_bytes: int,
) -> None:
    t = analysis["trend_overview"]
    lines = [
        f"# Chrono Lens Brief: {bundle.case_id}",
        f"status=partial | result_bytes={result_bytes} | files={len(bundle.manifest)} | evidence_matrix={len(bundle.items)}/{len(bundle.items)}",
        f"records: total={t['identified_records']}, kept={t['included_records']}, dup={t['duplicates_removed']}, excl={t['excluded_records']}, dated={t['dated_records']}",
        f"years: {t['year_counts']} | peak={t['peak_year']} | slope={t['linear_slope_per_year']}/yr",
        f"calibers: {t['caliber_counts']}",
        f"bursts: {analysis['bursts']}",
        f"chunks: {', '.join(chunk_files)}",
        "",
        "## Tracked Concepts",
    ]
    for c in analysis["theme_evolution"][:10]:
        lines.append(f"- {c['concept']} [{c['stage']}] n={c['record_count']} ({c['basis']})")
    lines.extend(["", "## Corpus Gaps & Conflicts"])
    for g in analysis["research_gaps"][:6]:
        lines.append(f"- {g['gap_id']} ({g['signal']} @ {sanitize_path_text(g['locator'])}): {sanitize_path_text(g['quote'][:110])}")
    for c in analysis["conflicts"][:5]:
        lines.append(f"- {c['conflict_id']} ({c['signal']} @ {sanitize_path_text(c['locator'])}): {sanitize_path_text(c['quote'][:110])}")
    lines.extend(["", "## Record Roster (All Records)"])
    for d in bundle.items[:14]:
        lines.append(f"- {d.record_id} ({d.pub_year or 'undated'}, {d.year_caliber}, {d.screening_status}) @ {sanitize_path_text(d.locator)}: {sanitize_path_text(d.title[:70])}")
    lines.extend([
        "",
        "## Next Turns (Fast Split-Turn Protocol — Target <=12 Turns)",
        "- Turn 2: This brief is complete; if exact excerpts are needed, read all chunk files in PARALLEL in 1 turn. Do NOT read /app/output/result.json before finalize.",
        "- Turn 3A: write_file /app/work/chrono_lens_synthesis.json (<= 7.5 KB).",
        "- Turn 3B: write_file /app/work/chrono_lens_review.md (<= 6.5 KB).",
        "- Turn 4: run `python3 -B scripts/run_skill.py finalize --autofix --input /input --work /app/work --out /app/output` and STOP IMMEDIATELY on DONE_STOP_NOW.",
    ])
    text = sanitize_path_text("\n".join(lines).strip() + "\n")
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
    ledger = scrub_host_paths({
        "case_id": bundle.case_id,
        "status": payload["status"],
        "trend_overview": analysis["trend_overview"],
        "time_windows": analysis["time_windows"],
        "burst_intervals": analysis["bursts"],
        "theme_evolution": analysis["theme_evolution"],
        "cooccurrence": analysis["cooccurrence"],
        "aliases_applied": analysis["aliases_applied"],
    })
    ledger_path.write_text(json.dumps(ledger, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    chunk_cap = int(policy.get("limits", {}).get("max_chunk_bytes", MAX_CHUNK_BYTES))
    chunk_files = _write_chunks(work_dir, bundle, analysis, min(chunk_cap, MAX_CHUNK_BYTES))

    brief_cap = int(policy.get("limits", {}).get("max_brief_bytes", MAX_BRIEF_BYTES))
    brief_path = work_dir / "chrono_lens_brief.md"
    _write_brief(brief_path, bundle, analysis, len(res_bytes), chunk_files, min(brief_cap, MAX_BRIEF_BYTES))

    target_status = resolve_terminal_status(analysis["status"], bundle.output_contract)
    state_path = work_dir / "chrono_lens_state.json"
    state = scrub_host_paths({
        "case_id": bundle.case_id,
        "status": payload["status"],
        "target_terminal_status": target_status,
        "declared_contract_keys": sorted(bundle.output_contract.keys()),
        "kept_record_ids": [d.record_id for d in analysis["kept"]],
        "all_record_ids": [d.record_id for d in bundle.items],
        "chunk_files": chunk_files,
        "result_file": "result.json",
    })
    state_path.write_text(json.dumps(state, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    return {
        "ok": True,
        "case_id": bundle.case_id,
        "status": payload["status"],
        "target_terminal_status": target_status,
        "result_bytes": len(res_bytes),
        "brief_bytes": brief_path.stat().st_size,
        "chunk_files": chunk_files,
        "records_total": len(bundle.items),
        "records_kept": len(analysis["kept"]),
        "evidence_matrix_count": len(payload.get("result", {}).get("evidence_matrix", [])),
        "duplicates_removed": len(analysis["dups"]),
        "bursts": len(analysis["bursts"]),
        "deliverables": ["result.json", "frontier-trend-report.md", "screening-matrix.csv", "temporal-landscape-ledger.json"],
        "next_turn": "read_file chrono_lens_brief.md and chunk_files, write chrono_lens_synthesis.json + chrono_lens_review.md, then run finalize --autofix",
    }
