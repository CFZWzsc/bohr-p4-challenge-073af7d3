"""Dynamic output_contract projection, alias resolution, companion artifacts, and work brief."""

from __future__ import annotations

import csv
import difflib
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Tuple

from .archive_reader import (
    CorpusBundle,
    clip_prose_utf8,
    load_compass_policy,
    trim_verbatim_boundary,
)
from .chronicle_metrics import AnalysisSnapshot

CONTRACT_META_IGNORE = frozenset({"format", "encoding", "max_bytes", "description", "version", "notes", "required_files", "type", "additionalProperties"})
LEGITIMATE_EMPTY_ARRAY_KEYS = frozenset({"errors", "processing_errors", "warnings", "conflicts", "contradictions", "unit_mismatch_warnings", "duplicate_links", "omissions"})


def extract_contract_spec(contract: Any) -> Tuple[List[str], Dict[str, str], str]:
    """Parse output_contract in mapping, list, JSON Schema, or string form into (keys, type_hints, shape)."""
    keys: List[str] = []
    type_hints: Dict[str, str] = {}
    shape = "absent"

    def _infer_hint(val: Any) -> str:
        if isinstance(val, dict):
            t = str(val.get("type") or "").lower()
            if t in ("array", "list"):
                return "array"
            if t in ("object", "dict"):
                return "object"
            if t in ("string", "str"):
                return "string"
            if t in ("boolean", "bool"):
                return "boolean"
            if t in ("integer", "number", "float"):
                return "number"
            return "any"
        s = str(val or "").strip().lower()
        if s.startswith(("array", "list", "[")) or "array[" in s:
            return "array"
        if s.startswith(("object", "dict", "{")):
            return "object"
        if s.startswith(("string", "str", "text", "enum")):
            return "string"
        if s.startswith(("bool", "boolean")):
            return "boolean"
        if s.startswith(("int", "float", "number")):
            return "number"
        return "any"

    if isinstance(contract, dict) and contract:
        for list_key in ("required_keys", "required_root_keys", "root_keys", "keys", "required"):
            v = contract.get(list_key)
            if isinstance(v, list) and v and all(isinstance(x, str) for x in v):
                shape = f"dict:{list_key}"
                keys = list(dict.fromkeys(v))
                break
        props = contract.get("properties")
        if isinstance(props, dict) and props:
            shape = "json_schema"
            for k, v in props.items():
                sk = str(k)
                if sk not in keys:
                    keys.append(sk)
                type_hints[sk] = _infer_hint(v)
        elif not keys and isinstance(contract.get("fields"), dict):
            shape = "dict:fields"
            for k, v in contract["fields"].items():
                sk = str(k)
                keys.append(sk)
                type_hints[sk] = _infer_hint(v)
        elif not keys and isinstance(contract.get("fields"), list):
            shape = "list:fields"
            for item in contract["fields"]:
                if isinstance(item, str) and item.strip():
                    keys.append(item.strip())
                elif isinstance(item, dict):
                    nm = item.get("name") or item.get("field") or item.get("key")
                    if isinstance(nm, str) and nm.strip():
                        keys.append(nm.strip())
                        type_hints[nm.strip()] = _infer_hint(item)
        elif not keys:
            shape = "mapping"
            for k, v in contract.items():
                sk = str(k)
                if sk in CONTRACT_META_IGNORE:
                    continue
                keys.append(sk)
                type_hints[sk] = _infer_hint(v)
    elif isinstance(contract, list):
        shape = "list"
        for item in contract:
            if isinstance(item, str) and item.strip():
                keys.append(item.strip())
            elif isinstance(item, dict):
                nm = item.get("name") or item.get("field") or item.get("key") or item.get("id")
                if isinstance(nm, str) and nm.strip():
                    keys.append(nm.strip())
                    type_hints[nm.strip()] = _infer_hint(item)
    elif isinstance(contract, str) and contract.strip():
        shape = "string"
        keys = [contract.strip()]

    return list(dict.fromkeys(keys)), type_hints, shape


def detect_allowed_status_enums(contract: Any, task_text: str) -> List[str]:
    """Extract explicitly declared status enum values from output_contract.status or task.md."""
    candidates: List[str] = []
    if isinstance(contract, dict):
        st_node = contract.get("status")
        if st_node is None and isinstance(contract.get("properties"), dict):
            st_node = contract["properties"].get("status")
        if isinstance(st_node, dict) and isinstance(st_node.get("enum"), list):
            candidates.extend(str(x).strip() for x in st_node["enum"] if isinstance(x, str) and x.strip())
        elif isinstance(st_node, str):
            for tok in re.findall(r"\b(answered|complete|completed|success|ok|partial|insufficient_input|insufficient_evidence|failed|error)\b", st_node.lower()):
                if tok not in candidates:
                    candidates.append(tok)
    if not candidates and task_text:
        for m in re.finditer(r"(?i)status[^\n]{0,120}", task_text):
            for tok in re.findall(r"\b(answered|complete|completed|success|ok)\b", m.group(0).lower()):
                if tok not in candidates:
                    candidates.append(tok)
    return list(dict.fromkeys(candidates))


