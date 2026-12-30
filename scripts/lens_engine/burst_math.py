"""Temporal burst detection, concept evolution, grounding, and gap analysis."""

from __future__ import annotations

import math
import re
from collections import Counter, defaultdict
from itertools import combinations
from typing import Any

from .ingest import CorpusBundle, DocItem

TOKEN_RE = re.compile(r"[a-z][a-z0-9\-]{2,}|[\u4e00-\u9fff]{2,}")
CORE_STOPWORDS = {
    "and", "the", "for", "with", "from", "that", "this", "into", "onto", "upon",
    "over", "under", "also", "such", "more", "less", "than", "then", "when",
    "where", "which", "while", "author", "authors", "basis", "table", "figure",
    "year", "years", "doi", "url", "title", "abstract", "journal", "volume",
    "issue", "pages", "page", "note", "notes", "record", "records", "study",
    "studies", "paper", "papers", "method", "methods", "result", "results",
    "data", "file", "source", "sources", "report", "date", "http", "https",
    "www", "org", "com", "edu", "etal", "status", "type", "venue", "preprint",
    "published", "summary", "review", "research", "case", "cases", "evidence",
    "not", "are", "was", "were", "has", "have", "had", "been", "being", "but",
    "can", "could", "may", "might", "will", "would", "shall", "should", "its",
    "their", "they", "them", "these", "those", "our", "out", "all", "any",
    "both", "each", "few", "most", "other", "some", "own", "same", "only",
    "very", "just", "now", "here", "there", "how", "why", "who", "what",
}


def kleinberg_two_state(series: list[tuple[int, int]], scale: float = 2.0, gamma: float = 1.0) -> list[dict[str, Any]]:
    """Run 2-state dynamic-programming Kleinberg-style burst detection on yearly counts."""
    if len(series) < 2:
        return []
    total = sum(c for _, c in series)
    n_bins = len(series)
    if total <= 0:
        return []
    base_p = max(1e-6, min(0.95, total / float(n_bins * max(1, total))))
    # Compare each bin against corpus-average intensity with Poisson log-likelihood
    lam0 = max(1e-4, total / float(n_bins))
    lam1 = lam0 * max(1.2, scale)

    def emit_cost(count: int, lam: float) -> float:
        return lam - count * math.log(lam) + math.lgamma(count + 1)

    dp: list[tuple[float, float]] = []
    back: list[tuple[int, int]] = []
    for idx, (_, cnt) in enumerate(series):
        c0 = emit_cost(cnt, lam0)
        c1 = emit_cost(cnt, lam1)
        if idx == 0:
            dp.append((c0, c1 + gamma))
            back.append((0, 0))
            continue
        prev0, prev1 = dp[-1]
        best0_from = 0 if prev0 <= prev1 else 1
        best0 = min(prev0, prev1) + c0
        cand1_stay = prev1 + c1
        cand1_enter = prev0 + gamma + c1
        best1_from = 1 if cand1_stay <= cand1_enter else 0
        best1 = min(cand1_stay, cand1_enter)
        dp.append((best0, best1))
        back.append((best0_from, best1_from))

    final0, final1 = dp[-1]
    state = 1 if final1 < final0 else 0
    states = [state]
    for i in range(len(series) - 1, 0, -1):
        state = back[i][state]
        states.append(state)
    states.reverse()

    bursts: list[dict[str, Any]] = []
    start: int | None = None
    for i, st in enumerate(states):
        if st == 1 and start is None:
            start = i
        elif st == 0 and start is not None:
            seg = series[start:i]
            s_yr, _ = seg[0]
            e_yr, _ = seg[-1]
            rec_sum = sum(c for _, c in seg)
            mean_r = rec_sum / float(len(seg))
            bursts.append({
                "start_year": s_yr,
                "end_year": e_yr,
                "records": rec_sum,
                "mean_rate": round(mean_r, 3),
                "baseline_rate": round(lam0, 3),
                "intensity_ratio": round(mean_r / lam0, 3),
                "base_prob": round(base_p, 4),
            })
            start = None
    if start is not None:
        seg = series[start:]
        s_yr, _ = seg[0]
        e_yr, _ = seg[-1]
        rec_sum = sum(c for _, c in seg)
        mean_r = rec_sum / float(len(seg))
        bursts.append({
            "start_year": s_yr,
            "end_year": e_yr,
            "records": rec_sum,
            "mean_rate": round(mean_r, 3),
            "baseline_rate": round(lam0, 3),
            "intensity_ratio": round(mean_r / lam0, 3),
            "base_prob": round(base_p, 4),
        })
    return bursts


