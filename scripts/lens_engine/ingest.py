"""Corpus ingestion, date-caliber normalization, screening, and deduplication."""

from __future__ import annotations

import csv
import hashlib
import json
import re
from dataclasses import dataclass, field
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any

YEAR_RE = re.compile(r"\b(19\d{2}|20[0-3]\d)\b")
DOI_RE = re.compile(r"\b(10\.\d{4,9}/[-._;()/:A-Za-z0-9]+)\b")
PREPRINT_HINT_RE = re.compile(r"\b(preprint|arxiv|biorxiv|medrxiv|chemrxiv|ssrn|working paper)\b", re.I)
ONLINE_HINT_RE = re.compile(r"\b(online first|epub|ahead of print|early access|accepted manuscript)\b", re.I)
BIB_ENTRY_RE = re.compile(r"@(\w+)\s*\{\s*([^,\s]+)\s*,(.*?)(?=\n\s*@|\Z)", re.S)
BIB_FIELD_RE = re.compile(r"(\w+)\s*=\s*(?:\{((?:[^{}]|\{[^{}]*\})*)\}|\"([^\"]*)\"|(\d{4}))", re.S)
IGNORED_EXTS = {".pyc", ".pyo", ".png", ".jpg", ".jpeg", ".gif", ".svg", ".zip", ".tar", ".gz"}
WIN_PATH_RE = re.compile(r"[A-Za-z]:\\(?:[^\s\"'<>|,;{}\[\]]+\\?)*")


def sanitize_path_text(text: str) -> str:
    """Replace any Windows drive path with a neutral basename/input placeholder."""
    if not text or (":\\" not in text and ":/" not in text):
        return text
    cleaned = WIN_PATH_RE.sub(lambda m: Path(m.group(0)).name or "input", text)
    cleaned = re.sub(r"[A-Za-z]:/(?:[^\s\"'<>|,;{}\[\]]+/?)*", lambda m: Path(m.group(0)).name or "input", cleaned)
    return cleaned


def scrub_host_paths(obj: Any) -> Any:
    """Recursively strip Windows host absolute paths from JSON-compatible objects."""
    if isinstance(obj, str):
        return sanitize_path_text(obj)
    if isinstance(obj, list):
        return [scrub_host_paths(x) for x in obj]
    if isinstance(obj, dict):
        return {str(k): scrub_host_paths(v) for k, v in obj.items()}
    return obj


@dataclass
class DocItem:
    record_id: str
    title: str
    body: str
    locator: str
    source_file: str
    pub_year: int | None = None
    year_caliber: str = "undated"
    doi: str = ""
    venue: str = ""
    citations: int | None = None
    screening_status: str = "included"
    exclusion_reason: str = ""
    duplicate_of: str = ""
    tags: list[str] = field(default_factory=list)

    def combined_text(self) -> str:
        return f"{self.title}\n{self.body}".strip()


@dataclass
class CorpusBundle:
    case_id: str
    topic: str
    case_path: str
    input_dir: str
    output_contract: dict[str, Any]
    concept_rules: dict[str, list[str]]
    periods_spec: list[str]
    subquestions: list[str]
    screening_protocol: dict[str, Any]
    items: list[DocItem]
    manifest: list[dict[str, Any]]
    errors: list[dict[str, str]]
    uninterpreted_keys: list[str]
    task_excerpt: str = ""
    all_sources_sha256_64hex: bool = False


def _sha64(path: Path) -> str:
    h = hashlib.sha256()
    try:
        with path.open("rb") as fh:
            for chunk in iter(lambda: fh.read(65536), b""):
                h.update(chunk)
        return h.hexdigest()
    except OSError:
        return ""


def _sha16(path: Path) -> str:
    return _sha64(path)[:16]


def _clean_text(raw: Any) -> str:
    if raw is None:
        return ""
    if isinstance(raw, list):
        return " ".join(_clean_text(x) for x in raw if x is not None).strip()
    if isinstance(raw, dict):
        return json.dumps(raw, ensure_ascii=False)
    return re.sub(r"\s+", " ", str(raw)).strip()


