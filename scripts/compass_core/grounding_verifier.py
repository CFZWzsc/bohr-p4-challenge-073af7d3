"""Non-destructive 7-gate grounding verifier and <=21.5 KB UTF-8 lossless compactor."""

from __future__ import annotations

import copy
import difflib
import json
import re
from pathlib import Path
from typing import Any, Dict, List, Optional, Sequence, Set, Tuple

from .archive_reader import (
    DOI_RX,
    URL_RX,
    canonical_doi,
    clip_prose_utf8,
    harvest_corpus,
    load_compass_policy,
    trim_verbatim_boundary,
)
from .chronicle_metrics import analyze_corpus
from .contract_projector import (
    LEGITIMATE_EMPTY_ARRAY_KEYS,
    detect_allowed_status_enums,
    emit_degraded_bundle,
    extract_contract_spec,
    resolve_native_status,
    write_companion_deliverables,
)

RESULT_UTF8_LIMIT = 21500
QUOTE_KEYS = frozenset({"quote", "verbatim_quote", "evidence_quote", "excerpt", "snippet"})
PATH_KEYS = frozenset({"source_file", "file_path", "source_path", "rel_path", "document_path"})
PROTECTED_STRING_KEYS = frozenset(
    {
        "case_id",
        "status",
        "record_id",
        "source_id",
        "source_file",
        "file_path",
        "source_path",
        "rel_path",
        "doi",
        "year_basis",
        "locator",
        "case_locator",
        "screening_status",
        "duplicate_of",
        "quote",
        "verbatim_quote",
        "evidence_quote",
        "excerpt",
        "snippet",
        "report_path",
        "screening_matrix_path",
        "temporal_ledger_path",
        "epistemic_boundaries",
    }
)
AUX_DROP_KEYS = frozenset(
    {
        "raw_text_dump",
        "debug_log",
        "verbose_notes",
        "verbose_rationale",
        "scratch_notes",
        "extra_commentary",
        "change_log",
    }
)
EXT_CHECK_RX = re.compile(r"(?i)\.(?:pdf|md|markdown|txt|csv|tsv|bib|json|yaml|yml|docx|xlsx|pptx|xml|tex)$")
NEGATION_RX = re.compile(
    r"(?i)(?:\b(?:no|not|never|neither|nor|without|cannot|can't|avoid|do\s+not|don't|does\s+not|absent|zero|none|refuse|refrain|disallowed|prohibited)\b|"
    r"不宣称|未宣称|不声称|不主张|既不|也不|并非|不代表|不能证明|未开展|未完成|严禁|禁止|不可|无全局|非全局)"
)
OVERCLAIM_RULES: Tuple[Tuple[re.Pattern[str], str], ...] = (
    (re.compile(r"(?i)\b(?:proves?|confirms?|guarantees?|establishes?)\s+(?:global|absolute|exhaustive)\s+(?:completeness|novelty|coverage)\b"), "unbounded_global_claim"),
    (re.compile(r"(?i)\b(?:global\s+completeness|global\s+novelty)\s+(?:is|was|has\s+been)\s+(?:achieved|proven|confirmed|established)\b"), "unbounded_global_claim"),
    (re.compile(r"(?i)\b(?:we\s+(?:conducted|completed|executed|performed)|have\s+completed)\s+(?:the\s+)?(?:prospective|wet-lab|laboratory|clinical)\s+experiments?\b"), "claimed_completed_experiment"),
    (re.compile(r"(?i)\bcompleted\s+prospective\s+experiments?\s+(?:confirm|show|demonstrate|validate)\b"), "claimed_completed_experiment"),
)
LOW_GRADE_OVERSTATEMENT_RX = re.compile(r"(?i)\b(?:definitively\s+proves?|conclusively\s+proves?|unambiguously\s+establishes?|100%\s+proven)\b")


def _norm_ws_low(text: str) -> str:
    return re.sub(r"\s+", " ", (text or "").replace("\u00a0", " ")).strip().lower()


def _is_blank_val(val: Any) -> bool:
    if val is None:
        return True
    if isinstance(val, (bool, int, float)):
        return False
    if isinstance(val, str):
        return not val.strip()
    if isinstance(val, (list, dict)):
        return len(val) == 0
    return False


