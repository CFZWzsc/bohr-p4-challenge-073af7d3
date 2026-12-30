"""Multi-source closed-corpus ingestion, deduplication, screening, and anchor harvesting."""

from __future__ import annotations

import contextlib
import csv
import difflib
import hashlib
import io
import json
import logging
import re
import shutil
import subprocess
import unicodedata
import warnings
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from enum import Enum
from pathlib import Path
from typing import Any, Callable, Dict, List, NamedTuple, Optional, Sequence, Set, Tuple

try:
    import yaml as _yaml_mod  # type: ignore
except Exception:
    _yaml_mod = None

ASSETS_DIR = Path(__file__).resolve().parents[2] / "assets"
CONTROL_FILENAMES = frozenset({"case.json", "task.md"})
SKIP_DIR_NAMES = frozenset({"__pycache__", ".git", ".svn"})

DOI_RX = re.compile(r"(?i)\b(10\.\d{4,9}/[-._;()/:A-Za-z0-9]+)\b")
URL_RX = re.compile(r"(?i)\bhttps?://[^\s\"'<>)\]]+")
YEAR_RX = re.compile(r"\b(1[89]\d{2}|20\d{2})\b")

RECORD_CONTAINER_KEYS: Tuple[str, ...] = (
    "records",
    "corpus_records",
    "literature_records",
    "papers",
    "documents",
    "literature",
    "sources",
    "items",
    "known_works",
    "prior_works",
    "candidates",
    "search_results",
    "screening_records",
    "bibliography",
    "entries",
)
TOPIC_FIELD_KEYS: Tuple[str, ...] = (
    "research_question",
    "topic",
    "research_topic",
    "question",
    "field",
    "domain",
    "objective",
)
CONCEPT_FIELD_KEYS: Tuple[str, ...] = (
    "concept_rules",
    "theme_rules",
    "concept_groups",
    "synonym_rules",
    "thesaurus",
    "synonyms",
    "hierarchy",
    "term_groups",
)
PERIOD_FIELD_KEYS: Tuple[str, ...] = (
    "periods",
    "period_plan",
    "stages",
    "time_slices",
    "time_windows",
    "year_bins",
    "period_bins",
)
STOPWORDS: Set[str] = {
    "the", "and", "for", "with", "from", "that", "this", "these", "those", "were",
    "was", "are", "has", "have", "been", "into", "about", "using", "used", "based",
    "study", "studies", "paper", "review", "research", "results", "show", "shows",
    "shown", "method", "methods", "analysis", "approach", "data", "model", "models",
    "system", "systems", "under", "between", "across", "high", "low", "new", "novel",
    "performance", "table", "figure", "section", "abstract", "introduction",
    "conclusion", "also", "can", "may", "not", "but", "over", "than", "more", "less",
    "effect", "effects", "group", "findings", "however", "their", "which", "while",
    "work", "works", "cell", "cells", "primary", "patients", "patient", "samples",
    "sample", "therapy", "therapies", "treatment", "treatments", "clinical",
    "disease", "outcomes", "outcome", "learning",
}


class DateCaliber(str, Enum):
    PUBLISHED_JOURNAL = "published_journal"
    CONFERENCE_PROCEEDINGS = "conference_proceedings"
    ONLINE_FIRST = "online_first"
    REPORTED_UNSPECIFIED = "reported_year_unspecified_basis"
    PREPRINT = "preprint"
    WORKING_MEMO = "working_memo"
    MISSING_UNVERIFIED = "missing_unverified"

    @property
    def canonical_rank(self) -> int:
        order = {
            DateCaliber.PUBLISHED_JOURNAL: 0,
            DateCaliber.CONFERENCE_PROCEEDINGS: 1,
            DateCaliber.ONLINE_FIRST: 2,
            DateCaliber.REPORTED_UNSPECIFIED: 3,
            DateCaliber.PREPRINT: 4,
            DateCaliber.WORKING_MEMO: 5,
            DateCaliber.MISSING_UNVERIFIED: 6,
        }
        return order[self]


class HealthState(str, Enum):
    OK = "ok"
    EMPTY_FILE = "empty_file"
    CORRUPT_PDF = "corrupt_pdf"
    SCANNED_NO_TEXT = "scanned_no_text"
    CORRUPT_JSON = "corrupt_json"
    UNREADABLE = "unreadable"


class SpanSlice(NamedTuple):
    locator: str
    body: str


class QuoteAnchor(NamedTuple):
    locator: str
    quote: str
    score: float


@dataclass
class MaterialDoc:
    source_id: str
    rel_path: str
    ext: str
    size_bytes: int
    sha256: str
    health: HealthState
    health_note: str
    pages: int = 0
    full_text: str = ""
    spans: List[SpanSlice] = field(default_factory=list)
    header_meta: Dict[str, str] = field(default_factory=dict)
    table_rows: List[Dict[str, Any]] = field(default_factory=list)


@dataclass
class BibItem:
    record_id: str
    source_id: str
    source_file: str
    case_locator: str
    title: str
    authors: str
    pub_year: Optional[int]
    year_basis: DateCaliber
    pub_type: str
    venue: str
    doi: str
    citations: Optional[int]
    access_tag: str
    health: HealthState
    abstract_text: str = ""
    key_finding: str = ""
    body_text: str = ""
    source_locator: str = ""
    duplicate_of: str = ""
    version_relation: str = ""
    screening_status: str = "include"
    screening_rules: List[str] = field(default_factory=list)
    screening_reason: str = ""
    tokens: List[str] = field(default_factory=list)
    anchors: List[QuoteAnchor] = field(default_factory=list)
    extra_meta: Dict[str, Any] = field(default_factory=dict)

    @property
    def primary_locator(self) -> str:
        if self.source_locator:
            return self.source_locator
        if self.anchors:
            return self.anchors[0].locator
        return self.case_locator or f"record:{self.record_id}"

    @property
    def searchable_blob(self) -> str:
        parts = [self.title, self.abstract_text, self.key_finding, self.body_text]
        return " ".join(p for p in parts if p).strip()


@dataclass
class CorpusBundle:
    case_id: str
    topic: str
    case_raw: Dict[str, Any]
    task_text: str
    case_error: str
    output_contract: Any
    required_files: List[str]
    subquestions: List[Dict[str, str]]
    concept_rules: Dict[str, List[str]]
    declared_periods: List[Dict[str, Any]]
    period_source: str
    screening_protocol: Dict[str, Any]
    materials: List[MaterialDoc]
    records: List[BibItem]
    manifest: List[Dict[str, Any]]
    observed_dois: Set[str]
    observed_urls: Set[str]


def load_compass_policy() -> Dict[str, Any]:
    path = ASSETS_DIR / "compass_policy.json"
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
        return obj if isinstance(obj, dict) else {}
    except Exception:
        return {}