def _build_periods(years: list[int], spec: list[str]) -> list[tuple[str, int, int]]:
    parsed: list[tuple[str, int, int]] = []
    for raw in spec:
        m = re.match(r"^\s*(19\d{2}|20[0-3]\d)\s*[-–]\s*(19\d{2}|20[0-3]\d)\s*$", raw)
        if m:
            y0, y1 = int(m.group(1)), int(m.group(2))
            if y0 <= y1:
                parsed.append((f"{y0}-{y1}", y0, y1))
    if parsed:
        return parsed
    if not years:
        return []
    lo, hi = min(years), max(years)
    span = hi - lo + 1
    if span <= 2:
        return [(f"{lo}-{hi}", lo, hi)]
    cut1 = lo + span // 3
    cut2 = lo + (2 * span) // 3
    windows = [(f"{lo}-{cut1 - 1}", lo, cut1 - 1), (f"{cut1}-{cut2 - 1}", cut1, cut2 - 1), (f"{cut2}-{hi}", cut2, hi)]
    return [(lbl, a, b) for lbl, a, b in windows if a <= b]


def _extract_quote(text: str, terms: list[str], limit: int = 200) -> str:
    clean = re.sub(r"\s+", " ", text).strip()
    if not clean:
        return ""
    sentences = re.split(r"(?<=[.!?。！？])\s+", clean)
    for term in terms:
        tl = term.lower()
        for sent in sentences:
            if tl in sent.lower():
                return sent[:limit].strip()
    return clean[:limit].strip()


def _match_concepts(
    kept: list[DocItem],
    concept_rules: dict[str, list[str]],
    lexicon: dict[str, Any],
    max_concepts: int,
) -> tuple[dict[str, list[DocItem]], dict[str, list[str]], list[str]]:
    rules: dict[str, list[str]] = {}
    aliases_applied: list[str] = []
    for k, vals in concept_rules.items():
        clean_k = k.strip().lower()
        if clean_k:
            rules[clean_k] = sorted({v.strip().lower() for v in vals if v.strip()} | {clean_k})
            aliases_applied.append(f"{clean_k}<-{len(rules[clean_k])} aliases")

    if not rules:
        defaults = lexicon.get("default_aliases", {})
        for k, vals in defaults.items():
            hits = [d for d in kept if any(a in d.combined_text().lower() for a in [k, *vals])]
            if hits:
                rules[k] = [k, *[str(v).lower() for v in vals]]
                aliases_applied.append(f"{k}<-default({len(hits)})")

    if len(rules) < 4:
        stops = CORE_STOPWORDS | {s.lower() for s in lexicon.get("stopwords", [])}
        df: Counter[str] = Counter()
        for d in kept:
            raw_toks = TOKEN_RE.findall(d.combined_text().lower())
            toks = {
                t.strip("-")
                for t in raw_toks
                if len(t.strip("-")) >= 4
                and not t.strip("-").isdigit()
                and t.strip("-") not in stops
                and not re.match(r"^(?:doi|http|www|10\.)", t)
            }
            df.update(toks)
        for term, cnt in df.most_common(40):
            if len(rules) >= max_concepts:
                break
            if cnt >= 2 and term not in rules:
                rules[term] = [term]

    concept_docs: dict[str, list[DocItem]] = {}
    for cname, pats in list(rules.items())[:max_concepts]:
        matched = [
            d for d in kept
            if any(p in d.combined_text().lower() or p in d.tags for p in pats)
        ]
        if matched:
            concept_docs[cname] = matched
    return concept_docs, rules, aliases_applied


def _classify_lifecycle(years: list[int], min_yr: int, max_yr: int, policy: dict[str, Any]) -> tuple[str, str]:
    lc = policy.get("lifecycle", {})
    exp_ratio = float(lc.get("expansion_ratio", 1.8))
    con_ratio = float(lc.get("contraction_ratio", 1.8))
    dormant_gap = int(lc.get("dormant_tail_years", 3))
    recent_win = int(lc.get("recent_window_years", 2))
    if not years:
        return "undated_only", "all matched records lack verifiable publication year"
    first, last = min(years), max(years)
    if max_yr - last >= dormant_gap:
        return "dormant", f"no matched record after {last} (gap={max_yr - last}y >= {dormant_gap}y)"
    if first >= max_yr - recent_win + 1:
        return "emerging", f"first observed in {first} within recent {recent_win}-year window ending {max_yr}"
    mid = (min_yr + max_yr) / 2.0
    early = sum(1 for y in years if y <= mid)
    late = sum(1 for y in years if y > mid)
    if late >= exp_ratio * max(1, early):
        return "expanding", f"late={late} vs early={early} (>= {exp_ratio}x)"
    if early >= con_ratio * max(1, late):
        return "contracting", f"early={early} vs late={late} (>= {con_ratio}x)"
    return "stable", f"balanced early={early}, late={late}"


