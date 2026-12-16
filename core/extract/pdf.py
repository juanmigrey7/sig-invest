"""Text and link extraction from PDF files (market-agnostic, pure Python via ``pypdf``).

Scanned PDFs (images only) yield little or no text: ``PdfText.is_scanned`` flags them so the
caller can route them to review / assisted extraction instead of guessing.
"""

from __future__ import annotations

import io
import logging
from dataclasses import dataclass, field

logger = logging.getLogger(__name__)

MIN_CHARS_PER_PAGE = 40


@dataclass
class PdfText:
    """Text per page plus the hyperlinks (URI annotations) found in the file."""

    pages: list[str] = field(default_factory=list)
    links: list[str] = field(default_factory=list)
    encrypted: bool = False
    error: str | None = None

    @property
    def text(self) -> str:
        """All pages joined with form feeds."""
        return "\f".join(self.pages)

    @property
    def is_scanned(self) -> bool:
        """True when the file has pages but (almost) no extractable text."""
        if not self.pages:
            return self.error is None
        chars = sum(len(p.strip()) for p in self.pages)
        return chars < MIN_CHARS_PER_PAGE * len(self.pages)


def is_pdf(content: bytes) -> bool:
    """True when ``content`` starts like a PDF file."""
    return content[:1024].lstrip().startswith(b"%PDF")


def pdf_text(content: bytes) -> PdfText:
    """Extract text and links; never raises on a broken file (``error`` is set instead)."""
    try:
        from pypdf import PdfReader
    except ImportError as exc:  # pragma: no cover - dependency declared in pyproject
        raise RuntimeError("pypdf is required: uv pip install pypdf") from exc
    out = PdfText()
    try:
        reader = PdfReader(io.BytesIO(content))
        if reader.is_encrypted:
            out.encrypted = True
            reader.decrypt("")  # owner-password-only files open with an empty user password
        for page in reader.pages:
            out.pages.append(page.extract_text() or "")
            for annot in page.get("/Annots") or []:
                obj = annot.get_object()
                action = obj.get("/A")
                uri = action.get_object().get("/URI") if action is not None else None
                if uri and str(uri) not in out.links:
                    out.links.append(str(uri))
    except Exception as exc:  # any parser failure is reported in ``error``, not hidden
        out.error = f"{type(exc).__name__}: {exc}"
        logger.warning("pdf extraction failed: %s", out.error)
    return out