def load_fallback_concepts() -> Dict[str, List[str]]:
    path = ASSETS_DIR / "concept_aliases.json"
    out: Dict[str, List[str]] = {}
    try:
        obj = json.loads(path.read_text(encoding="utf-8"))
    except Exception:
        return out
    for fam in obj.get("concept_families") or []:
        if not isinstance(fam, dict):
            continue
        canon = normalize_whitespace(str(fam.get("canonical") or "")).lower()
        aliases = [normalize_whitespace(str(a)).lower() for a in (fam.get("aliases") or []) if str(a).strip()]
        if canon and aliases:
            out[canon] = list(dict.fromkeys([canon] + aliases))
    return out


def normalize_whitespace(raw: Any) -> str:
    if raw is None:
        return ""
    if not isinstance(raw, str):
        raw = str(raw)
    return re.sub(r"\s+", " ", unicodedata.normalize("NFKC", raw)).strip()


def flatten_text(val: Any) -> str:
    if val is None:
        return ""
    if isinstance(val, str):
        return normalize_whitespace(val)
    if isinstance(val, (int, float, bool)):
        return str(val)
    if isinstance(val, list):
        return normalize_whitespace(" ".join(flatten_text(x) for x in val))
    if isinstance(val, dict):
        return normalize_whitespace(" ".join(flatten_text(v) for v in val.values()))
    return normalize_whitespace(val)


def first_nonempty(mapping: Dict[str, Any], keys: Sequence[str]) -> Any:
    for k in keys:
        v = mapping.get(k)
        if v not in (None, "", [], {}):
            return v
    return None


def decode_gracefully(raw: bytes) -> Tuple[str, str]:
    if raw[:2] in (b"\xff\xfe", b"\xfe\xff"):
        return raw.decode("utf-16", errors="replace"), "utf-16"
    for enc in ("utf-8-sig", "utf-8", "gb18030", "latin-1"):
        try:
            return raw.decode(enc), enc
        except UnicodeDecodeError:
            continue
    return raw.decode("utf-8", errors="replace"), "utf-8-replace"


def file_sha256(path: Path, limit_bytes: Optional[int] = None) -> str:
    digest = hashlib.sha256()
    remaining = limit_bytes
    with path.open("rb") as fh:
        while True:
            chunk_sz = 65536 if remaining is None else min(65536, remaining)
            if chunk_sz <= 0:
                break
            buf = fh.read(chunk_sz)
            if not buf:
                break
            digest.update(buf)
            if remaining is not None:
                remaining -= len(buf)
    return digest.hexdigest()


def trim_verbatim_boundary(text: str, max_utf8: int) -> str:
    """Shorten text at a clean boundary without appending ellipsis so exact-substring match holds."""
    clean = normalize_whitespace(text)
    encoded = clean.encode("utf-8")
    if len(encoded) <= max_utf8:
        return clean
    clipped = encoded[: max(20, max_utf8)]
    while clipped:
        try:
            decoded = clipped.decode("utf-8")
            break
        except UnicodeDecodeError:
            clipped = clipped[:-1]
    else:
        return clean[:20]
    m = re.match(r"^(.+[\s,.;:，。；：])", decoded)
    if m and len(m.group(1).strip()) >= 18:
        return m.group(1).rstrip(" ,;")
    return decoded.rstrip(" ,;")


def clip_prose_utf8(text: str, max_utf8: int) -> str:
    raw = text or ""
    encoded = raw.encode("utf-8")
    if len(encoded) <= max_utf8:
        return raw
    chunk = encoded[: max(6, max_utf8 - 3)]
    while chunk:
        try:
            return chunk.decode("utf-8").rstrip() + "..."
        except UnicodeDecodeError:
            chunk = chunk[:-1]
    return "..."


def parse_valid_year(val: Any) -> Optional[int]:
    if isinstance(val, bool):
        return None
    if isinstance(val, int):
        return val if 1800 <= val <= 2100 else None
    text = flatten_text(val)
    m = YEAR_RX.search(text)
    return int(m.group(1)) if m else None


def parse_optional_int(val: Any) -> Optional[int]:
    if val is None or isinstance(val, bool):
        return None
    if isinstance(val, int):
        return val if val >= 0 else None
    if isinstance(val, float) and val >= 0:
        return int(round(val))
    txt = flatten_text(val)
    m = re.search(r"\b(\d+)\b", txt)
    return int(m.group(1)) if m else None


def canonical_doi(raw: str) -> str:
    cleaned = re.sub(r"(?i)^(?:https?://(?:dx\.)?doi\.org/|doi:\s*)", "", (raw or "").strip())
    return cleaned.rstrip(".,;)>\"'").lower()


def normalized_title_key(title: str) -> str:
    return re.sub(r"[^0-9a-z\u4e00-\u9fff]+", " ", normalize_whitespace(title).lower()).strip()


def extract_index_tokens(text: str, limit: int = 32) -> List[str]:
    lowered = normalize_whitespace(text).lower()
    seen: Set[str] = set()
    ordered: List[str] = []
    for word in re.findall(r"[a-z][a-z0-9\-]{2,}", lowered):
        tok = word.strip("-")
        if len(tok) >= 3 and tok not in STOPWORDS and not tok.isdigit() and tok not in seen:
            seen.add(tok)
            ordered.append(tok)
    for zh_run in re.findall(r"[\u4e00-\u9fff]{2,}", text or ""):
        for idx in range(len(zh_run) - 1):
            bg = zh_run[idx : idx + 2]
            if bg not in seen:
                seen.add(bg)
                ordered.append(bg)
    return ordered[:limit]


def classify_caliber(raw_basis: str, pub_type: str, venue: str, year: Optional[int]) -> DateCaliber:
    if year is None:
        return DateCaliber.MISSING_UNVERIFIED
    sig = f"{raw_basis} {pub_type} {venue}".lower()
    rules: Tuple[Tuple[Tuple[str, ...], DateCaliber], ...] = (
        (("preprint", "arxiv", "biorxiv", "chemrxiv", "medrxiv", "ssrn", "eartharxiv"), DateCaliber.PREPRINT),
        (("online_first", "online first", "early access", "ahead of print", "epub", "in press"), DateCaliber.ONLINE_FIRST),
        (("memo", "working", "internal note", "field note", "technical note", "draft"), DateCaliber.WORKING_MEMO),
        (("conference", "proceedings", "symposium", "workshop", "neurips", "icml", "cvpr", "iclr"), DateCaliber.CONFERENCE_PROCEEDINGS),
        (("published_journal", "print_published", "journal", "article", "nature", "science", "joule", "jacs", "ieee", "published", "formal"), DateCaliber.PUBLISHED_JOURNAL),
    )
    for cues, caliber in rules:
        if any(c in sig for c in cues):
            return caliber
    return DateCaliber.REPORTED_UNSPECIFIED


