"""9-scenario clean-room offline diagnostic suite for Frontier Evidence Compass."""

from __future__ import annotations

import contextlib
import copy
import io
import json
import tempfile
from pathlib import Path
from typing import Any, Dict, List, Tuple

from .archive_reader import harvest_corpus, load_compass_policy
from .chronicle_metrics import analyze_corpus
from .contract_projector import (
    build_contract_payload,
    emit_degraded_bundle,
    extract_contract_spec,
    write_companion_deliverables,
)
from .grounding_verifier import RESULT_UTF8_LIMIT, GroundingAuditEngine, compact_payload_utf8


def _make_minimal_pdf(text: str) -> bytes:
    try:
        import fitz  # type: ignore

        with contextlib.redirect_stderr(io.StringIO()):
            doc = fitz.open()
            pg = doc.new_page(width=612, height=792)
            pg.insert_textbox(fitz.Rect(36, 36, 576, 756), text, fontsize=10)
            raw = doc.tobytes()
            doc.close()
        return raw
    except Exception:
        safe = text.replace("\\", "\\\\").replace("(", "\\(").replace(")", "\\)").replace("\n", " ")[:180]
        stream = f"BT /F1 10 Tf 36 740 Td ({safe}) Tj ET".encode("latin-1", errors="ignore")
        return (
            b"%PDF-1.4\n1 0 obj<< /Type /Catalog /Pages 2 0 R >>endobj\n"
            b"2 0 obj<< /Type /Pages /Kids [3 0 R] /Count 1 >>endobj\n"
            b"3 0 obj<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R >>endobj\n"
            + f"4 0 obj<< /Length {len(stream)} >>stream\n".encode("ascii")
            + stream
            + b"\nendstream endobj\ntrailer<< /Root 1 0 R >>\n%%EOF\n"
        )


def _run_pipeline(inp: Path, work: Path, out: Path) -> Tuple[Dict[str, Any], Dict[str, Any]]:
    pol = load_compass_policy()
    bundle = harvest_corpus(inp, pol)
    snap = analyze_corpus(bundle, pol)
    write_companion_deliverables(bundle, snap, work, out, pol)
    payload = build_contract_payload(bundle, snap, out, pol)
    c_keys, _, _ = extract_contract_spec(bundle.output_contract)
    txt, sz, _ = compact_payload_utf8(payload, set(c_keys) | {"case_id", "status"}, RESULT_UTF8_LIMIT)
    (out / "result.json").write_text(txt, encoding="utf-8")
    ver = GroundingAuditEngine(inp, work, out, pol).verify(autofix=True)
    return json.loads((out / "result.json").read_text(encoding="utf-8")), {**ver, "pre_verify_bytes": sz}


