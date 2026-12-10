"""Stage 1 - parse a file into structure-aware chunks with page + heading metadata.

Chunk schema (the contract other modules rely on):
    {"chunk_id", "source_file", "page", "heading", "text"}
"""
import re
from pathlib import Path

import config


def _script(mark, inner):
    inner = re.sub(r"\s+", "", inner or "")
    if not inner:
        return ""
    return mark + (inner if re.fullmatch(r"-?[A-Za-z0-9]{1,3}", inner) else f"({inner})")


def clean_markdown(text):
    """Remove PDF-reader markup that is not real content: <sup>/<sub>/<br> tags and picture placeholders."""
    text = re.sub(r"\*{0,2}-{3,}\s*(Start|End) of picture text\s*-{3,}\*{0,2}", " ", text or "", flags=re.I)
    text = re.sub(r"==>\s*picture.*?<==", " ", text, flags=re.I)
    text = re.sub(r"<sup>(.*?)</sup>", lambda m: _script("^", m.group(1)), text, flags=re.I | re.S)  # x<sup>2</sup> -> x^2
    text = re.sub(r"<sub>(.*?)</sub>", lambda m: _script("_", m.group(1)), text, flags=re.I | re.S)  # x<sub>i</sub> -> x_i
    text = re.sub(r"</?(sup|sub|br)\s*/?>", " ", text, flags=re.I)
    return re.sub(r"[ \t]{2,}", " ", text)


def _no_ocr(*args, **kwargs):
    return None


def parse_pdf(path):
    """Return [(page_number, markdown)]. PyMuPDF4LLM is light enough for an 8 GB CPU laptop
    and keeps headings/tables as Markdown. (Docling can be swapped in here on Colab.)"""
    try:
        import pymupdf4llm
    except ImportError as e:
        raise RuntimeError("Missing dependency: pip install pymupdf4llm") from e
    try:
        pages = pymupdf4llm.to_markdown(str(path), page_chunks=True)
    except Exception:
        # pymupdf4llm runs its own OCR on pictures when RapidOCR is installed and can crash on a figure
        # without text. Retry with that built-in OCR switched off; empty pages are still read by ocr_empty_pages.
        pages = pymupdf4llm.to_markdown(str(path), page_chunks=True, ocr_function=_no_ocr)
    out = [(i + 1, clean_markdown(p.get("text", ""))) for i, p in enumerate(pages)]
    return ocr_empty_pages(path, out)


_OCR_ENGINE = []


def _ocr_image(png_bytes):
    """Text from one page image with RapidOCR (small ONNX models, CPU). '' if it is not installed."""
    if not _OCR_ENGINE:
        try:
            from rapidocr_onnxruntime import RapidOCR
            _OCR_ENGINE.append(RapidOCR())
        except ImportError:
            _OCR_ENGINE.append(None)
    if _OCR_ENGINE[0] is None:
        return ""
    out = _OCR_ENGINE[0](png_bytes)
    result = out[0] if out else None
    return "\n".join(line[1] for line in (result or []))


def ocr_empty_pages(path, pages, ocr=None):
    """Scanned pages come out of the PDF reader with (almost) no text. OCR only those, one page at a
    time (low RAM), at most OCR_MAX_PAGES per file. Normal pages are never touched."""
    empty = [n for n, text in pages if len((text or "").strip()) < 25]
    if not empty or not config.OCR:
        return pages
    ocr = ocr or _ocr_image
    try:
        try:
            import pymupdf  # PyMuPDF, installed together with pymupdf4llm
        except ImportError:
            import fitz as pymupdf
        doc = pymupdf.open(str(path))
    except Exception:
        return pages
    done = {}
    try:
        for n in empty[:config.OCR_MAX_PAGES]:
            png = doc[n - 1].get_pixmap(dpi=config.OCR_DPI).tobytes("png")
            try:
                text = ocr(png)
            except Exception:  # one unreadable page must not reject the whole file
                continue
            if text.strip():
                done[n] = text
    finally:
        doc.close()
    return [(n, done.get(n, text)) for n, text in pages]


def parse_txt(path):
    return [(1, Path(path).read_text(encoding="utf-8", errors="ignore"))]


def _split_long(text, size, overlap):
    out, start = [], 0
    while start < len(text):
        end = min(start + size, len(text))
        if end < len(text):
            cut = max(text.rfind(". ", start, end), text.rfind("\n", start, end))
            if cut > start + size // 2:
                end = cut + 1
        out.append(text[start:end].strip())
        if end >= len(text):
            break
        start = max(end - overlap, start + 1)
    return [o for o in out if o]


def chunk_pages(pages, source_file):
    """Split along headings first, then by size. A chunk never crosses a page boundary,
    so every citation has an exact page number."""
    chunks, heading = [], ""

    def add(parts, page, head):
        text = "\n\n".join(parts).strip()
        if len(text) < 20:
            return
        chunks.append({
            "chunk_id": f"{source_file}::p{page}::{len(chunks)}",
            "source_file": source_file,
            "page": page,
            "heading": head,
            "text": text,
        })

    for page, md in pages:
        buf, size = [], 0
        for block in re.split(r"\n\s*\n", md or ""):
            block = block.strip()
            if not block:
                continue
            if block.startswith("#"):
                add(buf, page, heading)
                buf, size = [], 0
                lines = block.splitlines()
                heading = lines[0].lstrip("#").strip()
                block = "\n".join(lines[1:]).strip()
                if not block:
                    continue
            pieces = _split_long(block, config.CHUNK_CHARS, config.CHUNK_OVERLAP) \
                if len(block) > config.CHUNK_CHARS else [block]
            for piece in pieces:
                if buf and size + len(piece) > config.CHUNK_CHARS:
                    add(buf, page, heading)
                    buf, size = [], 0
                buf.append(piece)
                size += len(piece)
        add(buf, page, heading)
    return chunks


def ingest_file(path):
    path = Path(path)
    ext = path.suffix.lower()
    if ext == ".pdf":
        pages = parse_pdf(path)
    elif ext in (".txt", ".md"):
        pages = parse_txt(path)
    else:
        raise ValueError(f"Unsupported file type: {ext}")
    return chunk_pages(pages, path.name)