def _period_for_year(year: int | None, periods: list[tuple[str, int, int]]) -> str:
    if year is None:
        return "undated"
    for lbl, lo, hi in periods:
        if lo <= year <= hi:
            return lbl
    return "out_of_window"


def analyze_corpus(bundle: CorpusBundle, policy: dict[str, Any], lexicon: dict[str, Any]) -> dict[str, Any]:
    limits = policy.get("limits", {})
    quote_cap = int(limits.get("max_quote_chars", 220))
    max_concepts = int(limits.get("max_tracked_concepts", 12))
    max_claims = int(limits.get("max_claims", 28))

    kept = [d for d in bundle.items if d.screening_status == "included"]
    dups = [d for d in bundle.items if d.screening_status == "duplicate"]
    excluded = [d for d in bundle.items if d.screening_status.startswith("excluded")]
    dated = [d for d in kept if d.pub_year is not None]
    undated = [d for d in kept if d.pub_year is None]

    year_counts = Counter(int(d.pub_year) for d in dated if d.pub_year is not None)
    caliber_counts = Counter(d.year_caliber for d in kept)
    sorted_years = sorted(year_counts.keys())
    year_range = [sorted_years[0], sorted_years[-1]] if sorted_years else []
    full_series = [(y, year_counts.get(y, 0)) for y in range(sorted_years[0], sorted_years[-1] + 1)] if sorted_years else []
    burst_cfg = policy.get("kleinberg_burst", {})
    bursts = kleinberg_two_state(
        full_series,
        scale=float(burst_cfg.get("scale_factor", 2.0)),
        gamma=float(burst_cfg.get("transition_cost", 1.0)),
    )
    peak_year = max(year_counts.items(), key=lambda kv: (kv[1], -kv[0]))[0] if year_counts else None

    if not bundle.topic or len(kept) == 0:
        status = "insufficient_input"
    elif len(dated) < 2 or len(sorted_years) < 2:
        status = "partial"
    else:
        status = "success"

    periods = _build_periods(sorted_years, bundle.periods_spec)
    time_windows: list[dict[str, Any]] = []
    for lbl, lo, hi in periods:
        in_win = [d for d in dated if d.pub_year is not None and lo <= d.pub_year <= hi]
        time_windows.append({
            "window": lbl,
            "start_year": lo,
            "end_year": hi,
            "record_count": len(in_win),
            "record_ids": [d.record_id for d in in_win],
        })

    min_yr = sorted_years[0] if sorted_years else 0
    max_yr = sorted_years[-1] if sorted_years else 0
    concept_docs, rules, aliases_applied = _match_concepts(kept, bundle.concept_rules, lexicon, max_concepts)

    theme_evolution: list[dict[str, Any]] = []
    for cname, docs in sorted(concept_docs.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        yrs = sorted(int(d.pub_year) for d in docs if d.pub_year is not None)
        stage, basis = _classify_lifecycle(yrs, min_yr, max_yr, policy)
        theme_evolution.append({
            "concept": cname,
            "stage": stage,
            "basis": basis,
            "record_count": len(docs),
            "years": sorted(set(yrs)),
            "aliases": rules.get(cname, [cname]),
            "source_ids": [d.record_id for d in docs[:10]],
        })

    # Co-occurrence matrix
    pair_counts: Counter[tuple[str, str]] = Counter()
    doc_concepts: dict[str, list[str]] = defaultdict(list)
    for cname, docs in concept_docs.items():
        for d in docs:
            doc_concepts[d.record_id].append(cname)
    for _, clist in doc_concepts.items():
        for a, b in combinations(sorted(set(clist)), 2):
            pair_counts[(a, b)] += 1
    cooccurrence = [{"pair": [a, b], "count": c} for (a, b), c in pair_counts.most_common(12)]

    # Representative selection per period (diversity + recency + citations)
    representative_selection: list[dict[str, Any]] = []
    for lbl, lo, hi in periods:
        pool = [d for d in dated if d.pub_year is not None and lo <= d.pub_year <= hi]
        if not pool:
            continue
        ranked = sorted(
            pool,
            key=lambda d: (-(len(doc_concepts.get(d.record_id, []))), -(d.citations or 0), -(d.pub_year or 0), d.record_id),
        )
        chosen = ranked[:2]
        omitted = [d.record_id for d in ranked[2:]]
        representative_selection.append({
            "period": lbl,
            "rule": "concept_breadth_then_citations_then_recency",
            "selected": [
                {
                    "record_id": d.record_id,
                    "title": d.title,
                    "year": d.pub_year,
                    "year_caliber": d.year_caliber,
                    "citations": d.citations,
                    "locator": d.locator,
                }
                for d in chosen
            ],
            "omitted_ids": omitted[:10],
        })

    # Gap & conflict extraction with exact quotes
    gap_markers = [str(m).lower() for m in lexicon.get("gap_markers", [])]
    conflict_markers = [str(m).lower() for m in lexicon.get("conflict_markers", [])]
    research_gaps: list[dict[str, Any]] = []
    conflicts: list[dict[str, Any]] = []
    claim_evidence: list[dict[str, Any]] = []

    for d in kept:
        low = d.combined_text().lower()
        hit_gap = [m for m in gap_markers if m in low]
        if hit_gap:
            q = _extract_quote(d.combined_text(), hit_gap, quote_cap)
            research_gaps.append({
                "gap_id": f"G{len(research_gaps) + 1}",
                "signal": hit_gap[0],
                "record_id": d.record_id,
                "locator": d.locator,
                "quote": q,
                "bounded_scope": "observed within supplied corpus only",
            })
        hit_conf = [m for m in conflict_markers if m in low]
        if hit_conf:
            q = _extract_quote(d.combined_text(), hit_conf, quote_cap)
            conflicts.append({
                "conflict_id": f"C{len(conflicts) + 1}",
                "signal": hit_conf[0],
                "record_id": d.record_id,
                "locator": d.locator,
                "quote": q,
            })
        if len(claim_evidence) < max_claims:
            q = _extract_quote(d.combined_text(), doc_concepts.get(d.record_id, []) or [d.title[:20]], quote_cap)
            claim_evidence.append({
                "claim_id": f"E{len(claim_evidence) + 1}",
                "record_id": d.record_id,
                "period": _period_for_year(d.pub_year, periods),
                "year_caliber": d.year_caliber,
                "locator": d.locator,
                "quote": q,
            })

    gap_exclusion: list[dict[str, Any]] = []
    for g in research_gaps[:8]:
        gap_exclusion.append({
            "gap_id": g["gap_id"],
            "checked_records": len(kept),
            "duplicates_removed": len(dups),
            "excluded_records": len(excluded),
            "resolution_status": "unresolved_in_corpus",
            "note": "absence outside supplied files is not claimed",
        })

    # Lifecycle divergence conflict
    stages = {t["stage"] for t in theme_evolution}
    if "expanding" in stages and ("contracting" in stages or "dormant" in stages):
        conflicts.append({
            "conflict_id": f"C{len(conflicts) + 1}",
            "signal": "diverging_concept_lifecycles",
            "record_id": "corpus",
            "locator": "/theme_evolution",
            "quote": "Simultaneous expanding and contracting/dormant concept trajectories observed in this corpus.",
        })

    # Growth note
    if len(sorted_years) >= 2:
        first_c, last_c = year_counts[sorted_years[0]], year_counts[sorted_years[-1]]
        slope = round((last_c - first_c) / float(max(1, sorted_years[-1] - sorted_years[0])), 3)
        growth_note = f"{len(dated)} dated records across {sorted_years[0]}-{sorted_years[-1]}; peak={peak_year}; linear_slope={slope}/yr"
    elif len(dated) == 1:
        slope = 0.0
        growth_note = f"single dated year ({sorted_years[0]}); trend slope not determinable"
    else:
        slope = 0.0
        growth_note = "no verifiable publication years in included records"

    needs_human: list[dict[str, Any]] = []
    if undated:
        needs_human.append({
            "item": "missing_publication_year",
            "count": len(undated),
            "record_ids": [d.record_id for d in undated[:10]],
            "action": "verify publication date in primary record or publisher metadata",
        })
    if any(d.year_caliber == "preprint" for d in kept):
        needs_human.append({
            "item": "preprint_date_caliber",
            "count": sum(1 for d in kept if d.year_caliber == "preprint"),
            "record_ids": [d.record_id for d in kept if d.year_caliber == "preprint"][:10],
            "action": "confirm peer-reviewed version if available",
        })
    if any(e.get("stage") == "ingest_pdf" for e in bundle.errors):
        needs_human.append({
            "item": "pdf_text_extraction",
            "count": sum(1 for e in bundle.errors if e.get("stage") == "ingest_pdf"),
            "action": "inspect PDF directly with OCR/vision if text layer unavailable",
        })
    if dups:
        needs_human.append({
            "item": "deduplication_review",
            "count": len(dups),
            "record_ids": [d.record_id for d in dups[:10]],
            "action": "verify preprint-to-journal merges preserve distinct experiments",
        })
    if research_gaps:
        needs_human.append({
            "item": "external_gap_verification",
            "count": len(research_gaps),
            "action": "verify whether corpus-bounded gaps remain open in external databases",
        })

    uncertainty = [
        {"type": "closed_corpus_boundary", "detail": f"Analysis covers {len(kept)} deduplicated records; global completeness is not claimed."},
        {"type": "date_caliber_mix", "detail": f"Caliber counts: {dict(sorted(caliber_counts.items()))}."},
    ]
    if undated:
        uncertainty.append({"type": "undated_records", "detail": f"{len(undated)} included record(s) excluded from annual time series due to missing year."})
    if excluded:
        uncertainty.append({"type": "screening_exclusions", "detail": f"{len(excluded)} record(s) excluded by screening_protocol."})

    trend_overview = {
        "records": len(bundle.items),
        "identified_records": len(bundle.items),
        "duplicates_removed": len(dups),
        "excluded_records": len(excluded),
        "included_records": len(kept),
        "dated_records": len(dated),
        "undated_records": len(undated),
        "year_range": year_range,
        "year_counts": {str(y): year_counts[y] for y in sorted_years},
        "caliber_counts": dict(sorted(caliber_counts.items())),
        "peak_year": peak_year,
        "linear_slope_per_year": slope,
        "burst_intervals": bursts,
        "growth_note": growth_note,
    }

    strongest = [t["concept"] for t in theme_evolution if t["stage"] in {"expanding", "emerging"}][:4]
    synthesis = {
        "narrative": (
            f"Across {len(kept)} unique included records ({len(dated)} dated, {len(dups)} duplicates removed), "
            f"{growth_note}. Detected {len(bursts)} burst interval(s), {len(theme_evolution)} tracked concept(s), "
            f"{len(research_gaps)} corpus-bounded gap signal(s), and {len(conflicts)} conflict signal(s)."
        ),
        "direction": "multi-stage evolution observed" if len(periods) >= 2 and dated else "insufficient temporal depth",
        "strongest_signals": strongest,
        "caveats": [
            "Bounded strictly to supplied input files.",
            "No fabricated citation metrics or external completeness claims.",
        ],
        "bounded_by": f"input_files={len(bundle.manifest)}, unique_records={len(kept)}",
        "not_a_forecast": True,
        "decision_scope": "literature_trend_synthesis_only",
    }

    subq_answers = [
        {
            "question": q,
            "status": "answered_from_corpus" if kept else "insufficient_input",
            "evidence_count": len(claim_evidence),
            "summary": f"Grounded across {len(kept)} unique included records spanning {year_range or 'undated'}.",
        }
        for q in (bundle.subquestions or [bundle.topic or "What are the temporal trends and gaps?"])
    ]

    return {
        "status": status,
        "kept": kept,
        "dups": dups,
        "excluded": excluded,
        "trend_overview": trend_overview,
        "time_windows": time_windows,
        "theme_evolution": theme_evolution,
        "cooccurrence": cooccurrence,
        "representative_selection": representative_selection,
        "claim_evidence": claim_evidence,
        "research_gaps": research_gaps,
        "gap_exclusion": gap_exclusion,
        "conflicts": conflicts,
        "needs_human_confirmation": needs_human,
        "uncertainty": uncertainty,
        "synthesis": synthesis,
        "subq_answers": subq_answers,
        "aliases_applied": aliases_applied,
        "bursts": bursts,
        "periods": [lbl for lbl, _, _ in periods],
    }