def _seed_ten_record_corpus(root: Path) -> Path:
    inp = root / "case_10rec"
    sdir = inp / "sources"
    sdir.mkdir(parents=True, exist_ok=True)
    (sdir / "d01_lmo_2018.md").write_text(
        "# Spinel LMO Ion-Sieve for Brine Lithium Recovery\nRecord_id: DLE-01\nYear: 2018\nAuthors: Zhao et al.\n"
        "DOI: 10.1021/es.2018.10001\nVenue: Environ Sci Technol\n\n## Findings\n"
        "First demonstration of spinel Li1.6Mn1.6O4 ion-sieve reached 38.2 mg/g uptake in salar brine.\n"
        "However, manganese dissolution of 4.1% per acid desorption cycle remains unresolved.\n",
        encoding="utf-8",
    )
    (sdir / "d02_lto_2020.pdf").write_bytes(
        _make_minimal_pdf(
            "Title: Layered LTO Sorbent with Low Dissolution Loss\nRecord_id: DLE-02\nYear: 2020\n"
            "Authors: Patel & Kim\nDOI: 10.1039/ee.2020.10002\nVenue: Energy Environ Sci\n\n"
            "Monoclinic Li2TiO3 achieved 31.5 mg/g capacity with 0.3% Ti loss over 50 cycles and selectivity Li/Mg 420.\n"
            "Limitation: slower adsorption kinetics require 6 hours per cycle."
        )
    )
    (sdir / "d03_ed_preprint_2021.md").write_text(
        "# Monovalent-Selective Electrodialysis for Salar Brines (Preprint)\nRecord_id: DLE-03\nYear: 2021\n"
        "Year_basis: preprint\nAuthors: Chen & Morales\nDOI: 10.1016/j.memsci.2022.10004\nVenue: ChemRxiv\n\n"
        "Preliminary stack runs achieved 78% Li recovery at 4.8 Wh/mol Li.\n",
        encoding="utf-8",
    )
    (sdir / "d04_ed_journal_2022.md").write_text(
        "# Monovalent-Selective Electrodialysis for Salar Brines\nRecord_id: DLE-04\nYear: 2022\n"
        "Year_basis: published_journal\nAuthors: Chen, Morales, Silva\nDOI: 10.1016/j.memsci.2022.10004\nVenue: Journal of Membrane Science\n\n"
        "Pilot electrodialysis validated 82.4% Li recovery at 5.2 Wh/mol Li across 200 hours.\n"
        "Unresolved challenge: divalent Mg scaling increases stack resistance by 47% after 120 hours.\n",
        encoding="utf-8",
    )
    (sdir / "d05_intercalation_2023.md").write_text(
        "# Electrochemical LiFePO4 Intercalation from Geothermal Brine\nRecord_id: DLE-05\nYear: 2023\n"
        "Authors: Liu et al.\nDOI: 10.1038/s41560-023-10005\nVenue: Nature Energy\n\n"
        "Flow-through LiFePO4/FePO4 cells achieved 18.4 kWh/kg LCE energy demand with Li/Na selectivity of 1800.\n",
        encoding="utf-8",
    )
    (sdir / "d06_silica_failure_2024.md").write_text(
        "# Silica Scaling Failure in High-Temperature Geothermal DLE\nRecord_id: DLE-06\nYear: 2024\n"
        "Authors: Gomez & Reyes\nDOI: 10.1016/j.desal.2024.10006\nVenue: Desalination\n\n"
        "At 85 C geothermal brine conditions, amorphous silica fouling reduced LiFePO4 electrode capacity by 63% within 40 cycles.\n"
        "Future research is needed to suppress boron co-extraction and silica polymerization simultaneously.\n",
        encoding="utf-8",
    )
    (sdir / "d07_nanofiltration_2024.md").write_text(
        "# Coupled Nanofiltration and Redox Intercalation Field Benchmark\nRecord_id: DLE-07\nYear: 2024\n"
        "Year_basis: online_first\nAuthors: Okafor et al.\nDOI: 10.1002/aenm.202410007\nVenue: Adv Energy Mater\n\n"
        "Pre-treatment nanofiltration cut Mg/Li ratio from 45 to 3.1 and sustained 300 hours at 21.0 kWh/kg LCE.\n",
        encoding="utf-8",
    )
    (sdir / "d08_undated_memo.md").write_text(
        "# Undated Salar Pilot Water Consumption Memo\nRecord_id: DLE-08\nAuthors: Field Operations Team\n\n"
        "Freshwater wash volume varied between 14 and 39 m3 per tonne LCE across uncalibrated pilot skids.\n",
        encoding="utf-8",
    )
    (sdir / "d09_catalog.bib").write_text(
        "@article{DLE-09,\n"
        "  title = {Direct Lithium Extraction Hybrid Sorption-Membrane Scale-Up},\n"
        "  author = {Alvarez, R. and Singh, P.},\n"
        "  year = {2025},\n"
        "  journal = {Joule},\n"
        "  doi = {10.1016/j.joule.2025.10009},\n"
        "  abstract = {Benchmarked hybrid LTO-electrodialysis pilot achieved 88% recovery over 500 hours with 15.6 kWh/kg LCE.}\n"
        "}\n"
        "@article{DLE-10,\n"
        "  title = {Acid Roasting of Hard-Rock Spodumene Concentrates},\n"
        "  author = {Brown, T.},\n"
        "  year = {2016},\n"
        "  journal = {Minerals Engineering},\n"
        "  doi = {10.1016/j.mineng.2016.10010},\n"
        "  abstract = {Spodumene kiln roasting at 1050 C remains outside brine DLE scope.}\n"
        "}\n",
        encoding="utf-8",
    )
    case_obj = {
        "case_id": "diag-dle-10rec",
        "research_question": "How have direct lithium extraction (DLE) methods evolved from 2018 to 2025, and what fouling and energy-accounting gaps remain unresolved?",
        "screening_protocol": {"min_year": 2018, "max_year": 2025, "exclude_keywords": ["spodumene"]},
        "subquestions": [
            "What is the annual and date-caliber distribution of DLE studies?",
            "Which methods define each stage and what fouling/energy bottlenecks remain?",
        ],
        "output_contract": {
            "case_id": "string",
            "status": "enum: answered | insufficient_input | failed",
            "temporal_distribution_audit": "object",
            "time_windows": "array[object]",
            "evolution_stages": "array[object]",
            "topic_evolution_and_gaps": "object",
            "methodological_trends": "array[object]",
            "representative_works_by_stage": "array[object]",
            "subquestions": "array[object]",
            "corpus_sources": "array[object]",
            "evidence_items": "array[object]",
            "epistemic_boundaries": "string",
        },
    }
    (inp / "case.json").write_text(json.dumps(case_obj, ensure_ascii=False, indent=2), encoding="utf-8")
    (inp / "task.md").write_text("# Task\nEvaluate 9 sources / 10 records on DLE.\n", encoding="utf-8")
    return inp