def _parse_header_fields(text: str) -> Dict[str, str]:
    sample = (text or "")[:4800]
    specs: Tuple[Tuple[str, str], ...] = (
        ("title", r"(?im)^(?:#\s+|title\s*[:=]\s*)(.+)$"),
        ("authors", r"(?im)^(?:authors?|by)\s*[:=]\s*(.+)$"),
        ("year", r"(?im)^(?:year|pub_year|publication_year|date)\s*[:=]\s*(1[89]\d{2}|20\d{2})"),
        ("year_basis", r"(?im)^(?:year_basis|date_basis|publication_stage|stage|pub_type)\s*[:=]\s*(.+)$"),
        ("venue", r"(?im)^(?:journal|venue|conference|preprint_server|source)\s*[:=]\s*(.+)$"),
        ("record_id", r"(?im)^(?:record_id|source_id|paper_id|doc_id|id)\s*[:=]\s*([A-Za-z0-9._-]+)"),
        ("access", r"(?im)^(?:access|permissions?|license|availability)\s*[:=]\s*(.+)$"),
        ("citations", r"(?im)^(?:citations?|cited_by)\s*[:=]\s*(\d+)"),
    )
    meta: Dict[str, str] = {}
    for key, pat in specs:
        m = re.search(pat, sample)
        if m:
            val = normalize_whitespace(m.group(1)).rstrip(".,;")
            if val:
                meta[key] = val
    dm = DOI_RX.search(sample)
    if dm:
        meta["doi"] = dm.group(1).rstrip(".,;)")
    return meta


def _read_pdf_file(path: Path, size: int) -> Tuple[HealthState, str, int, List[SpanSlice], Dict[str, str], List[Dict[str, Any]]]:
    if size == 0:
        return HealthState.EMPTY_FILE, "Zero-byte PDF.", 0, [], {}, []
    try:
        head = path.read_bytes()[:12]
    except OSError as exc:
        return HealthState.UNREADABLE, f"Read error: {exc.__class__.__name__}", 0, [], {}, []
    if not head.startswith(b"%PDF-"):
        return HealthState.CORRUPT_PDF, "Invalid PDF signature (missing %PDF-).", 0, [], {}, []

    # Tier 1: guarded PyMuPDF
    try:
        import fitz  # type: ignore

        try:
            fitz.TOOLS.mupdf_display_errors(False)
            fitz.TOOLS.mupdf_display_warnings(False)
        except Exception:
            pass
        with contextlib.redirect_stderr(io.StringIO()):
            doc = fitz.open(str(path))
            n_pages = len(doc)
            spans = [
                SpanSlice(f"page {idx + 1}", (doc[idx].get_text("text") or "").strip())
                for idx in range(n_pages)
                if (doc[idx].get_text("text") or "").strip()
            ]
            doc.close()
        if n_pages == 0:
            return HealthState.CORRUPT_PDF, "PDF reports 0 pages.", 0, [], {}, []
        if not spans:
            return HealthState.SCANNED_NO_TEXT, f"{n_pages}-page PDF without text layer.", n_pages, [], {}, []
        meta = _parse_header_fields("\n".join(s.body for s in spans[:2]))
        return HealthState.OK, f"Extracted {n_pages} page(s) via PyMuPDF.", n_pages, spans, meta, []
    except Exception:
        pass

    # Tier 2: guarded pypdf / PyPDF2
    prev_lvl = logging.root.manager.disable
    try:
        logging.disable(logging.CRITICAL)
        with warnings.catch_warnings(), contextlib.redirect_stderr(io.StringIO()):
            warnings.simplefilter("ignore")
            try:
                from pypdf import PdfReader  # type: ignore
            except Exception:
                from PyPDF2 import PdfReader  # type: ignore
            reader = PdfReader(str(path))
            n_pages = len(reader.pages)
            spans = []
            for idx, page in enumerate(reader.pages):
                txt = (page.extract_text() or "").strip()
                if txt:
                    spans.append(SpanSlice(f"page {idx + 1}", txt))
        if n_pages == 0:
            return HealthState.CORRUPT_PDF, "PDF reports 0 pages via pypdf.", 0, [], {}, []
        if not spans:
            return HealthState.SCANNED_NO_TEXT, f"{n_pages}-page PDF without text layer.", n_pages, [], {}, []
        meta = _parse_header_fields("\n".join(s.body for s in spans[:2]))
        return HealthState.OK, f"Extracted {n_pages} page(s) via pypdf.", n_pages, spans, meta, []
    except Exception:
        pass
    finally:
        logging.disable(prev_lvl)

    # Tier 3: pdftotext CLI fallback
    bin_path = shutil.which("pdftotext")
    if bin_path:
        try:
            proc = subprocess.run(
                [bin_path, str(path), "-"],
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                timeout=30,
                check=False,
            )
            if proc.returncode == 0:
                txt = proc.stdout.decode("utf-8", errors="replace").strip()
                if txt:
                    pages = [p.strip() for p in txt.split("\f") if p.strip()]
                    spans = [SpanSlice(f"page {i + 1}", p) for i, p in enumerate(pages)]
                    meta = _parse_header_fields("\n".join(pages[:2]))
                    return HealthState.OK, f"Extracted {len(pages)} page(s) via pdftotext.", len(pages), spans, meta, []
                return HealthState.SCANNED_NO_TEXT, "pdftotext returned empty text.", 1, [], {}, []
        except Exception:
            pass

    return HealthState.CORRUPT_PDF, "All offline PDF parsers failed on file.", 0, [], {}, []


def _read_markdown_or_text(path: Path, size: int) -> Tuple[HealthState, str, int, List[SpanSlice], Dict[str, str], List[Dict[str, Any]]]:
    if size == 0:
        return HealthState.EMPTY_FILE, "Empty text file.", 0, [], {}, []
    text, enc = decode_gracefully(path.read_bytes())
    if not text.strip():
        return HealthState.EMPTY_FILE, f"Whitespace-only file ({enc}).", 0, [], {}, []
    spans: List[SpanSlice] = []
    heading = "Top"
    start_line = 1
    acc: List[str] = []
    for lno, ln in enumerate(text.splitlines(), start=1):
        hm = re.match(r"^(#{1,4})\s+(.+)$", ln.strip())
        if hm:
            if acc:
                spans.append(SpanSlice(f"section:{heading} (L{start_line})", "\n".join(acc).strip()))
            heading = hm.group(2).strip()
            start_line = lno
            acc = [ln]
        else:
            acc.append(ln)
    if acc:
        spans.append(SpanSlice(f"section:{heading} (L{start_line})", "\n".join(acc).strip()))
    return HealthState.OK, f"Decoded {enc}", 0, spans, _parse_header_fields(text), []