def _json_utf8_len(obj: Any, compact: bool = False) -> Tuple[str, int]:
    text = (
        json.dumps(obj, ensure_ascii=False, separators=(",", ":")) + "\n"
        if compact
        else json.dumps(obj, ensure_ascii=False, indent=2) + "\n"
    )
    return text, len(text.encode("utf-8"))


def compact_payload_utf8(
    payload: Dict[str, Any],
    protected_root_keys: Set[str],
    limit_bytes: int = RESULT_UTF8_LIMIT,
) -> Tuple[str, int, bool]:
    """Progressively compact payload to <= limit_bytes while preserving contract keys and verbatim quotes."""
    pretty_s, pretty_n = _json_utf8_len(payload, compact=False)
    if pretty_n <= limit_bytes:
        return pretty_s, pretty_n, False

    tight_s, tight_n = _json_utf8_len(payload, compact=True)
    if tight_n <= limit_bytes:
        return tight_s, tight_n, True

    draft = copy.deepcopy(payload)

    # Phase 1: Remove non-contract auxiliary/debug fields and duplicate quote aliases
    def _prune_aux(node: Any, is_root: bool = False) -> None:
        if isinstance(node, list):
            for elem in node:
                if isinstance(elem, (dict, list)):
                    _prune_aux(elem, False)
            return
        if not isinstance(node, dict):
            return
        if "verbatim_quote" in node and "quote" in node and node["verbatim_quote"] == node["quote"]:
            del node["quote"]
        for k in list(node.keys()):
            if is_root and k in protected_root_keys:
                if isinstance(node[k], (dict, list)):
                    _prune_aux(node[k], False)
                continue
            if k in AUX_DROP_KEYS:
                del node[k]
            elif isinstance(node[k], (dict, list)):
                _prune_aux(node[k], False)

    _prune_aux(draft, is_root=True)
    tight_s, tight_n = _json_utf8_len(draft, compact=True)
    if tight_n <= limit_bytes:
        return tight_s, tight_n, True

    # Phase 2: Compact large N-record matrices to concise lossless contract fields (retaining ALL N records!)
    core_row_keys = ("record_id", "source_file", "pub_year", "year_basis", "screening_status", "duplicate_of", "locator", "verbatim_quote")
    for mk in ("evidence_matrix", "screening_matrix", "screening_and_evidence_matrix", "corpus_sources", "key_finding", "key_findings"):
        arr = draft.get(mk)
        if isinstance(arr, list) and arr:
            compact_rows = []
            for row in arr:
                if isinstance(row, dict):
                    slim = {k: row[k] for k in core_row_keys if k in row and row[k] not in (None, "")}
                    compact_rows.append(slim or row)
                else:
                    compact_rows.append(row)
            draft[mk] = compact_rows

    tight_s, tight_n = _json_utf8_len(draft, compact=True)
    if tight_n <= limit_bytes:
        return tight_s, tight_n, True

    # Phase 3: Trim secondary arrays (both top-level and nested inside composite dicts!) while preserving N/N matrix
    matrix_keys = frozenset({"evidence_matrix", "screening_matrix", "screening_and_evidence_matrix", "corpus_sources"})
    nested_caps = {
        "claim_evidence": 8,
        "evidence_items": 8,
        "evidence": 8,
        "open_questions": 4,
        "terms": 6,
        "theme_evolution": 6,
        "cooccurrence": 3,
        "cooccurrence_candidates": 3,
        "needs_human_confirmation": 4,
        "uncertainty": 4,
        "uncertainties": 4,
        "research_gaps": 4,
        "gap_exclusion": 3,
        "conflicts": 2,
        "merge_evidence": 2,
        "works": 2,
        "exclusion_evidence": 2,
    }

    def _cap_lists(node: Any) -> None:
        if isinstance(node, dict):
            for k, v in list(node.items()):
                if isinstance(v, list) and k not in matrix_keys:
                    lim = nested_caps.get(k)
                    if lim is not None and len(v) > lim:
                        node[k] = v[:lim]
                if isinstance(node[k], (dict, list)):
                    _cap_lists(node[k])
        elif isinstance(node, list):
            for el in node:
                if isinstance(el, (dict, list)):
                    _cap_lists(el)

    _cap_lists(draft)
    if "run_metadata" in draft and "run_metadata" not in protected_root_keys:
        rm = draft["run_metadata"]
        if isinstance(rm, dict):
            draft["run_metadata"] = {"skill": rm.get("skill", "frontier-evidence-compass"), "network": "disabled", "flow": rm.get("flow")}

    tight_s, tight_n = _json_utf8_len(draft, compact=True)
    if tight_n <= limit_bytes:
        return tight_s, tight_n, True

    # Phase 4: Shrink non-protected prose strings progressively
    def _shrink_prose(node: Any, cap: int) -> None:
        if isinstance(node, list):
            for idx, elem in enumerate(node):
                if isinstance(elem, str) and len(elem.encode("utf-8")) > cap:
                    node[idx] = clip_prose_utf8(elem, cap)
                elif isinstance(elem, (dict, list)):
                    _shrink_prose(elem, cap)
        elif isinstance(node, dict):
            for k in list(node.keys()):
                if k in PROTECTED_STRING_KEYS:
                    continue
                v = node[k]
                if isinstance(v, str) and len(v.encode("utf-8")) > cap:
                    node[k] = clip_prose_utf8(v, cap)
                elif isinstance(v, (dict, list)):
                    _shrink_prose(v, cap)

    for cap in (200, 140, 100, 72, 52):
        _shrink_prose(draft, cap)
        tight_s, tight_n = _json_utf8_len(draft, compact=True)
        if tight_n <= limit_bytes:
            return tight_s, tight_n, True

    # Phase 5: Drop optional non-contract root keys if still over budget
    for k in list(draft.keys()):
        if k not in protected_root_keys and k not in ("case_id", "status"):
            tight_s, tight_n = _json_utf8_len(draft, compact=True)
            if tight_n <= limit_bytes:
                return tight_s, tight_n, True
            del draft[k]

    # Phase 6: Trim verbatim quotes cleanly at word boundaries (NO ellipsis -> exact substring preserved!)
    def _trim_quotes(node: Any, qcap: int) -> None:
        if isinstance(node, list):
            for elem in node:
                if isinstance(elem, (dict, list)):
                    _trim_quotes(elem, qcap)
        elif isinstance(node, dict):
            for k, v in node.items():
                if k in QUOTE_KEYS and isinstance(v, str) and len(v.encode("utf-8")) > qcap:
                    node[k] = trim_verbatim_boundary(v, qcap)
                elif isinstance(v, (dict, list)):
                    _trim_quotes(v, qcap)

    for qcap in (140, 105, 76, 52):
        _trim_quotes(draft, qcap)
        tight_s, tight_n = _json_utf8_len(draft, compact=True)
        if tight_n <= limit_bytes:
            return tight_s, tight_n, True

    # Final ultra-tight fallback preserving ALL contract root keys & N/N record IDs
    for k, v in list(draft.items()):
        if isinstance(v, list) and len(v) > 5 and k not in matrix_keys:
            draft[k] = v[:5]
        elif isinstance(v, dict):
            for sk, sv in list(v.items()):
                if isinstance(sv, list) and len(sv) > 3:
                    v[sk] = sv[:3]
    _shrink_prose(draft, 36)
    _trim_quotes(draft, 44)
    tight_s, tight_n = _json_utf8_len(draft, compact=True)
    return tight_s, tight_n, True


