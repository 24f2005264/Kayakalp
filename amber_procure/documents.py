"""Load source documents with line numbers, and check that quotes really exist.

The model only ever sees documents rendered as `[doc_id L<n>] text`, and must cite
doc_id + line + a verbatim quote. `verify()` then checks the quote against the
file. A quote that is not found is marked unverified and lowers confidence, so a
made-up source can never pass as a real one.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path

from .schemas import SourceRef

_NORM_STRIP = re.compile(r"[\*`#|_>]+")
_WS = re.compile(r"\s+")


def _norm(text: str) -> str:
    text = text.replace("’", "'").replace("“", '"').replace("”", '"')
    text = text.replace("–", "-").replace("—", "-")
    text = _NORM_STRIP.sub(" ", text.lower())
    return _WS.sub(" ", text).strip()


@dataclass
class Document:
    doc_id: str
    path: str
    lines: list[str]
    pages: list[int] = field(default_factory=list)  # page number per line (PDF only)

    def render(self) -> str:
        """Text the model sees: every non-empty line tagged with its id and number."""
        out = []
        for i, line in enumerate(self.lines, start=1):
            if not line.strip():
                continue
            page = f" p{self.pages[i - 1]}" if self.pages else ""
            out.append(f"[{self.doc_id}{page} L{i}] {line}")
        return "\n".join(out)

    def verify(self, ref: SourceRef | None) -> SourceRef | None:
        """Mark `ref.verified` and correct its line number if the quote is elsewhere."""
        if ref is None:
            return None
        ref.verified = False
        quote = _norm(ref.quote)
        if ref.doc_id != self.doc_id or len(quote) < 3:
            return ref
        normed = [_norm(line) for line in self.lines]
        near = range(max(0, ref.line - 4), min(len(normed), ref.line + 3))
        # Prefer the cited neighbourhood, then anywhere (model got the line wrong);
        # prefer single lines over quotes spanning 2-3 lines, so the line we report
        # is the one the quote starts on.
        for starts in (near, range(len(normed))):
            for width in (1, 2, 3):
                hit = next(
                    (s for s in starts if quote in " ".join(x for x in normed[s : s + width] if x)), None
                )
                if hit is not None:
                    ref.line = hit + 1
                    ref.verified = True
                    break
            if ref.verified:
                break
        if ref.verified and self.pages:
            ref.page = self.pages[ref.line - 1]
        return ref


def load(path: str | Path) -> Document:
    p = Path(path)
    if not p.exists():
        raise FileNotFoundError(f"Document not found: {p}")
    doc_id = p.stem
    if p.suffix.lower() == ".pdf":
        try:
            from pypdf import PdfReader
        except ImportError as e:  # pragma: no cover
            raise RuntimeError("Reading PDFs needs pypdf: pip install pypdf") from e
        lines: list[str] = []
        pages: list[int] = []
        for n, page in enumerate(PdfReader(str(p)).pages, start=1):
            for line in (page.extract_text() or "").splitlines():
                lines.append(line)
                pages.append(n)
        if not any(l.strip() for l in lines):
            raise RuntimeError(f"No text found in {p} (scanned PDF?). OCR it first.")
        return Document(doc_id, str(p), lines, pages)
    text = p.read_text(encoding="utf-8", errors="replace")
    return Document(doc_id, str(p), text.splitlines())


class DocSet:
    """Several documents, looked up by doc_id when verifying references."""

    def __init__(self, docs: list[Document]):
        self.docs = {d.doc_id: d for d in docs}
        if len(self.docs) != len(docs):
            raise ValueError("Two input documents share the same file name; rename one.")

    def verify(self, ref: SourceRef | None) -> SourceRef | None:
        if ref is None:
            return None
        doc = self.docs.get(ref.doc_id)
        if doc is None:
            ref.verified = False
            return ref
        return doc.verify(ref)