def _read_bibtex_file(path: Path, size: int) -> Tuple[HealthState, str, int, List[SpanSlice], Dict[str, str], List[Dict[str, Any]]]:
    if size == 0:
        return HealthState.EMPTY_FILE, "Empty BibTeX file.", 0, [], {}, []
    text, enc = decode_gracefully(path.read_bytes())
    if not text.strip():
        return HealthState.EMPTY_FILE, f"Blank BibTeX ({enc}).", 0, [], {}, []
    spans: List[SpanSlice] = []
    rows: List[Dict[str, Any]] = []
    for idx, block in enumerate(re.split(r"(?=@[A-Za-z]+\s*\{)", text), start=1):
        blk = block.strip()
        if not blk.startswith("@"):
            continue
        hm = re.match(r"@([A-Za-z]+)\s*\{\s*([^,\s]+)", blk)
        etype = hm.group(1).lower() if hm else "misc"
        cite_key = hm.group(2).strip() if hm else f"bib_{idx}"
        entry: Dict[str, Any] = {"record_id": cite_key, "pub_type": etype, "raw_snippet": blk}
        for fm in re.finditer(r"([A-Za-z0-9_-]+)\s*=\s*(?:\{([^{}]*)\}|\"([^\"]*)\"|([0-9]+))", blk):
            k = fm.group(1).lower()
            v = normalize_whitespace(fm.group(2) or fm.group(3) or fm.group(4) or "")
            if v:
                entry[k] = v
        rows.append(entry)
        spans.append(SpanSlice(f"bib:@{etype}{{{cite_key}}}", blk))
    return HealthState.OK, f"Parsed {len(rows)} BibTeX record(s) ({enc}).", 0, spans, {}, rows


def _read_delimited_file(path: Path, size: int) -> Tuple[HealthState, str, int, List[SpanSlice], Dict[str, str], List[Dict[str, Any]]]:
    if size == 0:
        return HealthState.EMPTY_FILE, "Empty tabular file.", 0, [], {}, []
    text, enc = decode_gracefully(path.read_bytes())
    if not text.strip():
        return HealthState.EMPTY_FILE, f"Blank table ({enc}).", 0, [], {}, []
    delim = "\t" if path.suffix.lower() == ".tsv" else ","
    rows = [dict(r) for r in csv.DictReader(io.StringIO(text), delimiter=delim)]
    spans = [
        SpanSlice(
            f"table:row {idx}",
            " | ".join(f"{k}={v}" for k, v in row.items() if k is not None and str(v or "").strip()),
        )
        for idx, row in enumerate(rows, start=2)
        if any(str(v or "").strip() for v in row.values())
    ]
    return HealthState.OK, f"Parsed {len(rows)} row(s) ({enc}).", 0, spans, {}, rows


def _read_structured_file(path: Path, size: int) -> Tuple[HealthState, str, int, List[SpanSlice], Dict[str, str], List[Dict[str, Any]]]:
    if size == 0:
        return HealthState.EMPTY_FILE, "Empty structured file.", 0, [], {}, []
    text, enc = decode_gracefully(path.read_bytes())
    if not text.strip():
        return HealthState.EMPTY_FILE, f"Blank structured file ({enc}).", 0, [], {}, []
    parsed: Any = None
    if path.suffix.lower() == ".json":
        try:
            parsed = json.loads(text)
        except Exception as exc:
            return HealthState.CORRUPT_JSON, f"Invalid JSON ({exc.__class__.__name__}).", 0, [SpanSlice("raw:L1", text[:1000])], {}, []
    elif _yaml_mod is not None:
        try:
            parsed = _yaml_mod.safe_load(text)
        except Exception:
            parsed = None
    rows: List[Dict[str, Any]] = []
    meta: Dict[str, str] = {}
    if isinstance(parsed, list) and all(isinstance(x, dict) for x in parsed):
        rows = parsed
    elif isinstance(parsed, dict):
        for key in RECORD_CONTAINER_KEYS:
            val = parsed.get(key)
            if isinstance(val, list) and val and all(isinstance(x, dict) for x in val):
                rows = val
                break
        if not rows:
            meta = {str(k): normalize_whitespace(v) for k, v in parsed.items() if isinstance(v, (str, int, float))}
    return HealthState.OK, f"Parsed structured file ({enc}).", 0, [SpanSlice("structured:root", text.strip())], meta, rows


READER_DISPATCH: Dict[str, Callable[[Path, int], Tuple[HealthState, str, int, List[SpanSlice], Dict[str, str], List[Dict[str, Any]]]]] = {
    ".pdf": _read_pdf_file,
    ".bib": _read_bibtex_file,
    ".csv": _read_delimited_file,
    ".tsv": _read_delimited_file,
    ".json": _read_structured_file,
    ".yaml": _read_structured_file,
    ".yml": _read_structured_file,
}


def _looks_like_bib_node(node: Any, relaxed: bool = False) -> bool:
    if not isinstance(node, dict):
        return False
    low = {str(k).lower() for k in node.keys()}
    if relaxed:
        return bool(low & {"title", "name"}) and bool(
            low & {"title", "name", "abstract", "summary", "key_finding", "year", "pub_year", "date", "doi", "authors", "venue"}
        )
    return bool(low & {"title", "abstract", "key_finding", "year", "pub_year", "doi", "authors"})


def _discover_case_records(case_raw: Dict[str, Any]) -> List[Tuple[str, Dict[str, Any]]]:
    for key in RECORD_CONTAINER_KEYS:
        val = case_raw.get(key)
        if isinstance(val, list) and val and any(_looks_like_bib_node(item, relaxed=True) for item in val):
            return [(f"/{key}/{idx}", item) for idx, item in enumerate(val) if isinstance(item, dict)]

    collected: List[Tuple[str, Dict[str, Any]]] = []

    def _walk(node: Any, ptr: str, depth: int) -> None:
        if depth > 7 or len(collected) >= 2000:
            return
        if isinstance(node, dict):
            if ptr and _looks_like_bib_node(node):
                collected.append((ptr, node))
                return
            for k, v in node.items():
                if k in {"output_contract", "screening_protocol", "concept_rules", "periods"}:
                    continue
                _walk(v, f"{ptr}/{k}", depth + 1)
        elif isinstance(node, list):
            for i, v in enumerate(node):
                _walk(v, f"{ptr}/{i}", depth + 1)

    _walk(case_raw, "", 0)
    return collected


def _extract_concept_rules(case_raw: Dict[str, Any], task_text: str) -> Dict[str, List[str]]:
    rules: Dict[str, List[str]] = {}

    def _ingest_block(block: Any) -> None:
        if isinstance(block, dict):
            for cname, raw_val in block.items():
                canon = normalize_whitespace(cname).lower()
                if not canon:
                    continue
                if isinstance(raw_val, dict):
                    vals = first_nonempty(raw_val, ("terms", "members", "synonyms", "variants", "aliases", "children")) or []
                elif isinstance(raw_val, list):
                    vals = raw_val
                else:
                    vals = [raw_val]
                cleaned = [normalize_whitespace(x).lower() for x in vals if str(x).strip()]
                if cleaned:
                    rules[canon] = list(dict.fromkeys([canon] + cleaned))
        elif isinstance(block, list):
            for item in block:
                if not isinstance(item, dict):
                    continue
                canon = normalize_whitespace(first_nonempty(item, ("concept", "canonical", "theme", "name", "topic", "label")) or "").lower()
                vals = first_nonempty(item, ("terms", "members", "synonyms", "variants", "aliases", "children")) or []
                cleaned = [normalize_whitespace(x).lower() for x in (vals if isinstance(vals, list) else [vals]) if str(x).strip()]
                if canon and cleaned:
                    rules[canon] = list(dict.fromkeys([canon] + cleaned))

    for key in CONCEPT_FIELD_KEYS:
        if isinstance(case_raw.get(key), (dict, list)):
            _ingest_block(case_raw[key])
    for container in ("filters", "protocol", "search_protocol", "screening", "screening_protocol", "themes"):
        sub = case_raw.get(container)
        if isinstance(sub, dict):
            for key in CONCEPT_FIELD_KEYS:
                if isinstance(sub.get(key), (dict, list)):
                    _ingest_block(sub[key])
    if not rules and task_text:
        for chunk in re.findall(r"```(?:json)?\s*(\{.*?\})\s*```", task_text, flags=re.S):
            try:
                parsed = json.loads(chunk)
            except Exception:
                continue
            if isinstance(parsed, dict):
                for key in CONCEPT_FIELD_KEYS:
                    if isinstance(parsed.get(key), (dict, list)):
                        _ingest_block(parsed[key])
    return rules


