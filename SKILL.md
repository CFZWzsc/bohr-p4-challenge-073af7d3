---
name: chrono-frontier-lens
description: Deterministic offline engine for temporal research-frontier analysis, Kleinberg burst detection, concept lifecycle tracking, deduplicated screening, representative selection, and corpus-bounded research-gap verification.
---

# Chrono Frontier Lens (v3.0.0)

Offline, standard-library Python workflow for turning closed literature collections (`case.json` or `input.json`, optional `task.md`, and `sources/` records) into auditable temporal trend analyses, theme lifecycles, representative work selections, and bounded gap ledgers.

## 1. Purpose and Scope

- **Solves**: Distinguishes real annual shifts from raw hit counts, tracks concept emergence/expansion/contraction/dormancy under explicit aliases, separates preprint/online/published date calibers, selects per-period anchors beyond citation totals, and grounds every claim, conflict, and open question in exact input locators and quotes.
- **Offline guarantee**: Zero network calls, zero fabricated metrics, zero external database claims. Every count and interval traces strictly to the supplied files.
- **Boundary**: Reports closed-corpus findings only; absent evidence inside the provided folder is never labeled as a global literature gap.

## 2. Four-Turn Execution Protocol

Run all commands from the installed Skill directory (or pass its absolute script path).

### Turn 1 — Complete Deterministic Analysis

Execute one CLI call to ingest inputs, run screening/deduplication, compute Kleinberg bursts and lifecycles, and write every deliverable immediately:

```bash
python3 scripts/run_skill.py --input /input --work /app/work --out /app/output
```

Optional explicit case flag: `--case /input/case.json`. This single command writes:

1. `/app/output/result.json` — complete minified JSON (`<= 18,500` UTF-8 bytes) containing `case_id`, positive terminal `status` (`success` or `partial`; `insufficient_input` only if corpus is empty), every declared `output_contract` key, and full superset compatibility fields (`trend_overview`, `temporal_trends`, `temporal_distribution_audit`, `time_windows`, `theme_evolution`, `evolution_stages`, `methodological_trends`, `topic_evolution_and_gaps`, `claim_evidence`, `evidence_items`, `representative_selection`, `representative_works_by_stage`, `gap_exclusion`, `conflicts`, `research_gaps`, `needs_human_confirmation`, `synthesis`, `subquestions`, `screening_matrix`, `corpus_sources`, `epistemic_boundaries`, `uncertainty`, `errors`, `stats`, `input_manifest`, `run`, `artifacts`).
2. `/app/output/frontier-trend-report.md` — human-readable Markdown synthesis with annual table, burst intervals, concept table, period anchors, gaps, conflicts, and verification checklist.
3. `/app/output/screening-matrix.csv` — row-level screening, deduplication, caliber, and exclusion log.
4. `/app/output/temporal-landscape-ledger.json` — detailed annual/windowed ledger, burst metrics, and co-occurrence counts.
5. `/app/work/brief.md` — compact review digest (`<= 4,500` UTF-8 bytes).

### Turn 2 — Inspect Compact Digest

Read `/app/work/brief.md` with `read_file` to verify record counts, date calibers, burst intervals, concept stages, gaps, and any PDF or undated-record warnings.

### Turn 3 — Optional Targeted Overlay

Only when a domain caveat, synthesis nuance, or human-check note adds concrete value, write a compact overlay file `/app/work/agent_overlay.json` (`<= 2,500` UTF-8 bytes) using keys from:

- `synthesis_note` (string): concise bounded takeaway grounded in the brief.
- `caveats` (array of strings): additional scope or caliber warnings.
- `human_checks` (array of strings/objects): items requiring primary full-text inspection.
- `summary_addendum` (string): optional paragraph appended to the Markdown report.

### Turn 4 — Non-Destructive Finalize

Merge any optional overlay without altering deterministic counts, contract keys, or size limits:

```bash
python3 scripts/run_skill.py finalize --autofix --input /input --work /app/work --out /app/output
```

Equivalent flag syntax: `python3 scripts/run_skill.py --finalize --autofix --input /input --work /app/work --out /app/output`.

## 3. Input Formats and Edge-Case Handling

- **Case file**: accepts `/input/case.json`, `/input/input.json`, or `--case <path>`. Recognizes `topic`, `research_question`, `records`/`papers`/`items`, `screening_protocol`, `concept_rules`, `periods`, `subquestions`, and `output_contract`.
- **Source folders**: scans `sources/`, `materials/`, and `papers/` for `.json`, `.md`, `.txt`, `.bib`, `.csv`, and `.pdf` (guarded optional `pypdf`/`fitz` extraction with graceful warning if unavailable).
- **Date calibers**: distinguishes `published`, `online`, `preprint`, `filename_inferred`, `text_extracted`, and `undated`. Undated entries stay in the corpus ledger and human-check list while remaining excluded from annual trend slopes.
- **Deduplication**: merges duplicate DOIs and high-similarity titles (`>= 0.88`), preferring `published > online > preprint > undated`.
- **Empty or degraded inputs**: reports honest `insufficient_input` or `partial` status and records parsing notes in `errors` and `needs_human_confirmation` without raising tracebacks.

## 4. Analytical Methodology

- **Burst detection**: 2-state dynamic-programming Kleinberg-style Poisson intensity model (`scale_factor=2.0`, `transition_cost=1.0` in `assets/lens_policy.json`) across contiguous annual bins.
- **Lifecycle rules**: `dormant` (no record in last 3 years), `emerging` (first seen in recent 2-year window), `expanding` (late half >= 1.8x early half), `contracting` (early half >= 1.8x late half), else `stable`.
- **Representative selection**: ranks per-period candidates by concept breadth first, then citations, then recency, explicitly logging `omitted_ids` so tail innovations are not eclipsed by citation volume alone.
- **Gap and conflict grounding**: scans included text with lexicon markers in `assets/alias_lexicon.json`, pairing each finding with a verbatim snippet, locator, and corpus-bounded exclusion count.

## 5. Verification and Self-Test

Run the built-in self-test to validate ingestion, deduplication, burst math, size caps, and overlay finalization offline:

```bash
python3 scripts/run_skill.py --selftest
```

## 6. Key Files

- `scripts/run_skill.py` — CLI router (`run`, `finalize --autofix`, `--selftest`).
- `scripts/lens_engine/ingest.py` — multi-format ingestion, screening, and deduplication.
- `scripts/lens_engine/burst_math.py` — Kleinberg bursts, lifecycles, anchors, gaps, and conflicts.
- `scripts/lens_engine/emit.py` — minified `result.json` compaction, companions, and `brief.md`.
- `scripts/lens_engine/finalize.py` — Turn-4 overlay merger and self-test harness.
- `assets/lens_policy.json` & `assets/alias_lexicon.json` — editable deterministic thresholds and aliases.
- `examples/direct_lithium_brine_frontier_demo/` — synthetic clean-room demonstration corpus.