def _parse_int(val: Any) -> int | None:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, int):
        return val
    m = re.search(r"-?\d+", str(val))
    return int(m.group(0)) if m else None


def _detect_year_and_caliber(meta: dict[str, Any], text: str, name_hint: str) -> tuple[int | None, str]:
    raw_yr = meta.get("year") or meta.get("pub_year") or meta.get("publication_year")
    year: int | None = None
    if raw_yr is not None:
        m = YEAR_RE.search(str(raw_yr))
        if m:
            year = int(m.group(1))
    caliber_raw = _clean_text(meta.get("date_caliber") or meta.get("year_basis") or meta.get("status") or meta.get("type")).lower()
    if not caliber_raw:
        probe = f"{name_hint} {meta.get('venue', '')} {text[:350]}"
        if PREPRINT_HINT_RE.search(probe):
            caliber_raw = "preprint"
        elif ONLINE_HINT_RE.search(probe):
            caliber_raw = "online"
        elif meta.get("venue") or meta.get("journal"):
            caliber_raw = "published"
    if year is None:
        m_name = YEAR_RE.search(name_hint)
        if m_name:
            year = int(m_name.group(1))
            if not caliber_raw:
                caliber_raw = "filename_inferred"
    if year is None:
        m_date = re.search(r"\b(?:date|year|published)\s*[:=]\s*(19\d{2}|20[0-3]\d)\b", text[:600], re.I)
        if m_date:
            year = int(m_date.group(1))
            if not caliber_raw:
                caliber_raw = "text_extracted"
    if year is None:
        return None, "undated"
    if "preprint" in caliber_raw or "arxiv" in caliber_raw:
        return year, "preprint"
    if "online" in caliber_raw or "epub" in caliber_raw:
        return year, "online"
    if caliber_raw in {"filename_inferred", "text_extracted"}:
        return year, caliber_raw
    return year, "published"


def _doc_from_mapping(obj: dict[str, Any], idx: int, source_file: str, locator: str) -> DocItem:
    rec_id = _clean_text(obj.get("source_id") or obj.get("record_id") or obj.get("id") or f"R{idx + 1}")
    title = _clean_text(obj.get("title") or obj.get("heading") or obj.get("name") or rec_id)
    parts = [
        _clean_text(obj.get("abstract")),
        _clean_text(obj.get("summary")),
        _clean_text(obj.get("content")),
        _clean_text(obj.get("text")),
        _clean_text(obj.get("findings")),
        _clean_text(obj.get("notes")),
        _clean_text(obj.get("limitations")),
    ]
    body = " ".join(p for p in parts if p).strip()
    year, caliber = _detect_year_and_caliber(obj, f"{title}\n{body}", source_file)
    doi = _clean_text(obj.get("doi")).lower()
    if not doi:
        mdoi = DOI_RE.search(f"{title} {body}")
        if mdoi:
            doi = mdoi.group(1).lower().rstrip(".,;)")
    venue = _clean_text(obj.get("venue") or obj.get("journal") or obj.get("conference"))
    citations = _parse_int(obj.get("citations") or obj.get("citation_count") or obj.get("cited_by"))
    raw_tags = obj.get("keywords") or obj.get("tags") or obj.get("concepts") or []
    tags = [_clean_text(t).lower() for t in raw_tags] if isinstance(raw_tags, list) else []
    return DocItem(
        record_id=rec_id,
        title=title,
        body=body,
        locator=locator,
        source_file=source_file,
        pub_year=year,
        year_caliber=caliber,
        doi=doi,
        venue=venue,
        citations=citations,
        tags=[t for t in tags if t],
    )