def _parse_period_specs(raw: Any) -> List[Dict[str, Any]]:
    items = raw if isinstance(raw, list) else [raw]
    parsed: List[Dict[str, Any]] = []
    for elem in items:
        if isinstance(elem, dict):
            lo = parse_valid_year(first_nonempty(elem, ("from", "start", "begin", "year_from", "start_year")))
            hi = parse_valid_year(first_nonempty(elem, ("to", "end", "finish", "year_to", "end_year"))) or lo
            lbl = flatten_text(first_nonempty(elem, ("label", "period", "window", "name", "stage")))
        else:
            txt = flatten_text(elem)
            rm = re.search(r"(1[89]\d{2}|20\d{2})\s*[-–—~至to]+\s*(1[89]\d{2}|20\d{2})", txt, flags=re.I)
            if rm:
                lo, hi = int(rm.group(1)), int(rm.group(2))
                lbl = txt
            else:
                yr = parse_valid_year(txt)
                lo = hi = yr
                lbl = txt
        if lo is not None and hi is not None and lo <= hi:
            parsed.append({"label": lbl or f"{lo}-{hi}", "from": lo, "to": hi})
    parsed.sort(key=lambda x: (x["from"], x["to"]))
    return parsed


def _extract_declared_periods(case_raw: Dict[str, Any], task_text: str) -> Tuple[List[Dict[str, Any]], str]:
    for key in PERIOD_FIELD_KEYS:
        val = case_raw.get(key)
        if isinstance(val, (list, dict, str)) and val:
            bins = _parse_period_specs(val)
            if bins:
                return bins, f"input:case.{key}"
    for line in (task_text or "").splitlines():
        low = line.lower()
        if any(cue in low for cue in ("阶段", "period", "time slice", "时间窗", "时间切片")):
            pairs = [f"{a}-{b}" for a, b in re.findall(r"(1[89]\d{2}|20\d{2})\s*[-–—~至to]+\s*(1[89]\d{2}|20\d{2})", line, flags=re.I)]
            bins = _parse_period_specs(pairs)
            if bins:
                return bins, "input:task.md"
    return [], ""


def _extract_subquestions(case_raw: Dict[str, Any], topic: str) -> List[Dict[str, str]]:
    out: List[Dict[str, str]] = []
    raw_sq = first_nonempty(case_raw, ("subquestions", "sub_questions", "research_subquestions", "questions"))
    if isinstance(raw_sq, list):
        for idx, item in enumerate(raw_sq, start=1):
            if isinstance(item, str) and item.strip():
                out.append({"subquestion_id": f"SQ{idx}", "question": normalize_whitespace(item)})
            elif isinstance(item, dict):
                sqid = flatten_text(first_nonempty(item, ("subquestion_id", "id", "key"))) or f"SQ{idx}"
                qtxt = flatten_text(first_nonempty(item, ("question", "text", "prompt", "description", "title")))
                if qtxt:
                    out.append({"subquestion_id": sqid, "question": qtxt})
    if not out and topic:
        out = [
            {"subquestion_id": "SQ1", "question": f"Temporal trajectory & date-caliber distribution for: {topic}"},
            {"subquestion_id": "SQ2", "question": f"Theme evolution, terminology drift & representative works for: {topic}"},
            {"subquestion_id": "SQ3", "question": f"Unresolved bottlenecks, cross-source conflicts & bounded gaps for: {topic}"},
        ]
    return out


def _extract_screening_protocol(case_raw: Dict[str, Any]) -> Dict[str, Any]:
    proto = first_nonempty(case_raw, ("screening_protocol", "prospective_protocol", "protocol", "search_protocol", "screening", "filters"))
    proto_map = proto if isinstance(proto, dict) else {}

    def _find_year(keys: Sequence[str]) -> Optional[int]:
        for src in (proto_map, case_raw):
            for k in keys:
                yr = parse_valid_year(src.get(k))
                if yr is not None:
                    return yr
        return None

    def _find_str_list(keys: Sequence[str]) -> List[str]:
        for src in (proto_map, case_raw):
            for k in keys:
                v = src.get(k)
                if isinstance(v, list):
                    return [normalize_whitespace(x).lower() for x in v if str(x).strip()]
        return []

    return {
        "min_year": _find_year(("min_year", "year_from", "start_year")),
        "max_year": _find_year(("max_year", "year_to", "end_year")),
        "exclude_types": _find_str_list(("exclude_types", "excluded_types")),
        "exclude_keywords": _find_str_list(("exclude_keywords", "excluded_keywords", "exclude_terms")),
        "required_keywords": _find_str_list(("required_keywords", "inclusion_keywords", "must_include")),
    }


def _segment_body_sentences(text: str, join_pdf_lines: bool) -> List[str]:
    if join_pdf_lines:
        blocks = re.split(r"\n\s*\n", text or "")
        lines: List[str] = []
        for blk in blocks:
            acc = ""
            for ln in (x.strip() for x in blk.splitlines() if x.strip()):
                if re.match(r"(?i)^(?:title|authors?|year|doi|venue|access|abstract|record_id)\s*[:=]", ln):
                    if acc:
                        lines.append(acc)
                        acc = ""
                    lines.append(ln)
                else:
                    acc = f"{acc} {ln}".strip() if acc else ln
            if acc:
                lines.append(acc)
    else:
        lines = [ln.strip() for ln in (text or "").splitlines() if ln.strip()]

    sentences: List[str] = []
    for ln in lines:
        if len(ln) < 14:
            continue
        if len(ln) <= 210 and not join_pdf_lines:
            sentences.append(ln)
        else:
            for part in re.split(r"(?<=[.!?。！？])\s+", ln):
                p = part.strip()
                if 14 <= len(p) <= 260:
                    sentences.append(p)
    return sentences[:60]