def resolve_native_status(
    recommended: str,
    contract: Any,
    task_text: str,
    pol: Dict[str, Any],
) -> str:
    """Resolve status respecting contract-declared positive enum; never emit 'partial' on normal complete runs."""
    allowed = detect_allowed_status_enums(contract, task_text)
    if recommended in ("failed", "insufficient_input"):
        if allowed:
            for cand in (recommended, "insufficient_evidence", "failed", "error", "partial"):
                if cand in allowed:
                    return cand
        return recommended
    # Positive complete run
    priority = [str(x).lower() for x in (pol.get("positive_status_priority") or ["answered", "complete", "completed", "success", "ok"])]
    if allowed:
        for pref in priority:
            if pref in allowed:
                return pref
    return "success"


def _build_not_determinable(field_name: str, produced_keys: Sequence[str]) -> Dict[str, Any]:
    low_map = {k.lower(): k for k in produced_keys}
    close = difflib.get_close_matches(field_name.lower(), list(low_map.keys()), n=3, cutoff=0.35)
    closest = [low_map[c] for c in close] or sorted(produced_keys)[:3]
    return {
        "status": "not_determinable",
        "produced": False,
        "field": field_name,
        "reason": "No deterministic derivation maps to this custom key from the supplied closed corpus; not fabricated.",
        "closest_produced_fields": closest,
        "next_action": "Supply domain evidence or leave explicitly unavailable during manual review.",
    }