def _parse_bibtex(text: str, rel_path: str, start_idx: int) -> list[DocItem]:
    items: list[DocItem] = []
    for offset, match in enumerate(BIB_ENTRY_RE.finditer(text)):
        entry_type, key, body = match.group(1).lower(), match.group(2).strip(), match.group(3)
        fields: dict[str, str] = {}
        for fm in BIB_FIELD_RE.finditer(body):
            val = fm.group(2) if fm.group(2) is not None else (fm.group(3) if fm.group(3) is not None else fm.group(4))
            fields[fm.group(1).lower()] = _clean_text(val)
        if entry_type in {"misc", "preprint"} and PREPRINT_HINT_RE.search(body):
            fields.setdefault("date_caliber", "preprint")
        fields.setdefault("id", key)
        items.append(_doc_from_mapping(fields, start_idx + offset, rel_path, f"{rel_path}#{key}"))
    return items


def _parse_markdown(text: str, rel_path: str, idx: int) -> DocItem:
    meta: dict[str, Any] = {}
    body_text = text.strip()
    if body_text.startswith("---"):
        parts = body_text.split("---", 2)
        if len(parts) == 3:
            for line in parts[1].splitlines():
                if ":" in line:
                    k, v = line.split(":", 1)
                    meta[k.strip().lower()] = v.strip().strip("\"'")
            body_text = parts[2].strip()
    title = _clean_text(meta.get("title"))
    for line in body_text.splitlines():
        s = line.strip()
        if s.startswith("#") and not title:
            title = s.lstrip("#").strip()
        elif re.match(r"^(year|date|doi|venue|journal|status|citations|type)\s*:", s, re.I):
            k, v = s.split(":", 1)
            meta.setdefault(k.strip().lower(), v.strip())
    if not title:
        title = Path(rel_path).stem.replace("_", " ").replace("-", " ")
    meta["title"] = title
    meta["text"] = body_text
    return _doc_from_mapping(meta, idx, rel_path, rel_path)


def _read_pdf_text(path: Path) -> tuple[str, str]:
    try:
        import pypdf  # type: ignore

        reader = pypdf.PdfReader(str(path))
        pages = [page.extract_text() or "" for page in reader.pages[:40]]
        return "\n".join(pages).strip(), ""
    except ImportError:
        pass
    except OSError as exc:
        return "", f"pdf_io_error:{exc}"
    except Exception as exc:  # noqa: BLE001
        return "", f"pypdf_error:{type(exc).__name__}"
    try:
        import fitz  # type: ignore

        doc = fitz.open(str(path))
        pages = [doc[i].get_text() for i in range(min(40, len(doc)))]
        doc.close()
        return "\n".join(pages).strip(), ""
    except ImportError:
        return "", "pdf_parser_unavailable"
    except Exception as exc:  # noqa: BLE001
        return "", f"fitz_error:{type(exc).__name__}"


def _locate_case_file(input_dir: Path, explicit_case: Path | None) -> Path | None:
    if explicit_case and explicit_case.is_file():
        return explicit_case
    for name in ("case.json", "input.json"):
        cand = input_dir / name
        if cand.is_file():
            return cand
    if input_dir.is_file() and input_dir.suffix.lower() == ".json":
        return input_dir
    return None


def _norm_title(title: str) -> str:
    return re.sub(r"[^a-z0-9\u4e00-\u9fff]+", " ", title.lower()).strip()