def _harvest_record_anchors(rec: BibItem, linked_doc: Optional[MaterialDoc], max_chars: int) -> List[QuoteAnchor]:
    if rec.health != HealthState.OK:
        return []
    spans: List[SpanSlice] = []
    if linked_doc is not None and not linked_doc.table_rows and linked_doc.spans:
        spans = linked_doc.spans
    elif rec.key_finding:
        spans = [SpanSlice(rec.case_locator or f"record:{rec.record_id}", rec.key_finding)]
        if rec.abstract_text:
            spans.append(SpanSlice(rec.case_locator or f"record:{rec.record_id}", rec.abstract_text))
    elif rec.abstract_text:
        spans = [SpanSlice(rec.case_locator or f"record:{rec.record_id}", rec.abstract_text)]
    elif rec.body_text:
        spans = [SpanSlice(rec.case_locator or f"record:{rec.record_id}", rec.body_text)]
    elif rec.title:
        spans = [SpanSlice(rec.case_locator or f"record:{rec.record_id}", rec.title)]

    scored: List[QuoteAnchor] = []
    for sp in spans:
        is_pdf = sp.locator.startswith("page ")
        sents = _segment_body_sentences(sp.body, join_pdf_lines=is_pdf)
        if not sents and sp.body.strip():
            sents = [normalize_whitespace(sp.body)]
        for sent in sents:
            s_trim = sent.lstrip()
            score = 1.0
            if s_trim.startswith("#") or re.match(r"(?i)^(?:title|authors?|year|pub_year|doi|venue|journal|access|version|record_id|source_id)\s*[:=]", s_trim):
                score -= 9.0
            if re.search(r"\d+(?:\.\d+)?\s*(?:%|ms/cm|mv|v|k|c|nm|um|ma|mah|cycles|mpa|wh|kwh|pj|mw|ppm|x|fold|hours?|days?|years?)", s_trim, flags=re.I):
                score += 4.2
            elif re.search(r"\d+(?:\.\d+)?", s_trim):
                score += 1.8
            if re.search(r"(?i)\b(?:however|limitation|fail|fails|failure|conflict|contradict|unresolved|gap|challenge|degrad|fouling|scaling|dissolution|bottleneck|limited|first|introduc|benchmark|future research|remains unclear)\b", s_trim):
                score += 3.2
            if 36 <= len(s_trim) <= 215:
                score += 1.0
            scored.append(QuoteAnchor(sp.locator, trim_verbatim_boundary(s_trim, max_chars), round(score, 2)))

    scored.sort(key=lambda qa: (-qa.score, qa.locator))
    chosen: List[QuoteAnchor] = []
    seen_q: Set[str] = set()
    for qa in scored:
        if qa.score < 0:
            continue
        key = qa.quote.lower()
        if key and key not in seen_q:
            seen_q.add(key)
            chosen.append(qa)
            if len(chosen) >= 2:
                break
    if not chosen and rec.title:
        chosen.append(QuoteAnchor(rec.case_locator or f"record:{rec.record_id}", trim_verbatim_boundary(rec.title, max_chars), 0.5))
    return chosen