def _build_canonical_pool(bundle: CorpusBundle, snap: AnalysisSnapshot, out_dir: Path) -> Dict[str, Any]:
    epistemic_str = (
        f"Closed-corpus synthesis (network=disabled) bounded to {snap.flow['identified']} record(s) across "
        f"{len(bundle.materials)} source file(s); GRADE certainty={snap.grade_assessment['certainty']}. "
        "Neither global completeness, global novelty, nor completed prospective experiments are claimed."
    )
    enriched_subqs = [
        {
            "subquestion_id": sq["subquestion_id"],
            "question": sq["question"],
            "status": "addressed_within_closed_corpus" if snap.flow["identified"] > 0 else "insufficient_evidence",
            "grade_certainty": snap.grade_assessment["certainty"],
            "supporting_records": [r.record_id for r in bundle.records if not r.duplicate_of][:5],
        }
        for sq in bundle.subquestions
    ]
    key_findings_list = [
        {
            "record_id": row["record_id"],
            "source_file": row["source_file"],
            "pub_year": row["pub_year"],
            "key_finding": row["key_finding"],
            "locator": row["locator"],
            "verbatim_quote": row["verbatim_quote"],
        }
        for row in snap.evidence_matrix
        if not row["duplicate_of"]
    ]
    topic_evo_and_gaps = {
        "theme_evolution": [
            {
                "theme": r["theme"],
                "stage": r["stage"],
                "lifecycle_label": r["lifecycle_label"],
                "from_year": r["from_year"],
                "to_year": r["to_year"],
                "emergence_ratio": r.get("emergence_ratio"),
                "merge_source": r["merge_rule"]["source"],
                "source_ids": r["source_ids"][:3],
            }
            for r in snap.theme_evolution[:8]
        ],
        "evolution_stages": [
            {
                "stage_id": st["stage_id"],
                "year_span": st["year_span"],
                "record_ids": st["record_ids"],
                "theme_shift_mechanism": st["theme_shift_mechanism"],
                "driver_of_change": st["driver_of_change"],
            }
            for st in snap.evolution_stages
        ],
        "cooccurrence_candidates": snap.cooccurrence[:4],
        "drift_and_homonymy": snap.drift_and_homonymy,
        "research_gaps": snap.research_gaps[:6],
        "conflicts": snap.conflicts[:3],
        "corpus_zero_hit_boundary": snap.corpus_zero_hit_boundary,
    }
    compact_windows = [
        {
            "window": w["window"],
            "period_from": w["period_from"],
            "period_to": w["period_to"],
            "record_count": w["record_count"],
            "record_ids": w["record_ids"],
            "dominant_terms": w["dominant_terms"],
            "basis_source": w["basis_source"],
            "representative_record_id": (w["representative"] or {}).get("record_id") if isinstance(w.get("representative"), dict) else None,
            "covered_stages": w["covered_stages"],
        }
        for w in snap.time_windows
    ]
    compact_matrix = [
        {
            "record_id": row["record_id"],
            "source_id": row["source_id"],
            "source_file": row["source_file"],
            "locator": row["locator"],
            "title": row["title"],
            "pub_year": row["pub_year"],
            "year_basis": row["year_basis"],
            "doi": row["doi"],
            "citations_in_batch": row["citations_in_batch"],
            "health": row["health"],
            "duplicate_of": row["duplicate_of"],
            "included_in_series": row["included_in_series"],
            "screening_status": row["screening_status"],
            "screening_rules": row["screening_rules"],
            "verbatim_quote": row["verbatim_quote"],
            "quote_verified": row["quote_verified"],
        }
        for row in snap.evidence_matrix
    ]
    compact_claims = [
        {k: v for k, v in c.items() if k != "quote"}
        for c in snap.claim_evidence[:14]
    ]
    bounded_gaps_proto = {
        "identified_gaps": snap.research_gaps[:6],
        "gap_exclusion": snap.gap_exclusion[:4],
        "corpus_present_without_match": snap.corpus_zero_hit_boundary,
        "prospective_constraints": bundle.screening_protocol,
        "grade_certainty": snap.grade_assessment,
    }
    return {
        "topic": bundle.topic,
        "trend_overview": snap.temporal,
        "temporal_trends": snap.temporal,
        "temporal_distribution_audit": snap.temporal,
        "temporal_trend_synthesis": snap.temporal,
        "flow": snap.flow,
        "prisma_flow": snap.flow,
        "terms": snap.terms[:10],
        "time_windows": compact_windows,
        "periods": compact_windows,
        "theme_evolution": snap.theme_evolution[:10],
        "topic_evolution_trajectory": {
            "evolution_stages": snap.evolution_stages,
            "theme_evolution": topic_evo_and_gaps["theme_evolution"],
            "cooccurrence_candidates": snap.cooccurrence[:4],
            "drift_and_homonymy": snap.drift_and_homonymy,
        },
        "evolution_stages": snap.evolution_stages,
        "topic_evolution_stages": snap.evolution_stages,
        "topic_evolution_and_gaps": topic_evo_and_gaps,
        "methodological_trends": snap.methodological_trends,
        "cooccurrence": snap.cooccurrence[:6],
        "drift_and_homonymy": snap.drift_and_homonymy,
        "representative_selection": snap.representative_selection,
        "representative_works": snap.representative_selection,
        "representative_works_by_stage": snap.representative_selection,
        "subquestions": enriched_subqs,
        "key_finding": key_findings_list,
        "key_findings": key_findings_list,
        "claim_evidence": compact_claims,
        "evidence_items": compact_claims,
        "evidence": compact_claims,
        "evidence_matrix": compact_matrix,
        "screening_matrix": compact_matrix,
        "screening_and_evidence_matrix": compact_matrix,
        "corpus_sources": compact_matrix,
        "open_questions": [{k: v for k, v in oq.items() if k != "quote"} for oq in snap.open_questions[:6]],
        "conflicts": snap.conflicts[:5],
        "research_gaps": snap.research_gaps[:6],
        "gap_exclusion": snap.gap_exclusion[:5],
        "bounded_research_gaps_and_protocol": bounded_gaps_proto,
        "uncertainty": snap.uncertainties[:8],
        "data_and_method_uncertainties": snap.uncertainties[:8],
        "needs_human_confirmation": snap.needs_human_confirmation[:6],
        "retrieval_scope": snap.retrieval_scope,
        "unit_audit": snap.unit_audit,
        "grade_assessment": snap.grade_assessment,
        "synthesis": snap.synthesis,
        "review_report": snap.review_report,
        "self_check": snap.self_check,
        "epistemic_boundaries": epistemic_str,
        "limitations": [
            epistemic_str,
            "Term lifecycles enforce small-n half-window guards; co-occurrence signals are candidate-only.",
            "Representative works use multi-criterion weighting (origin/validation/failure/capped citations) rather than citation-only ranking.",
        ],
        "report_path": str(out_dir / "frontier-trend-report.md"),
        "screening_matrix_path": str(out_dir / "screening-matrix.csv"),
        "temporal_ledger_path": str(out_dir / "temporal-landscape-ledger.json"),
    }