def _apply_screening_and_dedup(
    items: list[DocItem],
    protocol: dict[str, Any],
    caliber_order: list[str],
    sim_threshold: float,
) -> None:
    min_year = _parse_int(protocol.get("min_year"))
    max_year = _parse_int(protocol.get("max_year"))
    excl_kw = [str(k).lower().strip() for k in (protocol.get("exclude_keywords") or []) if str(k).strip()]
    rank = {c: i for i, c in enumerate(caliber_order)}

    for item in items:
        low = item.combined_text().lower()
        if any(kw in low for kw in excl_kw):
            item.screening_status = "excluded_keyword"
            item.exclusion_reason = "matched exclude_keywords"
        elif item.pub_year is not None and min_year is not None and item.pub_year < min_year:
            item.screening_status = "excluded_year_range"
            item.exclusion_reason = f"year {item.pub_year} < min_year {min_year}"
        elif item.pub_year is not None and max_year is not None and item.pub_year > max_year:
            item.screening_status = "excluded_year_range"
            item.exclusion_reason = f"year {item.pub_year} > max_year {max_year}"

    active = [x for x in items if x.screening_status == "included"]
    active.sort(key=lambda d: (rank.get(d.year_caliber, 9), -(d.citations or 0), d.record_id))
    kept: list[DocItem] = []
    for cand in active:
        cnorm = _norm_title(cand.title)
        dup_target = ""
        for prev in kept:
            if cand.doi and prev.doi and cand.doi == prev.doi:
                dup_target = prev.record_id
                break
            if len(cnorm) >= 14:
                pnorm = _norm_title(prev.title)
                if SequenceMatcher(None, cnorm, pnorm).ratio() >= sim_threshold:
                    dup_target = prev.record_id
                    break
        if dup_target:
            cand.screening_status = "duplicate"
            cand.duplicate_of = dup_target
            cand.exclusion_reason = f"duplicate_of:{dup_target}"
        else:
            if cand.pub_year is None:
                cand.screening_status = "borderline_needs_review"
                cand.exclusion_reason = "missing_publication_year_excluded_from_annual_series"
            kept.append(cand)


def _ingest_source_file(path: Path, rel: str, start_idx: int, errors: list[dict[str, str]]) -> list[DocItem]:
    ext = path.suffix.lower()
    if ext == ".json":
        try:
            payload = json.loads(path.read_text(encoding="utf-8", errors="replace"))
        except (OSError, json.JSONDecodeError) as exc:
            errors.append({"stage": "ingest", "file": rel, "message": str(exc)})
            return []
        rows = payload if isinstance(payload, list) else (
            payload.get("records") or payload.get("papers") or payload.get("items") or [payload]
        )
        return [
            _doc_from_mapping(row, start_idx + i, rel, f"{rel}#{i}")
            for i, row in enumerate(rows)
            if isinstance(row, dict)
        ]
    if ext == ".bib":
        return _parse_bibtex(path.read_text(encoding="utf-8", errors="replace"), rel, start_idx)
    if ext == ".csv":
        out: list[DocItem] = []
        with path.open("r", encoding="utf-8", errors="replace", newline="") as fh:
            for i, row in enumerate(csv.DictReader(fh)):
                out.append(_doc_from_mapping(dict(row), start_idx + i, rel, f"{rel}#row{i + 1}"))
        return out
    if ext == ".pdf":
        text, err = _read_pdf_text(path)
        if err:
            errors.append({"stage": "ingest_pdf", "file": rel, "message": err})
            return [_doc_from_mapping({"title": path.stem, "notes": f"PDF read note: {err}"}, start_idx, rel, rel)]
        return [_parse_markdown(text, rel, start_idx)]
    return [_parse_markdown(path.read_text(encoding="utf-8", errors="replace"), rel, start_idx)]