def harvest_corpus(input_target: Path, policy: Optional[Dict[str, Any]] = None) -> CorpusBundle:
    """Read case.json, task.md, and all source files under input_target into a reconciled CorpusBundle."""
    pol = policy or load_compass_policy()
    max_quote = int((pol.get("payload_budgets") or {}).get("max_quote_chars", 210))
    max_manifest = int((pol.get("payload_budgets") or {}).get("max_manifest_entries", 200))

    if input_target.is_file():
        case_path = input_target
        input_root = input_target.parent
    else:
        input_root = input_target
        case_path = input_root / "case.json"

    case_raw: Dict[str, Any] = {}
    case_error = ""
    if case_path.is_file():
        try:
            text, _ = decode_gracefully(case_path.read_bytes())
            parsed = json.loads(text)
            if isinstance(parsed, dict):
                case_raw = parsed
            else:
                case_error = "case_root_not_object"
        except Exception as exc:
            case_error = f"corrupt_case_json:{exc.__class__.__name__}"

    task_text = ""
    tpath = input_root / "task.md"
    if tpath.is_file():
        try:
            task_text, _ = decode_gracefully(tpath.read_bytes())
        except OSError:
            task_text = ""

    case_id = flatten_text(first_nonempty(case_raw, ("case_id", "caseId", "id"))) or "unknown"
    topic = flatten_text(first_nonempty(case_raw, TOPIC_FIELD_KEYS))
    if not topic and task_text:
        for ln in task_text.splitlines():
            clean_ln = normalize_whitespace(ln)
            if len(clean_ln) > 10 and not clean_ln.startswith("#"):
                topic = clean_ln
                break

    # Scan files & build manifest
    materials: List[MaterialDoc] = []
    doc_by_rel: Dict[str, MaterialDoc] = {}
    manifest: List[Dict[str, Any]] = []
    observed_dois: Set[str] = set()
    observed_urls: Set[str] = set()

    def _collect_refs(blob: str) -> None:
        if not blob:
            return
        for dm in DOI_RX.finditer(blob):
            observed_dois.add(canonical_doi(dm.group(1)))
        for um in URL_RX.finditer(blob):
            observed_urls.add(um.group(0).lower().rstrip(".,;)>\"'"))

    _collect_refs(json.dumps(case_raw, ensure_ascii=False))
    _collect_refs(task_text)

    if input_root.exists() and input_root.is_dir():
        all_files = sorted(
            (p for p in input_root.rglob("*") if p.is_file() and not any(part in SKIP_DIR_NAMES for part in p.parts)),
            key=lambda p: p.relative_to(input_root).as_posix(),
        )
        seq = 0
        for fpath in all_files:
            rel = fpath.relative_to(input_root).as_posix()
            try:
                sz = fpath.stat().st_size
                sha = file_sha256(fpath, limit_bytes=1048576)
            except OSError:
                continue
            if len(manifest) < max_manifest:
                manifest.append({"path": rel, "bytes": sz, "sha256": sha})
            if rel in CONTROL_FILENAMES or fpath.resolve() == case_path.resolve():
                continue
            seq += 1
            ext = fpath.suffix.lower()
            reader = READER_DISPATCH.get(ext, _read_markdown_or_text)
            health, note, pages, spans, hmeta, trows = reader(fpath, sz)
            full_text = "\n\n".join(s.body for s in spans)
            _collect_refs(full_text)
            doc = MaterialDoc(
                source_id=f"SRC-{seq:02d}",
                rel_path=rel,
                ext=ext or "(none)",
                size_bytes=sz,
                sha256=sha,
                health=health,
                health_note=note,
                pages=pages,
                full_text=full_text,
                spans=spans,
                header_meta=hmeta,
                table_rows=trows,
            )
            materials.append(doc)
            doc_by_rel[rel] = doc

    def _resolve_doc(ref: str) -> Optional[MaterialDoc]:
        if not ref:
            return None
        norm = ref.strip().replace("\\", "/").lstrip("./")
        if norm in doc_by_rel:
            return doc_by_rel[norm]
        low = norm.lower()
        for rpath, mdoc in doc_by_rel.items():
            if rpath.lower() == low or rpath.lower().endswith("/" + low) or Path(rpath).name.lower() == Path(low).name:
                return mdoc
        return None

    # Build raw records from case.json OR multi-record source files
    raw_entries: List[Tuple[str, str, Dict[str, Any]]] = []
    for ptr, rec_obj in _discover_case_records(case_raw):
        raw_entries.append(("case.json", ptr, rec_obj))
    if not raw_entries:
        for mdoc in materials:
            if mdoc.table_rows:
                for idx, row in enumerate(mdoc.table_rows, start=1):
                    raw_entries.append((mdoc.rel_path, f"{mdoc.rel_path}#row{idx}", row))

    used_ids: Set[str] = set()
    covered_docs: Set[str] = set()
    auto_idx = 0

    def _alloc_rid(cand: Any) -> str:
        nonlocal auto_idx
        c = flatten_text(cand)
        if c and c not in used_ids:
            used_ids.add(c)
            return c
        while True:
            auto_idx += 1
            gen = f"REC-{auto_idx:02d}"
            if gen not in used_ids:
                used_ids.add(gen)
                return gen

    records: List[BibItem] = []
    for origin, ptr, item in raw_entries:
        file_ref = flatten_text(first_nonempty(item, ("source_file", "file", "path", "rel_path")))
        linked = _resolve_doc(file_ref) if file_ref else doc_by_rel.get(origin)
        if linked is not None:
            covered_docs.add(linked.rel_path)

        rid = _alloc_rid(first_nonempty(item, ("record_id", "source_id", "paper_id", "id", "cite_key")))
        title = flatten_text(first_nonempty(item, ("title", "name"))) or (linked.header_meta.get("title") if linked else "") or (Path(linked.rel_path).stem if linked else rid)
        authors = flatten_text(first_nonempty(item, ("authors", "author"))) or (linked.header_meta.get("authors") if linked else "")
        pyear = parse_valid_year(first_nonempty(item, ("year", "pub_year", "publication_year", "date", "published")) or (linked.header_meta.get("year") if linked else None))
        ptype = flatten_text(first_nonempty(item, ("pub_type", "type", "publication_stage"))) or "article"
        venue = flatten_text(first_nonempty(item, ("venue", "journal", "conference", "preprint_server"))) or (linked.header_meta.get("venue") if linked else "")
        raw_basis = flatten_text(first_nonempty(item, ("year_basis", "date_basis", "publication_stage"))) or (linked.header_meta.get("year_basis") if linked else "")
        caliber = classify_caliber(raw_basis, ptype, venue, pyear)
        doi = canonical_doi(flatten_text(first_nonempty(item, ("doi", "DOI"))) or (linked.header_meta.get("doi") if linked else ""))
        cites = parse_optional_int(first_nonempty(item, ("citations", "citation_count", "cited_by", "cited_by_count")) or (linked.header_meta.get("citations") if linked else None))
        access = flatten_text(first_nonempty(item, ("access", "access_level", "license"))) or (linked.header_meta.get("access") if linked else "unspecified")

        abstract_txt = flatten_text(first_nonempty(item, ("abstract", "summary")))
        key_finding = flatten_text(first_nonempty(item, ("key_finding", "finding", "main_finding")))
        aux_txt = "\n".join(
            flatten_text(item.get(k))
            for k in ("methods", "limitations", "limitation", "notes", "conflict_note", "raw_snippet")
            if item.get(k)
        )
        linked_body = linked.full_text if (linked is not None and linked.rel_path != origin) else ""
        body = "\n".join(x for x in (abstract_txt, key_finding, aux_txt, linked_body) if x).strip()
        if not doi and body:
            dm = DOI_RX.search(body)
            if dm:
                doi = canonical_doi(dm.group(1))
        if doi:
            observed_dois.add(doi)

        bib = BibItem(
            record_id=rid,
            source_id=linked.source_id if linked is not None else f"SRC-INLINE-{len(records) + 1:02d}",
            source_file=linked.rel_path if linked is not None else origin,
            case_locator=ptr,
            title=title,
            authors=authors,
            pub_year=pyear,
            year_basis=caliber,
            pub_type=ptype,
            venue=venue,
            doi=doi,
            citations=cites,
            access_tag=access,
            health=linked.health if linked is not None else HealthState.OK,
            abstract_text=abstract_txt,
            key_finding=key_finding,
            body_text=body,
            extra_meta={k: item[k] for k in ("duplicate_of", "superseded_by", "supersedes", "stage", "method_family", "subquestion_id") if k in item},
        )
        bib.tokens = extract_index_tokens(f"{bib.title} {bib.searchable_blob}")
        records.append(bib)

    # Materialize remaining standalone source files not already bound to explicit records
    for mdoc in materials:
        if mdoc.rel_path in covered_docs or mdoc.table_rows:
            continue
        hm = mdoc.header_meta
        rid = _alloc_rid(hm.get("record_id"))
        title = hm.get("title") or Path(mdoc.rel_path).stem
        pyear = parse_valid_year(hm.get("year"))
        venue = hm.get("venue", "")
        ptype = hm.get("year_basis") or ("preprint" if "preprint" in mdoc.rel_path.lower() else "article")
        caliber = classify_caliber(hm.get("year_basis", ""), ptype, venue, pyear)
        doi = canonical_doi(hm.get("doi", ""))
        if doi:
            observed_dois.add(doi)
        cites = parse_optional_int(hm.get("citations"))
        bib = BibItem(
            record_id=rid,
            source_id=mdoc.source_id,
            source_file=mdoc.rel_path,
            case_locator=f"file:{mdoc.rel_path}",
            title=title,
            authors=hm.get("authors", ""),
            pub_year=pyear,
            year_basis=caliber,
            pub_type=ptype,
            venue=venue,
            doi=doi,
            citations=cites,
            access_tag=hm.get("access", "unspecified"),
            health=mdoc.health,
            body_text=mdoc.full_text,
        )
        bib.tokens = extract_index_tokens(f"{bib.title} {bib.body_text}")
        records.append(bib)

    # Also match inline-only records to parsed standalone materials by DOI / title when not linked
    for bib in records:
        if bib.source_file != "case.json":
            continue
        tkey = normalized_title_key(bib.title)
        for mdoc in materials:
            if mdoc.health != HealthState.OK or not mdoc.spans:
                continue
            for sp_idx, sp in enumerate(mdoc.spans, start=1):
                pkey = normalized_title_key(sp.body)
                hit = (bib.doi and len(bib.doi) >= 6 and bib.doi in sp.body.lower()) or (
                    len(tkey) >= 10 and (tkey in pkey or difflib.SequenceMatcher(None, tkey, pkey[: max(len(tkey) + 40, 80)]).ratio() >= 0.78)
                )
                if hit:
                    bib.source_file = mdoc.rel_path
                    bib.source_id = mdoc.source_id
                    bib.source_locator = f"{mdoc.source_id}#{sp.locator}"
                    if sp.body not in bib.body_text:
                        bib.body_text = f"{bib.body_text}\n{sp.body}".strip()
                    break
            if bib.source_locator:
                break

    # Deduplicate mirror records (prefer canonical higher DateCaliber rank)
    _deduplicate_records(records)

    # Prospective screening & anchor extraction
    protocol = _extract_screening_protocol(case_raw)
    for bib in records:
        _apply_screening_rules(bib, protocol)
        linked_doc = doc_by_rel.get(bib.source_file)
        bib.anchors = _harvest_record_anchors(bib, linked_doc, max_quote)

    declared_periods, period_source = _extract_declared_periods(case_raw, task_text)
    req_files = [str(x) for x in (case_raw.get("required_files") or []) if isinstance(x, str) and x.strip()]

    return CorpusBundle(
        case_id=case_id,
        topic=topic,
        case_raw=case_raw,
        task_text=task_text,
        case_error=case_error,
        output_contract=case_raw.get("output_contract"),
        required_files=req_files,
        subquestions=_extract_subquestions(case_raw, topic),
        concept_rules=_extract_concept_rules(case_raw, task_text),
        declared_periods=declared_periods,
        period_source=period_source,
        screening_protocol=protocol,
        materials=materials,
        records=records,
        manifest=manifest,
        observed_dois=observed_dois,
        observed_urls=observed_urls,
    )