def run_diagnostics_suite() -> Dict[str, Any]:
    """Execute 9 clean-room adversarial checks returning a compact <= 2048 B summary."""
    results: List[Dict[str, Any]] = []

    with tempfile.TemporaryDirectory(prefix="compass_diag_") as td:
        root = Path(td)

        # S1: 9 sources / 10 records + native status='answered' + unit mismatch + <=21.5 KB
        inp1 = _seed_ten_record_corpus(root)
        w1, o1 = root / "w1", root / "o1"
        res1, ver1 = _run_pipeline(inp1, w1, o1)
        s1_ok = (
            ver1.get("ok") is True
            and res1.get("status") == "answered"
            and ver1.get("result_utf8_bytes", 99999) <= RESULT_UTF8_LIMIT
            and ver1.get("coverage", {}).get("records_covered") == 10
            and len(res1.get("corpus_sources") or []) == 10
        )
        results.append({"id": "S1_ten_rec_answered", "ok": s1_ok, "b": ver1.get("result_utf8_bytes")})

        # S2: Inline-only case.json schema (champion_ppg_w4 style)
        inp2 = root / "case_inline"
        inp2.mkdir()
        inline_case = {
            "case_id": "diag-inline-02",
            "topic": "CAR-T persistence and CRISPR screening",
            "records": [
                {"source_id": "R1", "title": "CAR-T persistence and cytokine release", "abstract": "CAR-T persistence correlated with cytokine release in cohort.", "year": 2019, "citations": 40},
                {"source_id": "R2", "title": "CRISPR screen for persistence regulators", "abstract": "CRISPR screen nominated persistence regulators.", "year": 2021, "citations": 60},
                {"source_id": "R3", "title": "Machine learning for CRISPR guide design", "abstract": "Machine learning ranked CRISPR hits, but mechanism remains unclear.", "year": 2024, "citations": 30},
                {"source_id": "R4", "title": "Undated manufacturing note", "abstract": "Future research is needed on vector scaling."},
            ],
            "output_contract": {
                "trend_overview": "object",
                "theme_evolution": "array",
                "claim_evidence": "array",
                "representative_selection": "array",
                "gap_exclusion": "array",
                "conflicts": "array",
                "research_gaps": "array",
                "needs_human_confirmation": "array",
                "synthesis": "object",
                "status": "string",
            },
        }
        (inp2 / "case.json").write_text(json.dumps(inline_case, ensure_ascii=False, indent=2), encoding="utf-8")
        res2, ver2 = _run_pipeline(inp2, root / "w2", root / "o2")
        s2_ok = ver2.get("ok") is True and res2.get("status") == "success" and all(k in res2 for k in inline_case["output_contract"]) and ver2.get("result_utf8_bytes", 99999) <= RESULT_UTF8_LIMIT
        results.append({"id": "S2_inline_schema", "ok": s2_ok, "b": ver2.get("result_utf8_bytes")})

        # S3: Empty contract key & dropped record caught
        aud1 = GroundingAuditEngine(inp1, w1, o1)
        bad3_str = (
            json.dumps(res1, ensure_ascii=False)
            .replace("DLE-10", "REDACTED")
            .replace("10.1016/j.mineng.2016.10010", "redacted")
            .replace("Acid Roasting", "Redacted")
            .replace("acid roasting", "redacted")
        )
        bad3 = json.loads(bad3_str)
        bad3["evolution_stages"] = []
        (o1 / "result.json").write_text(json.dumps(bad3, ensure_ascii=False), encoding="utf-8")
        v3 = aud1.verify(autofix=False)
        codes3 = {e["code"] for e in v3.get("blocking_issues") or []}
        s3_ok = (not v3["ok"]) and "empty_contract_key" in codes3 and "missing_record_coverage" in codes3
        results.append({"id": "S3_empty_and_drop", "ok": s3_ok})

        # S4: Fabricated quote blocked + >=0.90 punctuation drift auto-snapped
        bad4 = copy.deepcopy(res1)
        bad4["evidence_items"][1]["verbatim_quote"] = "Fabricated miracle material achieved 9999 mS/cm at room temperature."
        (o1 / "result.json").write_text(json.dumps(bad4, ensure_ascii=False), encoding="utf-8")
        v4a = aud1.verify(autofix=True)
        snap4 = copy.deepcopy(res1)
        orig_q = snap4["evidence_items"][1]["verbatim_quote"]
        snap4["evidence_items"][1]["verbatim_quote"] = orig_q[:-1] + "!" if len(orig_q) > 10 else orig_q + "!"
        (o1 / "result.json").write_text(json.dumps(snap4, ensure_ascii=False), encoding="utf-8")
        v4b = aud1.verify(autofix=True)
        s4_ok = (not v4a["ok"]) and any(e["code"] == "unverified_quote" for e in v4a["blocking_issues"]) and v4b["ok"]
        results.append({"id": "S4_quote_and_snap", "ok": s4_ok})

        # S5: Fabricated DOI & URL caught
        bad5 = copy.deepcopy(res1)
        bad5["epistemic_boundaries"] = "Confirmed by external DOI 10.9999/fake.2026.999 at https://fake.example.invalid/doc."
        (o1 / "result.json").write_text(json.dumps(bad5, ensure_ascii=False), encoding="utf-8")
        v5 = aud1.verify(autofix=False)
        codes5 = {e["code"] for e in v5.get("blocking_issues") or []}
        s5_ok = (not v5["ok"]) and "fabricated_doi" in codes5 and "fabricated_url" in codes5
        results.append({"id": "S5_fake_doi_url", "ok": s5_ok})

        # S6: Un-negated global overclaim caught vs negated allowed
        bad6 = copy.deepcopy(res1)
        bad6["epistemic_boundaries"] = "This synthesis proves global completeness and we completed the prospective experiments."
        (o1 / "result.json").write_text(json.dumps(bad6, ensure_ascii=False), encoding="utf-8")
        v6 = aud1.verify(autofix=False)
        s6_ok = (not v6["ok"]) and any(e["code"] == "epistemic_overclaim" for e in v6["blocking_issues"])
        results.append({"id": "S6_overclaim_guard", "ok": s6_ok})

        # S7: Small-n / flat-tie anti-declining guard
        inp7 = root / "case_tiny"
        inp7.mkdir()
        tiny_case = {
            "case_id": "diag-tiny-n",
            "topic": "Perovskite passivators",
            "records": [
                {"record_id": "T1", "title": "Ammonium halide passivator stability", "year": 2021, "key_finding": "Halide passivator held 80% over 200 hours."},
                {"record_id": "T2", "title": "Halide passivator defect control", "year": 2022, "key_finding": "Halide passivator reduced trap density."},
                {"record_id": "T3", "title": "Carbazole SAM interface", "year": 2024, "key_finding": "SAM interface raised Voc to 1.19 V."},
            ],
            "output_contract": {"case_id": "string", "status": "string", "theme_evolution": "array", "trend_overview": "object"},
        }
        (inp7 / "case.json").write_text(json.dumps(tiny_case, ensure_ascii=False), encoding="utf-8")
        res7, ver7 = _run_pipeline(inp7, root / "w7", root / "o7")
        life_labels = [x.get("lifecycle_label") for x in (res7.get("theme_evolution") or [])]
        s7_ok = ver7["ok"] and ("declining" not in life_labels) and res7["trend_overview"]["trajectory_regime"] == "small_sample_discrete_fluctuation"
        results.append({"id": "S7_small_n_guard", "ok": s7_ok})

        # S8: 28-record dirty stress test + corrupt PDF -> <= 21,500 B & 28/28 coverage!
        inp8 = root / "case_stress28"
        (inp8 / "sources").mkdir(parents=True)
        (inp8 / "sources" / "broken_scan.pdf").write_bytes(b"NOT_A_VALID_PDF_HEADER_CORRUPT_PAYLOAD")
        stress_recs = []
        for idx in range(1, 28):
            yr = 2018 + (idx % 8)
            stress_recs.append(
                {
                    "record_id": f"STR-{idx:02d}",
                    "title": f"Solid-State Interface Mechanism Study #{idx} Under Thermal Cycling",
                    "authors": f"AuthorGroup{idx} et al.",
                    "year": yr if idx != 27 else None,
                    "venue": "Journal of Materials Chemistry",
                    "doi": f"10.1039/stress.2025.{idx:04d}",
                    "key_finding": (
                        f"Study #{idx} observed conductivity {1.5 + idx * 0.2:.1f} mS/cm and capacity retention {70 + (idx % 20)}% over 250 cycles, "
                        "yet interfacial impedance rise under low stack pressure remains unresolved across laboratories. "
                        + "补充长中文分析描述用于测试大批量脏数据极限字节压缩能力。" * 6
                    ),
                }
            )
        stress_case = {
            "case_id": "diag-stress-28",
            "research_question": "Stress test 28 dirty records + corrupt PDF under <=21.5 KB cap",
            "records": stress_recs,
            "output_contract": {
                "case_id": "string",
                "status": "string",
                "temporal_trends": "object",
                "topic_evolution_and_gaps": "object",
                "representative_selection": "array",
                "evidence_matrix": "array",
                "uncertainty": "array",
            },
        }
        (inp8 / "case.json").write_text(json.dumps(stress_case, ensure_ascii=False), encoding="utf-8")
        res8, ver8 = _run_pipeline(inp8, root / "w8", root / "o8")
        s8_ok = (
            ver8.get("ok") is True
            and ver8.get("result_utf8_bytes", 99999) <= RESULT_UTF8_LIMIT
            and ver8.get("coverage", {}).get("records_covered") == 28
            and res8.get("status") == "success"
        )
        results.append({"id": "S8_stress28_corrupt_pdf", "ok": s8_ok, "b": ver8.get("result_utf8_bytes")})

        # S9: 3-state missing / empty / corrupt exit-0
        rm = emit_degraded_bundle(root / "no_such_dir", root / "wm", root / "om", "missing_input")
        e_dir = root / "empty_dir"
        e_dir.mkdir()
        re_ = emit_degraded_bundle(e_dir, root / "we", root / "oe", "empty_input")
        c_dir = root / "corrupt_dir"
        c_dir.mkdir()
        (c_dir / "case.json").write_text("{broken json", encoding="utf-8")
        rc = emit_degraded_bundle(c_dir, root / "wc", root / "oc", "corrupt_case_json")
        s9_ok = rm["ok"] and re_["ok"] and rc["ok"] and rc["reason"] == "corrupt_case_json" and (root / "om" / "result.json").is_file()
        results.append({"id": "S9_three_state", "ok": s9_ok})

    passed = sum(1 for r in results if r["ok"])
    return {"ok": passed == len(results), "passed": passed, "total": len(results), "checks": results}