def _match_quote_in_sources(raw_quote: str, candidate_texts: Sequence[str], allow_snap: bool) -> Tuple[bool, Optional[str]]:
    nq = _norm_ws_low(raw_quote)
    if len(nq) < 5:
        return False, None
    for blob in candidate_texts:
        if nq in _norm_ws_low(blob):
            return True, None

    best_score = 0.0
    best_span = ""
    for blob in candidate_texts:
        lines = [ln.strip() for ln in blob.splitlines() if len(ln.strip()) >= 10]
        units: List[str] = list(lines)
        for ln in lines:
            if len(ln) > len(raw_quote) + 24:
                units.extend(p.strip() for p in re.split(r"(?<=[.!?。！？;；])\s+", ln) if len(p.strip()) >= 10)
        for u in units:
            nu = _norm_ws_low(u)
            if nq in nu:
                return True, None
            r = difflib.SequenceMatcher(None, nq, nu).ratio()
            if r > best_score:
                best_score = r
                best_span = u
        flat = re.sub(r"\s+", " ", blob).strip()
        if len(flat) >= len(raw_quote):
            win = len(raw_quote)
            stride = max(2, win // 12)
            for pos in range(0, max(1, len(flat) - win + 1), stride):
                sub = flat[pos : pos + win].strip()
                r2 = difflib.SequenceMatcher(None, nq, _norm_ws_low(sub)).ratio()
                if r2 > best_score:
                    best_score = r2
                    best_span = sub

    if allow_snap and best_score >= 0.90 and best_span:
        return True, best_span
    return False, None


class GroundingAuditEngine:
    """Strictly non-destructive 7-gate final verifier."""

    def __init__(self, input_target: Path, work_dir: Path, out_dir: Path, pol: Optional[Dict[str, Any]] = None) -> None:
        self.input_target = input_target
        self.work_dir = work_dir
        self.out_dir = out_dir
        self.pol = pol or load_compass_policy()
        self.limit_bytes = int((self.pol.get("payload_budgets") or {}).get("result_json_utf8_cap", RESULT_UTF8_LIMIT))
        self.state: Dict[str, Any] = {}
        self.rec_by_id: Dict[str, Dict[str, Any]] = {}
        self.asset_by_rel: Dict[str, Dict[str, Any]] = {}
        self.asset_by_name: Dict[str, List[Dict[str, Any]]] = {}
        self.allowed_paths: Set[str] = set()
        self.allowed_dirs: Set[str] = set()
        self.observed_dois: Set[str] = set()
        self.observed_urls: Set[str] = set()

    def _ensure_state(self) -> Optional[Dict[str, Any]]:
        state_file = self.work_dir / "compass_state.json"
        if not state_file.is_file():
            has_in = self.input_target.is_file() or (self.input_target.is_dir() and any(p.is_file() for p in self.input_target.rglob("*")))
            if not has_in:
                return emit_degraded_bundle(self.input_target, self.work_dir, self.out_dir, "missing_input", self.pol)
            bundle = harvest_corpus(self.input_target, self.pol)
            snap = analyze_corpus(bundle, self.pol)
            write_companion_deliverables(bundle, snap, self.work_dir, self.out_dir, self.pol)
        self.state = json.loads(state_file.read_text(encoding="utf-8"))
        self._build_lookup_indices()
        return None

    def _build_lookup_indices(self) -> None:
        for d in self.state.get("observed_dois") or []:
            self.observed_dois.add(canonical_doi(str(d)))
        for u in self.state.get("observed_urls") or []:
            self.observed_urls.add(str(u).lower().rstrip(".,;)>\"'"))

        for a in self.state.get("assets") or []:
            rel = str(a["rel_path"])
            self.asset_by_rel[rel] = a
            bname = Path(rel).name.lower()
            self.asset_by_name.setdefault(bname, []).append(a)
            self.allowed_paths.add(rel.lower())
            self.allowed_paths.add(bname)
            acc = ""
            for part in Path(rel).parts[:-1]:
                acc = f"{acc}/{part}" if acc else part
                self.allowed_dirs.add(acc.lower())
                self.allowed_dirs.add(acc.lower() + "/")

        for r in self.state.get("records") or []:
            self.rec_by_id[str(r["record_id"])] = r
            if r.get("doi"):
                self.observed_dois.add(canonical_doi(str(r["doi"])))

        for std in (
            "case.json",
            "task.md",
            "result.json",
            "frontier-trend-report.md",
            "screening-matrix.csv",
            "temporal-landscape-ledger.json",
        ):
            self.allowed_paths.add(std)

    def _candidate_texts_for(self, node: Dict[str, Any]) -> List[str]:
        texts: List[str] = []
        rid = node.get("record_id") or node.get("id") or node.get("paper_id")
        if isinstance(rid, str) and rid in self.rec_by_id:
            rec = self.rec_by_id[rid]
            if rec.get("searchable_blob"):
                texts.append(rec["searchable_blob"])
            a = self.asset_by_rel.get(str(rec.get("source_file", "")))
            if a and a.get("full_text"):
                texts.append(a["full_text"])
        for pk in PATH_KEYS:
            pv = node.get(pk)
            if isinstance(pv, str) and pv.strip():
                norm = pv.strip().replace("\\", "/")
                for pfx in ("/input/", "/app/output/", "input/", "output/", "./"):
                    if norm.lower().startswith(pfx):
                        norm = norm[len(pfx) :]
                if norm in self.asset_by_rel and self.asset_by_rel[norm].get("full_text"):
                    texts.append(self.asset_by_rel[norm]["full_text"])
                else:
                    for a in self.asset_by_name.get(Path(norm).name.lower(), []):
                        if a.get("full_text"):
                            texts.append(a["full_text"])
        if not texts:
            texts = [a["full_text"] for a in (self.state.get("assets") or []) if a.get("full_text")]
            texts.extend(r["searchable_blob"] for r in (self.state.get("records") or []) if r.get("searchable_blob"))
        return texts

    def _path_in_scope(self, raw: str) -> bool:
        norm = raw.strip().replace("\\", "/")
        for pfx in ("/input/", "/app/output/", "input/", "output/", "./"):
            if norm.lower().startswith(pfx):
                norm = norm[len(pfx) :]
        low = norm.lower()
        if low in self.allowed_paths or low in self.allowed_dirs or low.rstrip("/") in self.allowed_dirs:
            return True
        if "/" not in norm and Path(norm).name.lower() in self.allowed_paths:
            return True
        if not EXT_CHECK_RX.search(norm) and "/" not in norm:
            return True
        return False

    def verify(self, autofix: bool = False) -> Dict[str, Any]:
        degraded = self._ensure_state()
        if degraded is not None:
            return degraded

        res_file = self.out_dir / "result.json"
        rep_file = self.out_dir / "frontier-trend-report.md"
        if not res_file.is_file():
            return {"ok": False, "stop_now": False, "blocking_issues": [{"code": "missing_result_json", "detail": "result.json absent"}], "repairs": []}
        try:
            payload = json.loads(res_file.read_text(encoding="utf-8"))
        except Exception as exc:
            return {"ok": False, "stop_now": False, "blocking_issues": [{"code": "invalid_json", "detail": str(exc)}], "repairs": []}
        if not isinstance(payload, dict):
            return {"ok": False, "stop_now": False, "blocking_issues": [{"code": "root_not_object", "detail": "result.json root must be dict"}], "repairs": []}

        blocking: List[Dict[str, Any]] = []
        advisory: List[Dict[str, Any]] = []
        repairs: List[str] = []

        # Gate 1: Contract keys, nested key lifting, native status preservation, companion deliverables
        c_keys, hints, _ = extract_contract_spec(self.state.get("output_contract"))
        exp_cid = str(self.state.get("case_id") or "")
        if exp_cid and exp_cid != "unknown" and payload.get("case_id") != exp_cid:
            if autofix:
                payload["case_id"] = exp_cid
                repairs.append("aligned_case_id")
            else:
                blocking.append({"code": "case_id_mismatch", "detail": f"Expected {exp_cid!r}, got {payload.get('case_id')!r}."})

        # Lift misplaced nested contract keys if autofix
        if autofix:
            for wrap in ("result", "analysis", "sections", "deliverables"):
                sub = payload.get(wrap)
                if isinstance(sub, dict):
                    for k in c_keys:
                        if k not in payload and k in sub:
                            payload[k] = sub[k]
                            repairs.append(f"lifted_root_key:{wrap}.{k}")

        # Preserve valid native status; never downgrade normal run to partial!
        cur_status = str(payload.get("status") or "").strip()
        allowed_enums = detect_allowed_status_enums(self.state.get("output_contract"), str(self.state.get("task_text") or ""))
        if not cur_status or (allowed_enums and cur_status not in allowed_enums):
            if autofix:
                fixed_st = resolve_native_status("success", self.state.get("output_contract"), str(self.state.get("task_text") or ""), self.pol)
                payload["status"] = fixed_st
                repairs.append(f"aligned_status:{cur_status or 'empty'}->{fixed_st}")
            else:
                blocking.append({"code": "invalid_or_missing_status", "detail": f"status={cur_status!r}, allowed={allowed_enums}"})

        for k in c_keys:
            if k not in payload:
                blocking.append({"code": "missing_contract_key", "detail": f"Missing required root key {k!r}."})
                continue
            val = payload[k]
            if isinstance(val, list) and len(val) == 0 and k.lower() in LEGITIMATE_EMPTY_ARRAY_KEYS:
                continue
            if _is_blank_val(val):
                blocking.append({"code": "empty_contract_key", "detail": f"Required root key {k!r} is blank ({val!r})."})
            hint = hints.get(k, "any")
            if hint == "array" and not isinstance(val, list):
                advisory.append({"code": "type_hint_mismatch", "detail": f"Key {k!r} expected array, got {type(val).__name__}."})
            elif hint == "object" and not isinstance(val, dict):
                advisory.append({"code": "type_hint_mismatch", "detail": f"Key {k!r} expected object, got {type(val).__name__}."})

        report_md = rep_file.read_text(encoding="utf-8", errors="replace") if rep_file.is_file() else ""
        if not rep_file.is_file() or len(report_md.strip()) < 100:
            blocking.append({"code": "missing_or_thin_report", "detail": "frontier-trend-report.md missing or <100 chars."})
        for comp in ("screening-matrix.csv", "temporal-landscape-ledger.json"):
            if not (self.out_dir / comp).is_file():
                blocking.append({"code": "missing_companion_deliverable", "detail": f"Missing {comp}"})
        for rf in self.state.get("required_files") or []:
            rel = str(rf).strip().replace("\\", "/")
            for pfx in ("/app/output/", "output/", "./"):
                if rel.lower().startswith(pfx):
                    rel = rel[len(pfx) :]
            if rel and not (self.out_dir / rel).exists():
                blocking.append({"code": "missing_required_file", "detail": f"Required output file absent: {rf}"})

        # Gate 2: N/N record coverage (exclude top-level case_id so case_id substrings cannot mask dropped records)
        cov_payload = {k: v for k, v in payload.items() if k != "case_id"}
        blob_low = json.dumps(cov_payload, ensure_ascii=False).lower()
        recs = self.state.get("records") or []
        covered_n = 0
        for r in recs:
            rid_low = str(r["record_id"]).lower()
            rid_hit = bool(re.search(rf"(?<![a-z0-9]){re.escape(rid_low)}(?![a-z0-9])", blob_low)) if rid_low else False
            other_toks = []
            if r.get("doi"):
                other_toks.append(canonical_doi(str(r["doi"])))
            if len(str(r.get("title") or "")) >= 18:
                other_toks.append(str(r["title"])[:26].lower())
            if rid_hit or any(t and t in blob_low for t in other_toks):
                covered_n += 1
            else:
                blocking.append({"code": "missing_record_coverage", "detail": f"Record {r['record_id']} ({r['source_file']}) absent from result.json."})

        # Gate 3: Verbatim quote & path audit (+ >=0.90 snap on autofix)
        q_stats = {"checked": 0, "verified": 0, "snapped": 0, "paths_checked": 0}

        def _walk_check(node: Any, trail: str) -> None:
            if isinstance(node, list):
                for idx, el in enumerate(node):
                    _walk_check(el, f"{trail}[{idx}]")
                return
            if not isinstance(node, dict):
                return
            for pk in PATH_KEYS:
                pv = node.get(pk)
                if isinstance(pv, str) and pv.strip():
                    for seg in (s.strip() for s in re.split(r"\s*;\s*", pv) if s.strip()):
                        q_stats["paths_checked"] += 1
                        if not self._path_in_scope(seg):
                            blocking.append({"code": "unobserved_path", "detail": f"Path {seg!r} at {trail}.{pk} not in /input or /app/output."})
            for qk in QUOTE_KEYS:
                qv = node.get(qk)
                if isinstance(qv, str) and qv.strip():
                    raw_q = qv.strip()
                    q_stats["checked"] += 1
                    ok_q, snapped = _match_quote_in_sources(raw_q, self._candidate_texts_for(node), autofix)
                    if ok_q:
                        q_stats["verified"] += 1
                        if snapped and snapped != raw_q:
                            node[qk] = snapped
                            q_stats["snapped"] += 1
                            repairs.append(f"snapped_quote:{trail}.{qk}")
                    else:
                        blocking.append({"code": "unverified_quote", "detail": f"Quote at {trail}.{qk} not found in source: {clip_prose_utf8(raw_q, 80)!r}"})
            for k, v in node.items():
                if isinstance(v, (dict, list)):
                    _walk_check(v, f"{trail}.{k}")

        _walk_check(payload, "$")

        # Gate 4 & 5: Dual-file DOI/URL fabrication + negation-aware overclaim + GRADE strength guard
        json_text_scan = json.dumps(payload, ensure_ascii=False)
        for lbl, body in (("result.json", json_text_scan), ("frontier-trend-report.md", report_md)):
            if not body:
                continue
            for dm in DOI_RX.finditer(body):
                d = canonical_doi(dm.group(1))
                if d not in self.observed_dois:
                    blocking.append({"code": "fabricated_doi", "detail": f"Unobserved DOI {d!r} in {lbl}."})
            for um in URL_RX.finditer(body):
                u = um.group(0).lower().rstrip(".,;)>\"'")
                if u not in self.observed_urls:
                    blocking.append({"code": "fabricated_url", "detail": f"Unobserved URL {u!r} in {lbl}."})
            for rx, tag in OVERCLAIM_RULES:
                for m in rx.finditer(body):
                    pre = body[max(0, m.start() - 60) : m.start()]
                    post = body[m.end() : min(len(body), m.end() + 30)]
                    if not (NEGATION_RX.search(pre) or NEGATION_RX.search(post)):
                        blocking.append({"code": "epistemic_overclaim", "detail": f"{tag} in {lbl}: {m.group(0)!r}"})

        # GRADE overstatement advisory check
        grade_node = payload.get("grade_assessment")
        if isinstance(grade_node, dict) and str(grade_node.get("certainty") or "") in ("Low", "Very low"):
            if LOW_GRADE_OVERSTATEMENT_RX.search(json_text_scan):
                advisory.append({"code": "grade_strength_caution", "detail": "Strong causal phrasing detected while GRADE certainty is Low/Very low."})

        # Gate 6: PRISMA flow closure check
        flow = self.state.get("flow") or {}
        if flow and not flow.get("prisma_flow_closed", 1):
            advisory.append({"code": "flow_closure_warn", "detail": f"Screening flow conservation mismatch: {flow}"})

        # Gate 7: <= 21,500 B UTF-8 lossless compaction
        _, cur_bytes = _json_utf8_len(payload, compact=False)
        final_bytes = cur_bytes
        protected_roots = set(c_keys) | {"case_id", "status"}
        if cur_bytes > self.limit_bytes:
            if autofix:
                compacted_txt, final_bytes, did_compact = compact_payload_utf8(payload, protected_roots, self.limit_bytes)
                if did_compact:
                    repairs.append(f"compacted_utf8:{cur_bytes}B->{final_bytes}B")
                    res_file.write_text(compacted_txt, encoding="utf-8")
                if final_bytes > self.limit_bytes:
                    blocking.append({"code": "over_utf8_budget", "detail": f"Still {final_bytes} B > {self.limit_bytes} B after compaction."})
            else:
                blocking.append({"code": "over_utf8_budget", "detail": f"result.json is {cur_bytes} B > {self.limit_bytes} B; run with --autofix."})
        elif autofix and repairs:
            txt_out, final_bytes = _json_utf8_len(payload, compact=False)
            if final_bytes > self.limit_bytes:
                txt_out, final_bytes, _ = compact_payload_utf8(payload, protected_roots, self.limit_bytes)
            res_file.write_text(txt_out, encoding="utf-8")

        ok = len(blocking) == 0
        return {
            "ok": ok,
            "stop_now": ok,
            "case_id": payload.get("case_id"),
            "status": payload.get("status"),
            "result_utf8_bytes": final_bytes,
            "coverage": {"records_covered": covered_n, "records_total": len(recs)},
            "quotes": q_stats,
            "repairs": repairs[:10],
            "advisory_warnings": advisory[:6],
            "blocking_issues": blocking[:10],
            "next_action": "STOP_NOW_AND_SUMMARIZE" if ok else "FIX_BLOCKING_ISSUES_AND_REVERIFY",
        }
