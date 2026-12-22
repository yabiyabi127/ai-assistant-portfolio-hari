"""Full-context text PDF extraction with layout ordering and contact redaction."""
import hashlib
import json
import re
import warnings
from pathlib import Path
from urllib.parse import quote

import pymupdf as fitz

ROOT = Path(__file__).resolve().parent
DOCUMENTS_DIR = ROOT / "documents"
PUBLIC_PDF_DIR = ROOT.parent / "public" / "assets" / "pdf"
LOADER_VERSION = "universal-pdf-v9.1-2"
MAX_PDF_BYTES = 20 * 1024 * 1024
MAX_PDF_PAGES = 80


def clean_text(text):
    """Remove common personal contact identifiers before RAG or LLM use."""
    text = re.sub(r"[\w.+-]+@[\w.-]+\.[a-z]{2,}", "[email redacted]", text, flags=re.I)
    text = re.sub(r"(?:\+?62|0)8[0-9\s().-]{8,17}", "[phone redacted]", text)
    text = re.sub(r"https?://\S+", "[link redacted]", text)
    # Some creative PDF layouts split an URL into separate text blocks.
    text = re.sub(r"(?i)(?<![a-z0-9])(?:[a-z0-9_.-]{3,})/(?=\s|$)", "[link fragment redacted]", text)
    return "\n".join(re.sub(r"[ \t]+", " ", line).strip() for line in text.splitlines()).strip()


def _blocks(page):
    """Return each text block once; never silently drop spanning blocks."""
    result = []
    for block in page.get_text("blocks"):
        if len(block) < 5 or not isinstance(block[4], str) or not block[4].strip():
            continue
        x0, y0, x1, y1 = map(float, block[:4])
        result.append({"x0": x0, "y0": y0, "x1": x1, "y1": y1,
                       "text": clean_text(block[4])})
    return [b for b in result if b["text"]]


def _column_split(blocks, page_width):
    """Find an actual gap between two groups of narrow text blocks.

    Do not assume CV dimensions. If evidence is weak, use normal reading order.
    """
    if len(blocks) < 4:
        return None
    # Only consider potential vertical columns. Wide headings span both columns.
    narrow = [b for b in blocks if b["x1"] - b["x0"] < page_width * 0.54]
    if len(narrow) < 4:
        return None
    # Candidate gutters from left/right bounds of blocks, avoiding page edges.
    candidate_splits = set()
    for a in narrow:
        for b in narrow:
            if a is b or b["x0"] <= a["x1"] + 9:
                continue
            split = (a["x1"] + b["x0"]) / 2
            if page_width * .28 <= split <= page_width * .72:
                candidate_splits.add(round(split, 2))
    candidates = []
    for split in candidate_splits:
        left = [b for b in narrow if b["x1"] <= split]
        right = [b for b in narrow if b["x0"] >= split]
        crossing = [b for b in narrow if b["x0"] < split < b["x1"]]
        if len(left) < 2 or len(right) < 2 or crossing:
            continue
        # Must have content on both sides at overlapping heights (true columns).
        parallel = sum(1 for l in left if any(
            max(l["y0"], r["y0"]) < min(l["y1"], r["y1"])
            for r in right))
        if parallel < 2:
            continue
        gap = min(r["x0"] for r in right) - max(l["x1"] for l in left)
        if gap <= 9:
            continue
        candidates.append((parallel * 3 + min(len(left), len(right)) + gap / page_width, split))
    if not candidates:
        return None
    return max(candidates)[1]


def _reading_order(page):
    """Sort all text blocks; use column order only when layout evidence supports it.

    Full-width blocks are written in vertical order. Between them, detected
    left/right columns are read independently; no text block is discarded.
    """
    blocks = _blocks(page)
    if not blocks:
        return []
    width = float(page.rect.width)
    split = _column_split(blocks, width)
    if split is None:
        return sorted(blocks, key=lambda b: (round(b["y0"] / 6), b["x0"], b["y0"]))

    spanning = [b for b in blocks if b["x0"] < split < b["x1"]]
    narrow = [b for b in blocks if b not in spanning]
    spanning.sort(key=lambda b: (b["y0"], b["x0"]))
    result = []
    remaining = narrow[:]
    for header in spanning:
        # Process the column region preceding a full-width heading.
        before = [b for b in remaining if b["y0"] < header["y0"]]
        remaining = [b for b in remaining if b not in before]
        result.extend(_order_region(before, split))
        result.append(header)
    result.extend(_order_region(remaining, split))
    return result


def _order_region(blocks, split):
    left = sorted((b for b in blocks if b["x1"] <= split), key=lambda b: (b["y0"], b["x0"]))
    right = sorted((b for b in blocks if b["x0"] >= split), key=lambda b: (b["y0"], b["x0"]))
    other = [b for b in blocks if b not in left and b not in right]
    # Crossing items are never ignored.
    return left + right + sorted(other, key=lambda b: (b["y0"], b["x0"]))


def pdf_sections(page):
    """Provide an ordered readable stream for an arbitrary text-based PDF page."""
    ordered = _reading_order(page)
    if ordered:
        yield "Page text", "\n".join(b["text"] for b in ordered)



def load_full_knowledge():
    """Read every page once at startup; no chunks or ranking."""
    docs = []
    for path in sorted(DOCUMENTS_DIR.glob("*.pdf")):
        if path.stat().st_size > MAX_PDF_BYTES:
            raise ValueError("PDF too large: " + path.name)
        with fitz.open(path) as pdf:
            if len(pdf) > MAX_PDF_PAGES:
                raise ValueError("PDF has too many pages: " + path.name)
            pages = []
            for i, page in enumerate(pdf, 1):
                text = "\n".join(body for _, body in pdf_sections(page))
                if not text.strip():
                    raise ValueError(f"{path.name} page {i}: no selectable text; provide an OCR-processed PDF")
                pages.append(f"[Page {i}]\n{text}")
        docs.append({"title": path.name, "content": "\n\n".join(pages),
                     "source_type": "pdf", "source_file": path.name, "section": "about"})
    if not docs:
        raise ValueError("Place a text-based CV PDF in backend/documents")
    path = ROOT / "additional_knowledge.json"
    if path.exists():
        data = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(data, dict):
            raise ValueError("additional_knowledge.json must contain an object")
        docs.append({"title": "Additional professional knowledge", "content": clean_text(json.dumps(data, ensure_ascii=False, indent=2)),
                     "source_type": "json", "source_file": path.name, "section": "about"})
    return docs