def load_corpus(input_dir: Path, policy: dict[str, Any], explicit_case: Path | None = None) -> CorpusBundle:
    errors: list[dict[str, str]] = []
    manifest: list[dict[str, Any]] = []
    source_hashes64: list[str] = []
    root = explicit_case.parent if (explicit_case and explicit_case.is_file() and not input_dir.is_dir()) else input_dir
    case_path = _locate_case_file(root, explicit_case)
    raw_case: dict[str, Any] = {}
    if case_path and case_path.is_file():
        try:
            raw_case = json.loads(case_path.read_text(encoding="utf-8", errors="replace"))
            if not isinstance(raw_case, dict):
                errors.append({"stage": "case_load", "file": str(case_path.name), "message": "case JSON is not an object"})
                raw_case = {}
        except (OSError, json.JSONDecodeError) as exc:
            errors.append({"stage": "case_load", "file": str(case_path.name), "message": str(exc)})
        h64 = _sha64(case_path)
        source_hashes64.append(h64)
        manifest.append({"file": case_path.name, "sha256_16": h64[:16], "bytes": case_path.stat().st_size})
    elif root.exists():
        errors.append({"stage": "case_load", "file": "/input", "message": "no case.json or input.json found"})

    known_keys = {
        "case_id", "id", "topic", "research_question", "question", "title", "note", "notes",
        "records", "papers", "items", "literature", "sources", "corpus",
        "output_contract", "screening_protocol", "concept_rules", "periods", "subquestions",
    }
    uninterpreted = sorted(k for k in raw_case.keys() if k not in known_keys)

    case_id = _clean_text(raw_case.get("case_id") or raw_case.get("id") or root.name or "unknown_case")
    topic = _clean_text(
        raw_case.get("research_question") or raw_case.get("topic") or raw_case.get("question") or raw_case.get("title")
    )
    output_contract = raw_case.get("output_contract") if isinstance(raw_case.get("output_contract"), dict) else {}
    protocol = raw_case.get("screening_protocol") if isinstance(raw_case.get("screening_protocol"), dict) else {}
    concept_rules = raw_case.get("concept_rules") if isinstance(raw_case.get("concept_rules"), dict) else {}
    periods_spec = [str(p) for p in (raw_case.get("periods") or []) if str(p).strip()]
    subquestions = [str(q) for q in (raw_case.get("subquestions") or []) if str(q).strip()]

    items: list[DocItem] = []
    inline_records = (
        raw_case.get("records")
        or raw_case.get("papers")
        or raw_case.get("items")
        or raw_case.get("literature")
        or []
    )
    case_label = case_path.name if case_path else "case.json"
    if isinstance(inline_records, list):
        for i, rec in enumerate(inline_records):
            if isinstance(rec, dict):
                items.append(_doc_from_mapping(rec, len(items), case_label, f"/records/{i}"))

    max_files = int(policy.get("limits", {}).get("max_manifest_files", 200))
    task_excerpt = ""
    if root.exists() and root.is_dir():
        task_md = root / "task.md"
        if task_md.is_file():
            task_excerpt = task_md.read_text(encoding="utf-8", errors="replace").strip()[:800]
            if not topic:
                first_line = task_excerpt.splitlines()[0].lstrip("#").strip() if task_excerpt else ""
                topic = first_line[:220]
            h64_t = _sha64(task_md)
            source_hashes64.append(h64_t)
            manifest.append({"file": "task.md", "sha256_16": h64_t[:16], "bytes": task_md.stat().st_size})
        source_dirs = [d for d in (root / "sources", root / "materials", root / "papers") if d.is_dir()]
        scanned = 0
        for sdir in source_dirs:
            for fpath in sorted(sdir.rglob("*")):
                if not fpath.is_file() or fpath.suffix.lower() in IGNORED_EXTS or scanned >= max_files:
                    continue
                scanned += 1
                rel = fpath.relative_to(root).as_posix()
                h64_f = _sha64(fpath)
                source_hashes64.append(h64_f)
                manifest.append({"file": rel, "sha256_16": h64_f[:16], "bytes": fpath.stat().st_size})
                items.extend(_ingest_source_file(fpath, rel, len(items), errors))

    dedup_cfg = policy.get("deduplication", {})
    caliber_order = list(dedup_cfg.get("prefer_caliber_order") or ["published", "online", "preprint", "undated"])
    sim_threshold = float(dedup_cfg.get("title_similarity_threshold", 0.88))
    _apply_screening_and_dedup(items, protocol, caliber_order, sim_threshold)

    return CorpusBundle(
        case_id=case_id,
        topic=topic,
        case_path=case_label if case_path else "",
        input_dir="/input",
        output_contract=output_contract,
        concept_rules={str(k): [str(a).lower() for a in v] for k, v in concept_rules.items() if isinstance(v, list)},
        periods_spec=periods_spec,
        subquestions=subquestions,
        screening_protocol=protocol,
        items=items,
        manifest=manifest,
        errors=scrub_host_paths(errors),
        uninterpreted_keys=uninterpreted,
        task_excerpt=sanitize_path_text(task_excerpt),
        all_sources_sha256_64hex=bool(source_hashes64) and all(bool(re.fullmatch(r"[0-9a-f]{64}", h)) for h in source_hashes64),
    )