ALIAS_TABLE: Dict[str, str] = {
    "summary": "synthesis",
    "report": "synthesis",
    "narrative_report": "review_report",
    "report_text": "review_report",
    "trend_summary": "trend_overview",
    "overview": "trend_overview",
    "temporal_analysis": "trend_overview",
    "timeline": "time_windows",
    "stages": "evolution_stages",
    "themes": "theme_evolution",
    "evolution": "theme_evolution",
    "topic_evolution": "topic_evolution_trajectory",
    "theme_series": "terms",
    "claims": "claim_evidence",
    "evidence_claims": "claim_evidence",
    "gaps": "research_gaps",
    "gap": "research_gaps",
    "open_question": "open_questions",
    "contradictions": "conflicts",
    "conflicting_evidence": "conflicts",
    "questions": "needs_human_confirmation",
    "human_confirmation": "needs_human_confirmation",
    "scope": "retrieval_scope",
    "search_scope": "retrieval_scope",
    "notes": "uncertainty",
    "uncertainties": "uncertainty",
    "limits": "limitations",
    "epistemic_limits": "epistemic_boundaries",
    "representative": "representative_selection",
    "sub_questions": "subquestions",
    "method_trends": "methodological_trends",
    "method_lineage": "methodological_trends",
    "sources": "corpus_sources",
    "source_materials": "corpus_sources",
    "findings": "key_finding",
    "finding": "key_finding",
    "grade": "grade_assessment",
}


def _coerce_value_to_hint(val: Any, hint: str, key_name: str, out_dir: Path) -> Any:
    if key_name.lower().endswith("_path") or key_name.lower() in ("report_file", "markdown_report_path"):
        if "csv" in key_name.lower() or "screen" in key_name.lower() or "matrix" in key_name.lower():
            return str(out_dir / "screening-matrix.csv")
        if "ledger" in key_name.lower() or "stat" in key_name.lower():
            return str(out_dir / "temporal-landscape-ledger.json")
        return str(out_dir / "frontier-trend-report.md")
    if hint == "string":
        if isinstance(val, str):
            return val
        if isinstance(val, dict):
            for k in ("narrative", "text", "summary", "growth_note", "claim_strength_cap"):
                if isinstance(val.get(k), str) and val[k].strip():
                    return val[k]
            return json.dumps(val, ensure_ascii=False)[:400]
        if isinstance(val, list):
            return "; ".join(str(x) if isinstance(x, str) else str(x.get("key_finding") or x.get("basis") or x.get("claim") or x) for x in val[:5])
    if hint == "array" and not isinstance(val, list):
        if isinstance(val, dict):
            for k in ("identified_gaps", "evolution_stages", "theme_evolution", "checks"):
                if isinstance(val.get(k), list):
                    return val[k]
            return [val]
        return [val]
    if hint == "object" and not isinstance(val, dict):
        if isinstance(val, list):
            return {"items": val, "count": len(val)}
        return {"summary": str(val)}
    return val


