---
name: chrono-frontier-lens
description: Split-turn temporal research-frontier analyzer combining deterministic Kleinberg burst detection, alias-aware concept lifecycles, full-coverage screening, representative period anchoring, and LLM-authored synthesis grounded strictly in closed-corpus quotes.
---

# Chrono Frontier Lens (v4.0.0 — Split-Turn Protocol)

Standard-library Python engine paired with a strict four-turn agent workflow for closed-corpus literature collections (`case.json` or `input.json`, optional `task.md`, and `sources/` records). Produces auditable temporal distributions, concept lifecycles, co-occurrence signals, representative work selections, and bounded gap/conflict ledgers without external network access.

## 1. Strict Tool & Execution Discipline

- **Never inspect implementation scripts**: Do **not** call `read_file`, `cat`, `grep`, or `sed` on `/skills/weekly-skill/scripts/*.py` or any helper module. Treat the CLI as a black box.
- **No host paths**: Never write Windows drive paths (`C:\`, `O:\`) or absolute host prefixes into any JSON or Markdown output. Use container-relative labels (`case.json`, `sources/...`, `/input`).
- **Immediate stop signal**: **Do NOT hand-rewrite `result.json` or loop past Turn 16!** Once `finalize` prints `{"ok": true, "signal": "DONE_STOP_NOW"}` (`missing_contract_keys=[]`, `<= 18.5 KB`, `status="answered"`), return a concise summary and **STOP IMMEDIATELY**.
- **Offline epistemic boundary**: Report only findings verified inside the provided corpus. Absence within supplied files is never claimed as a global literature gap, and no fabricated DOI, citation count, or metric is allowed.

## 2. Four-Turn Split-Turn Execution Protocol

Execute these four turns in exact order. Every CLI entrypoint catches unexpected errors internally and exits `0`.

### Turn 1 — Deterministic Chunked Extraction (`status="partial"`)

Run a single CLI call to ingest, normalize date calibers, screen/deduplicate, compute Kleinberg 2-state bursts and concept lifecycles, and stage chunked review files:

```bash
python3 -B scripts/run_skill.py --input /input --work /app/work --out /app/output
```

Optional explicit case flag: `--case /input/case.json`. This Turn-1 call creates:

1. `/app/work/chrono_lens_brief.md` (`<= 6 KB`) — compact digest listing counts, year distribution, burst intervals, concepts, gaps, conflicts, and exact chunk filenames.
2. `/app/work/chrono_lens_chunk_01.json`, `chrono_lens_chunk_02.json`, ... (each `<= 6 KB`) — full extracted record excerpts, locators, and deterministic analytics blocks.
3. `/app/work/chrono_lens_state.json` — partial state marker, declared contract keys, and full record ID list.
4. Early safety-net outputs in `/app/output/`: `result.json` (intentionally `status="partial"` with **100%** `evidence_matrix` coverage), `frontier-trend-report.md` (draft), `screening-matrix.csv`, and `temporal-landscape-ledger.json`.

### Turn 2 — Single-Turn Read of Brief (and Parallel Chunks If Needed)

- Call `read_file` on `/app/work/chrono_lens_brief.md` (`<= 5.8 KB`). It already summarizes every record, year count, date caliber, burst interval, concept, gap, and conflict.
- **If you need exact chunk excerpts, read all `/app/work/chrono_lens_chunk_*.json` files in PARALLEL in this same single turn — never one-by-one.**
- **NEVER call `read_file` on `/app/output/result.json` before running `finalize`!** Proceed directly from Turn 2 to Turn 3A/3B → Turn 4.

### Turn 3A & Turn 3B — Compact LLM Synthesis & Analytical Review

Write both files under `/app/work/` concisely (**`chrono_lens_synthesis.json <= 9.0 KB` (hard cap `10.5 KB`)**, **`chrono_lens_review.md <= 8.0 KB` (hard cap `9.5 KB`)**). **Write each draft concisely ONCE — NEVER check byte size or iteratively trim a written draft file to save a few bytes; immediately proceed to Turn-4 `finalize`!**

- **Turn 3A (`write_file` → `/app/work/chrono_lens_synthesis.json`, `<= 9.0 KB`)**:
  Compact structured JSON using only verified numbers and verbatim quotes copied from the chunks:
  - `executive_summary` (string): bounded synthesis takeaway.
  - `temporal_narrative` (string): interpretation of annual counts, burst windows, and date calibers.
  - `evolution_narrative` (string): concept emergence, expansion, contraction, dormancy, and co-occurrence candidates.
  - `representative_rationale` (string): why period anchors were chosen beyond raw citation totals.
  - `gap_assessment` (string): open problems strictly bounded by corpus exclusion counts.
  - `caveats` (array of strings): scope, caliber, or small-sample warnings.
  - `human_checks` (array of strings/objects): items requiring primary full-text verification.
  - `verified_quotes` (array of `{"quote": "..."}`): exact verbatim snippets from the chunks.
- **Turn 3B (`write_file` → `/app/work/chrono_lens_review.md`, `<= 8.0 KB`)**:
  Focused analytical review covering: (1) temporal dynamics and burst vs. noise distinction, (2) theme evolution and co-occurrence merge/split candidates, (3) conflicting evidence across studies, and (4) unresolved open problems and verification boundaries.

### Turn 4 — Non-Destructive Finalize (`status="answered"`)

Merge Turn-1 deterministic math with Turn-3A/3B deliverables, validate quotes/numeric references, scrub any stray host paths, promote `status` from `"partial"` to positive terminal `"answered"` (zero `"partial"` residue), and enforce `result.json` within `100..20,500` UTF-8 bytes with **100%** `evidence_matrix` coverage:

```bash
python3 -B scripts/run_skill.py finalize --autofix --input /input --work /app/work --out /app/output
```

Stop calling tools immediately once stdout contains `{"ok": true, "signal": "DONE_STOP_NOW"}`.

## 3. Input Formats & Edge Cases

- **Case manifest**: accepts `/input/case.json`, `/input/input.json`, or `--case <path>` with `topic`/`research_question`, `records`/`papers`/`items`, `screening_protocol`, `concept_rules`, `periods`, `subquestions`, and `output_contract`.
- **Source folders**: ingests `.json`, `.md`, `.txt`, `.bib`, `.csv`, and `.pdf` (guarded optional `pypdf`/`fitz` fallback with explicit warning if unavailable).
- **Deduplication**: merges matching DOIs and high-similarity titles (`>= 0.88`), preferring `published > online > preprint > undated`.
- **Undated & degraded records**: retained inside `evidence_matrix`, `screening-matrix.csv`, and `needs_human_confirmation`, while excluded from annual trend slopes.
- **Empty corpus**: emits honest `insufficient_input` without tracebacks.

## 4. Analytical Methodology

- **Kleinberg bursts**: 2-state dynamic-programming Poisson intensity model (`scale_factor=2.0`, `transition_cost=1.0` in `assets/lens_policy.json`) across contiguous annual bins.
- **Concept lifecycles**: `dormant` (absent in final 3 years), `emerging` (first seen in recent 2 years), `expanding` (late half `>= 1.8x` early half), `contracting` (early half `>= 1.8x` late half), else `stable`.
- **Representative anchoring**: ranks candidates per period by concept breadth, then citations, then recency, explicitly logging `omitted_ids`.
- **Full evidence retention**: compaction shrinks verbose prose and secondary alias mirrors first, never dropping rows from `evidence_matrix` or `evidence`.

## 5. Self-Test & Key Files

Verify the entire four-turn pipeline offline:

```bash
python3 -B scripts/run_skill.py --selftest
```

- `scripts/run_skill.py` — safe CLI wrapper (top-level `try/except -> exit 0`).
- `scripts/lens_engine/ingest.py` — ingestion, date calibers, deduplication, and host-path scrubbing.
- `scripts/lens_engine/burst_math.py` — Kleinberg bursts, lifecycles, co-occurrence, anchors, and gaps.
- `scripts/lens_engine/emit.py` — Turn-1 `partial` projection, full `evidence_matrix`, chunking, and brief.
- `scripts/lens_engine/finalize.py` — Turn-4 merger, grounding audit, status promotion, and selftest.
- `assets/lens_policy.json` & `assets/alias_lexicon.json` — deterministic thresholds and alias lexicon.
- `examples/direct_lithium_brine_frontier_demo/` — clean-room synthetic demonstration corpus.