def _deduplicate_records(records: List[BibItem]) -> None:
    by_id = {r.record_id: r for r in records}
    for r in records:
        dup_ref = flatten_text(r.extra_meta.get("duplicate_of") or r.extra_meta.get("superseded_by"))
        if dup_ref and dup_ref in by_id and dup_ref != r.record_id:
            r.duplicate_of = dup_ref
            r.version_relation = f"declared_duplicate_of:{dup_ref}"

    def _priority_key(rec: BibItem) -> Tuple[int, int, int]:
        return (rec.year_basis.canonical_rank, -(rec.pub_year or 0), records.index(rec))

    doi_buckets: Dict[str, List[BibItem]] = defaultdict(list)
    for r in records:
        if r.doi:
            doi_buckets[r.doi].append(r)
    for grp in doi_buckets.values():
        if len(grp) > 1:
            ranked = sorted(grp, key=_priority_key)
            leader = ranked[0]
            for follower in ranked[1:]:
                if not follower.duplicate_of:
                    follower.duplicate_of = leader.record_id
                    follower.version_relation = f"same_doi_mirror:{leader.record_id}"

    # Normalized title + year exact or >=0.92 fuzzy mirror check
    for idx, left in enumerate(records):
        if left.duplicate_of or len(left.title) < 12:
            continue
        l_norm = normalized_title_key(left.title)
        for right in records[idx + 1 :]:
            if right.duplicate_of or len(right.title) < 12:
                continue
            r_norm = normalized_title_key(right.title)
            exact_same = l_norm == r_norm and left.pub_year == right.pub_year
            fuzzy_same = difflib.SequenceMatcher(None, l_norm, r_norm).ratio() >= 0.92
            if exact_same or fuzzy_same:
                leader, follower = sorted((left, right), key=_priority_key)
                follower.duplicate_of = leader.record_id
                follower.version_relation = f"title_mirror:{leader.record_id}"


def _apply_screening_rules(rec: BibItem, proto: Dict[str, Any]) -> None:
    rules: List[str] = []
    notes: List[str] = []
    status = "include"

    if rec.duplicate_of:
        status = "exclude"
        rules.append("EC_DUPLICATE_MIRROR")
        notes.append(f"Mirror/preprint duplicate of {rec.duplicate_of}; excluded from annual totals without silent deletion.")
    if rec.health != HealthState.OK:
        if status != "exclude":
            status = "borderline_needs_review"
        rules.append(f"QC_SOURCE_{rec.health.value.upper()}")
        notes.append(f"Source unreadable ({rec.health.value}); full-text verification unavailable.")
    if rec.pub_year is None:
        if status == "include":
            status = "borderline_needs_review"
        rules.append("QC_MISSING_YEAR")
        notes.append("No verifiable publication year; retained in audit matrix and excluded from temporal series.")
    else:
        min_y = proto.get("min_year")
        max_y = proto.get("max_year")
        if min_y is not None and rec.pub_year < min_y:
            status = "exclude"
            rules.append(f"EC_BEFORE_WINDOW<{min_y}")
            notes.append(f"Year {rec.pub_year} precedes window start {min_y}.")
        if max_y is not None and rec.pub_year > max_y:
            status = "exclude"
            rules.append(f"EC_AFTER_WINDOW>{max_y}")
            notes.append(f"Year {rec.pub_year} exceeds window end {max_y}.")

    ex_types = set(proto.get("exclude_types") or [])
    if ex_types and rec.pub_type.lower() in ex_types:
        status = "exclude"
        rules.append(f"EC_PUB_TYPE:{rec.pub_type}")
        notes.append(f"Publication type '{rec.pub_type}' excluded by protocol.")

    text_low = f"{rec.title} {rec.searchable_blob[:2200]}".lower()
    for kw in proto.get("exclude_keywords") or []:
        if kw and kw in text_low:
            status = "exclude"
            rules.append(f"EC_OUT_OF_SCOPE:{kw}")
            notes.append(f"Matched protocol exclusion keyword '{kw}'.")
            break

    req_kws = proto.get("required_keywords") or []
    if req_kws and status == "include" and not any(rk in text_low for rk in req_kws):
        status = "borderline_needs_review"
        rules.append("QC_MISSING_REQUIRED_TERM")
        notes.append("Required protocol keywords not found; queued for manual scope check.")

    if not rules:
        rules.append("IC_IN_SCOPE_VERIFIED")
        notes.append("Verified unique record satisfying temporal and scope criteria.")

    rec.screening_status = status
    rec.screening_rules = rules
    rec.screening_reason = " ".join(notes)


def build_screening_flow(records: Sequence[BibItem]) -> Dict[str, int]:
    identified = len(records)
    duplicates = sum(1 for r in records if r.duplicate_of)
    unique = identified - duplicates
    unique_recs = [r for r in records if not r.duplicate_of]
    dated = sum(1 for r in unique_recs if r.pub_year is not None)
    undated = unique - dated
    included = sum(1 for r in unique_recs if r.screening_status == "include")
    excluded_non_dup = sum(1 for r in unique_recs if r.screening_status == "exclude")
    borderline = sum(1 for r in unique_recs if r.screening_status == "borderline_needs_review")
    return {
        "identified": identified,
        "duplicates": duplicates,
        "unique": unique,
        "dated": dated,
        "undated": undated,
        "included": included,
        "excluded_non_duplicate": excluded_non_dup,
        "borderline_review": borderline,
        "prisma_flow_closed": int(
            identified == duplicates + unique
            and unique == dated + undated
            and unique == included + excluded_non_dup + borderline
        ),
    }


def collect_record_token_frequencies(records: Sequence[BibItem]) -> Counter[str]:
    counts: Counter[str] = Counter()
    for r in records:
        if not r.duplicate_of and r.pub_year is not None:
            for tok in set(r.tokens):
                counts[tok] += 1
    return counts