def build_contract_payload(
    bundle: CorpusBundle,
    snap: AnalysisSnapshot,
    out_dir: Path,
    pol: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    policy = pol or load_compass_policy()
    status_val = resolve_native_status(snap.recommended_status, bundle.output_contract, bundle.task_text, policy)
    pool = _build_canonical_pool(bundle, snap, out_dir)
    c_keys, hints, shape = extract_contract_spec(bundle.output_contract)

    payload: Dict[str, Any] = {
        "case_id": bundle.case_id,
        "status": status_val,
    }

    aliases_applied: Dict[str, str] = {}
    not_det: List[str] = []

    if c_keys:
        for k in c_keys:
            if k in ("case_id", "status"):
                continue
            low_k = k.lower()
            hint = hints.get(k, "any")
            if k in pool:
                payload[k] = _coerce_value_to_hint(pool[k], hint, k, out_dir)
            elif low_k in pool:
                payload[k] = _coerce_value_to_hint(pool[low_k], hint, k, out_dir)
            elif low_k in ALIAS_TABLE and ALIAS_TABLE[low_k] in pool:
                target = ALIAS_TABLE[low_k]
                payload[k] = _coerce_value_to_hint(pool[target], hint, k, out_dir)
                aliases_applied[k] = target
            elif low_k.endswith("_path") or low_k.endswith("_file"):
                payload[k] = _coerce_value_to_hint("", "string", k, out_dir)
            else:
                # Substring semantic fallback for rich custom contract names
                matched = _semantic_key_match(low_k, pool)
                if matched is not None:
                    tname, tval = matched
                    payload[k] = _coerce_value_to_hint(tval, hint, k, out_dir)
                    aliases_applied[k] = tname
                else:
                    payload[k] = _build_not_determinable(k, list(pool.keys()))
                    not_det.append(k)
    else:
        # Default comprehensive top-level structure when no output_contract was supplied
        for default_key in (
            "trend_overview",
            "time_windows",
            "theme_evolution",
            "evolution_stages",
            "representative_selection",
            "evidence_matrix",
            "claim_evidence",
            "research_gaps",
            "gap_exclusion",
            "conflicts",
            "uncertainty",
            "needs_human_confirmation",
            "grade_assessment",
            "synthesis",
            "epistemic_boundaries",
        ):
            payload[default_key] = pool[default_key]

    # Always guarantee lightweight traceability & non-duplicative audit metadata
    if "uncertainty" not in payload and "uncertainties" not in payload:
        payload["uncertainty"] = snap.uncertainties[:6]
    if "evidence_matrix" not in payload and "screening_matrix" not in payload and "screening_and_evidence_matrix" not in payload and "corpus_sources" not in payload:
        payload["corpus_coverage_index"] = [
            {
                "record_id": r["record_id"],
                "source_file": r["source_file"],
                "pub_year": r["pub_year"],
                "screening_status": r["screening_status"],
                "duplicate_of": r["duplicate_of"],
            }
            for r in snap.evidence_matrix
        ]

    payload["run_metadata"] = {
        "skill": "frontier-evidence-compass",
        "network": "disabled",
        "flow": snap.flow,
        "grade_certainty": snap.grade_assessment["certainty"],
        "contract_shape": shape,
        "aliases_applied": aliases_applied,
        "not_determinable_keys": not_det,
        "deliverables": [
            "result.json",
            "frontier-trend-report.md",
            "screening-matrix.csv",
            "temporal-landscape-ledger.json",
        ],
    }
    return payload


def _semantic_key_match(low_k: str, pool: Dict[str, Any]) -> Optional[Tuple[str, Any]]:
    rules: Tuple[Tuple[Tuple[str, ...], str], ...] = (
        (("evolution", "gap"), "topic_evolution_and_gaps"),
        (("temporal",), "trend_overview"),
        (("trend",), "trend_overview"),
        (("stage",), "evolution_stages"),
        (("window",), "time_windows"),
        (("period",), "time_windows"),
        (("theme",), "theme_evolution"),
        (("topic",), "theme_evolution"),
        (("method",), "methodological_trends"),
        (("representative",), "representative_selection"),
        (("screen",), "evidence_matrix"),
        (("matrix",), "evidence_matrix"),
        (("corpus",), "corpus_sources"),
        (("subquestion",), "subquestions"),
        (("finding",), "key_finding"),
        (("gap",), "research_gaps"),
        (("conflict",), "conflicts"),
        (("claim",), "claim_evidence"),
        (("evidence",), "claim_evidence"),
        (("uncertain",), "uncertainty"),
        (("boundar",), "epistemic_boundaries"),
        (("limit",), "epistemic_boundaries"),
        (("grade",), "grade_assessment"),
        (("confirm",), "needs_human_confirmation"),
        (("synth",), "synthesis"),
        (("report",), "review_report"),
        (("scope",), "retrieval_scope"),
        (("protocol",), "bounded_research_gaps_and_protocol"),
    )
    for tokens, target in rules:
        if all(t in low_k for t in tokens) and target in pool:
            return target, pool[target]
    return None


def write_companion_deliverables(
    bundle: CorpusBundle,
    snap: AnalysisSnapshot,
    work_dir: Path,
    out_dir: Path,
    pol: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Emit CSV screening matrix, JSON temporal ledger, Markdown report, work brief, and verifier state."""
    policy = pol or load_compass_policy()
    brief_cap = int((policy.get("payload_budgets") or {}).get("brief_md_utf8_cap", 6400))
    work_dir.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)

    # 1) screening-matrix.csv (100% N/N records)
    csv_path = out_dir / "screening-matrix.csv"
    cols = [
        "record_id",
        "source_id",
        "source_file",
        "pub_year",
        "year_basis",
        "pub_type",
        "doi",
        "citations_in_batch",
        "health",
        "duplicate_of",
        "screening_status",
        "screening_rules",
        "locator",
        "title",
        "authors",
        "venue",
    ]
    with csv_path.open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=cols, lineterminator="\n")
        w.writeheader()
        for row in snap.evidence_matrix:
            w.writerow(
                {
                    "record_id": row["record_id"],
                    "source_id": row["source_id"],
                    "source_file": row["source_file"],
                    "pub_year": "" if row["pub_year"] is None else row["pub_year"],
                    "year_basis": row["year_basis"],
                    "pub_type": row["pub_type"],
                    "doi": row["doi"],
                    "citations_in_batch": "" if row["citations_in_batch"] is None else row["citations_in_batch"],
                    "health": row["health"],
                    "duplicate_of": row["duplicate_of"] or "",
                    "screening_status": row["screening_status"],
                    "screening_rules": ";".join(row["screening_rules"]),
                    "locator": row["locator"],
                    "title": row["title"],
                    "authors": row["authors"],
                    "venue": row["venue"],
                }
            )

    # 2) temporal-landscape-ledger.json
    ledger_path = out_dir / "temporal-landscape-ledger.json"
    ledger_obj = {
        "case_id": bundle.case_id,
        "topic": bundle.topic,
        "source_files_count": len(bundle.materials),
        "flow": snap.flow,
        "temporal_analysis": snap.temporal,
        "terms": snap.terms,
        "theme_evolution": snap.theme_evolution,
        "cooccurrence_candidates": snap.cooccurrence,
        "drift_and_homonymy": snap.drift_and_homonymy,
        "time_windows": snap.time_windows,
        "evolution_stages": snap.evolution_stages,
        "representative_selection": snap.representative_selection,
        "unit_audit": snap.unit_audit,
        "grade_assessment": snap.grade_assessment,
        "self_check": snap.self_check,
    }
    ledger_path.write_text(json.dumps(ledger_obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # 3) frontier-trend-report.md (complete 4-pillar analytical baseline)
    rep_path = out_dir / "frontier-trend-report.md"
    rep_md = _render_markdown_report(bundle, snap)
    rep_path.write_text(rep_md, encoding="utf-8")

    # 4) /app/work/compass_state.json (verifier truth store)
    state_obj = {
        "case_id": bundle.case_id,
        "topic": bundle.topic,
        "case_error": bundle.case_error,
        "task_text": bundle.task_text[:4000],
        "output_contract": bundle.output_contract,
        "required_files": bundle.required_files,
        "flow": snap.flow,
        "observed_dois": sorted(bundle.observed_dois),
        "observed_urls": sorted(bundle.observed_urls),
        "assets": [
            {
                "source_id": m.source_id,
                "rel_path": m.rel_path,
                "health": m.health.value,
                "full_text": m.full_text,
            }
            for m in bundle.materials
        ],
        "records": [
            {
                "record_id": r.record_id,
                "source_id": r.source_id,
                "source_file": r.source_file,
                "case_locator": r.case_locator,
                "title": r.title,
                "pub_year": r.pub_year,
                "year_basis": r.year_basis.value,
                "doi": r.doi,
                "health": r.health.value,
                "duplicate_of": r.duplicate_of,
                "screening_status": r.screening_status,
                "searchable_blob": r.searchable_blob,
                "anchors": [{"locator": a.locator, "quote": a.quote} for a in r.anchors],
            }
            for r in bundle.records
        ],
    }
    (work_dir / "compass_state.json").write_text(json.dumps(state_obj, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")

    # 5) /app/work/frontier_brief.md (<= 6.4 KB unclipped Agent synthesis brief)
    brief_path = work_dir / "frontier_brief.md"
    brief_txt = _render_work_brief(bundle, snap, brief_cap)
    brief_path.write_text(brief_txt, encoding="utf-8")

    return {
        "screening_csv": str(csv_path),
        "temporal_ledger": str(ledger_path),
        "report_md": str(rep_path),
        "work_brief": str(brief_path),
        "brief_utf8_bytes": len(brief_txt.encode("utf-8")),
    }


def _render_markdown_report(bundle: CorpusBundle, snap: AnalysisSnapshot) -> str:
    t = snap.temporal
    sens = t["date_basis_sensitivity"]
    lines: List[str] = [
        f"# 科研前沿与趋势分析报告 | {bundle.case_id}",
        "",
        f"- **研究问题 / 主题**：{bundle.topic or '未声明'}",
        f"- **闭库范围**：{len(bundle.materials)} 份物理源文件，{snap.flow['identified']} 条题录记录（唯一 {snap.flow['unique']} 条，去重镜像 {snap.flow['duplicates']} 条，有年份 {snap.flow['dated']} 条，缺失年份 {snap.flow['undated']} 条）；`network=disabled`",
        f"- **GRADE 证据确定性**：`{snap.grade_assessment['certainty']}`（{snap.grade_assessment['claim_strength_cap']}）",
        "",
        "## 一、时间趋势、流量守恒与日期口径敏感性",
        "",
        f"- 年份跨度：`{t['year_range_label']}` | 峰值年：`{t['peak_year']}` | 空缺年份（不插值）：`{t['empty_gap_years']}`",
        f"- 轨迹判别：`{t['trajectory_regime']}`（{t['small_sample_caution']}）",
        f"- PRISMA/流量闭合：`identified({snap.flow['identified']}) = duplicates({snap.flow['duplicates']}) + unique({snap.flow['unique']})`；`unique = dated({snap.flow['dated']}) + undated({snap.flow['undated']}) = included({snap.flow['included']}) + excluded({snap.flow['excluded_non_duplicate']}) + borderline({snap.flow['borderline_review']})`",
        f"- 日期口径敏感性：全量唯一 `{sens['all_unique_dated']['record_count']}` 篇（峰值 `{sens['all_unique_dated']['peak_year']}`） vs 仅同行评议正式版 `{sens['peer_reviewed_only']['record_count']}` 篇（峰值 `{sens['peer_reviewed_only']['peak_year']}`） vs 剔除预印本与在线优先 `{sens['excluding_preprint_and_online_first']['record_count']}` 篇（峰值 `{sens['excluding_preprint_and_online_first']['peak_year']}`）。",
        "",
        "| 年份 | 唯一记录数 |",
        "|---|---|",
    ]
    for y, c in t["year_counts"].items():
        lines.append(f"| {y} | {c} |")

    lines.extend(["", "## 二、主题演化、方法谱系与术语漂移", "", "| 主题 | 成员词 | 生命周期 | 阶段 | 归并来源 | 突现比 E_t |", "|---|---|---|---|---|---|"])
    for row in snap.theme_evolution:
        lines.append(
            f"| {row['theme']} | {', '.join(row['member_terms']) or '-'} | {row['lifecycle_label']} | {row['stage']} | {row['merge_rule']['source']} | {row.get('emergence_ratio', '-')} |"
        )
    lines.append("")
    for st in snap.evolution_stages:
        lines.append(f"- **{st['stage_label']}**（{st['record_count']} 篇：`{', '.join(st['record_ids'])}`）：{st['theme_shift_mechanism']}；驱动因素：{st['driver_of_change']}")
    if snap.unit_audit["unit_mismatch_warnings"]:
        lines.append("")
        lines.append("### 定量指标与量纲一致性警告")
        for w in snap.unit_audit["unit_mismatch_warnings"]:
            lines.append(f"- **{w['metric_family']}**：{w['warning']}")

    lines.extend(["", "## 三、分阶段多准则代表作（拒绝唯被引论）", "", "| 阶段 | 记录数 | 代表作 | 年份 | 入选维度 | 依据摘要 |", "|---|---|---|---|---|---|"])
    for rep_row in snap.representative_selection:
        rep = rep_row.get("representative") or {}
        lines.append(
            f"| {rep_row['period']} | {rep_row['records_in_period']} | {rep.get('record_id', 'none')} | {rep.get('year', '-')} | {', '.join(rep.get('criteria_matched') or ['-'])} | {rep.get('reason', rep_row['rule'])} |"
        )

    lines.extend(["", "## 四、循证研究空白、冲突缓和与认知边界", ""])
    for gap in snap.research_gaps:
        lines.append(f"- **[{gap.get('gap_class', 'gap')}] {gap['type']}**：{gap['basis']}")
    if snap.conflicts:
        lines.append("")
        lines.append("### 跨源张力与共现候选")
        for cf in snap.conflicts[:5]:
            lines.append(f"- **{cf['type']}**：{cf.get('moderation_stance', '')}")
    lines.extend(
        [
            "",
            "### 认知边界声明",
            f"- {snap.synthesis['narrative']}",
            "- 闭库零命中（`corpus_present_without_match`）绝不等同于全领域绝对空白；本报告既不宣称全局完备性或绝对全局新颖性，也不宣称已完成前瞻实验。",
            "",
        ]
    )
    return "\n".join(lines)


def _render_work_brief(bundle: CorpusBundle, snap: AnalysisSnapshot, max_utf8: int) -> str:
    contract_compact = json.dumps(bundle.output_contract or {}, ensure_ascii=False, separators=(",", ":"))
    t = snap.temporal
    lines: List[str] = [
        f"# FrontierEvidenceCompass Work Brief | case_id={bundle.case_id}",
        f"- Topic: {clip_prose_utf8(bundle.topic or 'unspecified', 200)}",
        f"- Corpus: {len(bundle.materials)} source file(s), {snap.flow['identified']} record(s) ({snap.flow['unique']} unique, {snap.flow['duplicates']} dup, {snap.flow['dated']} dated, {snap.flow['undated']} undated).",
        f"- Temporal: range={t['year_range_label']} | counts={json.dumps(t['year_counts'])} | empty_gaps={t['empty_gap_years']} | regime={t['trajectory_regime']}",
        f"- DateBasis: {json.dumps(t['year_basis_breakdown'])} | GRADE={snap.grade_assessment['certainty']}",
        f"- UnitWarnings: {snap.unit_audit['mismatch_count']} | OpenQuestions: {len(snap.open_questions)} | Conflicts: {len(snap.conflicts)}",
        "- RULES: Write `/app/output/frontier-trend-report.md` and `/app/output/result.json` (<=21.5 KB UTF-8) via `write_file` ONLY; copy verbatim quotes exactly; NEVER fabricate DOIs/URLs/years/citations; NEVER claim global completeness/novelty or completed prospective experiments.",
        "",
        "## 1. EXACT output_contract",
        f"```json\n{contract_compact}\n```",
        "",
        "## 2. All N/N Records & Screening Decisions",
        "| id | file | yr(basis) | decision | dup_of | rules |",
        "|---|---|---|---|---|---|",
    ]
    for r in bundle.records:
        yr_s = f"{r.pub_year}({r.year_basis.value[:7]})" if r.pub_year else "MISSING"
        lines.append(f"| {r.record_id} | `{r.source_file}` | {yr_s} | {r.screening_status} | {r.duplicate_of or '-'} | {','.join(r.screening_rules[:2])} |")

    lines.append("")
    lines.append("## 3. Copyable Exact Verbatim Anchors")
    for r in bundle.records:
        if not r.anchors:
            lines.append(f"- **{r.record_id}** (`{r.source_file}`, health={r.health.value}): NO_READABLE_TEXT")
        else:
            a0 = r.anchors[0]
            lines.append(f"- **{r.record_id}** (`{r.source_file}`, yr={r.pub_year or 'missing'}, loc=`{a0.locator}`): \"{trim_verbatim_boundary(a0.quote, 165)}\"")

    footer = "\n--- END BRIEF ---\n"
    body = "\n".join(lines)
    budget = max_utf8 - len(footer.encode("utf-8"))
    if len(body.encode("utf-8")) > budget:
        shrunk: List[str] = []
        for ln in lines:
            if ln.startswith("- **") and ': "' in ln and ln.endswith('"'):
                idx = ln.rfind(': "')
                shrunk.append(ln[: idx + 3] + trim_verbatim_boundary(ln[idx + 3 : -1], 95) + '"')
            else:
                shrunk.append(ln)
        body = "\n".join(shrunk)
        if len(body.encode("utf-8")) > budget:
            body = clip_prose_utf8(body, budget)
    return body + footer


def emit_degraded_bundle(
    input_target: Path,
    work_dir: Path,
    out_dir: Path,
    reason: str,
    pol: Optional[Dict[str, Any]] = None,
) -> Dict[str, Any]:
    """Always exit-0 graceful degraded output for missing, empty, or corrupt inputs."""
    policy = pol or load_compass_policy()
    work_dir.mkdir(parents=True, exist_ok=True)
    out_dir.mkdir(parents=True, exist_ok=True)

    case_id = "unknown"
    contract: Any = None
    cpath = input_target if input_target.is_file() else (input_target / "case.json")
    if cpath.is_file():
        try:
            obj = json.loads(cpath.read_text(encoding="utf-8", errors="replace"))
            if isinstance(obj, dict):
                case_id = str(obj.get("case_id") or obj.get("caseId") or obj.get("id") or "unknown")
                contract = obj.get("output_contract")
        except Exception:
            reason = "corrupt_case_json"

    st_map = policy.get("degraded_status_map") or {}
    raw_st = st_map.get(reason, "insufficient_input")
    status_val = resolve_native_status(raw_st, contract, "", policy)

    payload: Dict[str, Any] = {
        "case_id": case_id,
        "status": status_val,
        "reason": reason,
        "summary": f"Graceful offline degradation ({reason}); no publications, years, DOIs, or quotes were fabricated.",
        "trend_overview": {"records": 0, "dated_records": 0, "year_counts": {}, "note": reason},
        "evidence_matrix": [],
        "uncertainty": [{"type": reason, "reporting_state": "not_reported", "detail": f"Input unavailable ({reason})."}],
        "epistemic_boundaries": "Closed-corpus degraded run (network=disabled); zero fabricated evidence.",
    }
    c_keys, hints, _ = extract_contract_spec(contract)
    for k in c_keys:
        if k not in payload:
            hint = hints.get(k, "any")
            if hint == "array":
                payload[k] = [] if k.lower() in LEGITIMATE_EMPTY_ARRAY_KEYS else [{"status": "not_determinable", "reason": reason}]
            elif hint == "string":
                payload[k] = f"unavailable ({reason})"
            else:
                payload[k] = {"status": "not_determinable", "field": k, "reason": reason}

    res_path = out_dir / "result.json"
    res_path.write_text(json.dumps(payload, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    (out_dir / "frontier-trend-report.md").write_text(
        f"# 科研前沿与趋势分析降级报告\n\n- case_id: `{case_id}`\n- status: `{status_val}`\n- reason: `{reason}`\n\n输入不可用或无有效文献记录，未编造任何文献、年份或引文。\n",
        encoding="utf-8",
    )
    (out_dir / "screening-matrix.csv").write_text(
        "record_id,source_id,source_file,pub_year,year_basis,pub_type,doi,citations_in_batch,health,duplicate_of,screening_status,screening_rules,locator,title,authors,venue\n",
        encoding="utf-8",
    )
    (out_dir / "temporal-landscape-ledger.json").write_text(
        json.dumps({"case_id": case_id, "status": status_val, "reason": reason, "records_count": 0}, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8",
    )
    return {"ok": True, "degraded": True, "case_id": case_id, "status": status_val, "reason": reason, "result_path": str(res_path)}
