"""Project dossiers on disk: one folder per lot with its documents and evaluation settings.

Layout (under the data root, gitignored because documents are private)::

    data/dossiers/<slug>/
        dossier.yaml          # metadata, land options, facts, questions, saved scenarios
        docs/                 # files uploaded from the viewer
        <anything else>       # files copied by hand (plans, PDFs...) are listed too
        _derived/             # outputs computed from the documents (DXF, survey layers)

Files dropped into the folder by hand are picked up on the next listing: the YAML only
keeps optional notes about them, never a required index. Everything here is market-agnostic.
"""

from __future__ import annotations

import hashlib
import mimetypes
import re
import unicodedata
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field

ROOT = Path(__file__).resolve().parents[2] / "data" / "dossiers"
META = "dossier.yaml"
DERIVED = "_derived"
CHAT = "_chat"  # project chat conversations (core.api.chat)
UPLOADS = "docs"
MAX_UPLOAD_BYTES = 200 * 1024 * 1024
SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")

Status = Literal["observed", "estimated", "unverified", "owner"]

KIND_BY_EXT = {
    ".dwg": "cad",
    ".dxf": "cad",
    ".pdf": "pdf",
    ".md": "report",
    ".txt": "text",
    ".json": "data",
    ".geojson": "geo",
    ".kml": "geo",
    ".kmz": "geo",
    ".yaml": "data",
    ".yml": "data",
    ".csv": "data",
    ".xlsx": "sheet",
    ".xls": "sheet",
    ".docx": "doc",
    ".doc": "doc",
    ".png": "image",
    ".jpg": "image",
    ".jpeg": "image",
    ".webp": "image",
    ".gif": "image",
    ".tif": "image",
    ".tiff": "image",
}


class DossierError(ValueError):
    """Bad slug, missing dossier or unsafe path."""


class LandOption(BaseModel):
    """One way to count the land of the project (a scope: lot alone, lot + neighbour...)."""

    key: str = Field(..., max_length=40)
    label: str = Field(..., max_length=160)
    gross_m2: float = Field(..., gt=0)
    free_m2: float = Field(..., ge=0)
    usable_share: float | None = Field(None, ge=0, le=1)
    steep_share: float | None = Field(None, ge=0, le=1)
    status: Status = "estimated"
    source: str = Field("", max_length=400)


class Fact(BaseModel):
    """A labelled fact shown next to the evaluator (zoning, area, price evidence...)."""

    label: str = Field(..., max_length=160)
    value: str = Field(..., max_length=600)
    status: Status = "unverified"
    source: str = Field("", max_length=400)


class Dossier(BaseModel):
    """Contents of ``dossier.yaml``."""

    slug: str
    name: str = Field(..., max_length=160)
    market: str = "co_manizales"
    currency: str = "COP"
    location: str = Field("", max_length=300)
    summary: str = Field("", max_length=4000)
    site_ids: list[str] = Field(default_factory=list)
    report: str | None = None  # relative path of the main report (markdown)
    land_options: list[LandOption] = Field(default_factory=list)
    facts: list[Fact] = Field(default_factory=list)
    questions: list[str] = Field(default_factory=list)
    defaults: dict[str, Any] = Field(default_factory=dict)  # model inputs that override presets
    scenarios: dict[str, dict[str, Any]] = Field(default_factory=dict)
    file_notes: dict[str, str] = Field(default_factory=dict)
    created_at: str = ""
    updated_at: str = ""


def now() -> str:
    """ISO timestamp (UTC, seconds)."""
    return datetime.now(UTC).isoformat(timespec="seconds")


def slugify(name: str) -> str:
    """'Hacienda Guadalajara' -> 'hacienda-guadalajara'."""
    s = unicodedata.normalize("NFKD", name).encode("ascii", "ignore").decode().lower()
    s = re.sub(r"[^a-z0-9]+", "-", s).strip("-")[:60]
    return s or "proyecto"


class DossierStore:
    """File-system store. ``root`` is configurable for tests."""

    def __init__(self, root: Path = ROOT) -> None:
        self.root = Path(root)

    # ------------------------------------------------------------------ paths
    def folder(self, slug: str) -> Path:
        if not SLUG_RE.match(slug or ""):
            raise DossierError(f"Invalid dossier id: {slug!r}")
        return self.root / slug

    def safe_path(self, slug: str, rel: str) -> Path:
        """Resolve a relative file path inside a dossier; refuses anything outside it."""
        base = self.folder(slug).resolve()
        p = (base / rel).resolve()
        if base not in p.parents and p != base:
            raise DossierError("Path outside the dossier")
        return p

    # ------------------------------------------------------------------ metadata
    def exists(self, slug: str) -> bool:
        return (self.folder(slug) / META).is_file()

    def list(self) -> list[Dossier]:
        """Every dossier, including folders that have files but no ``dossier.yaml`` yet."""
        if not self.root.is_dir():
            return []
        out = []
        for d in sorted(self.root.iterdir()):
            if d.is_dir() and SLUG_RE.match(d.name):
                out.append(self.get(d.name))
        return out

    def get(self, slug: str) -> Dossier:
        folder = self.folder(slug)
        meta = folder / META
        if meta.is_file():
            raw = yaml.safe_load(meta.read_text(encoding="utf-8")) or {}
            raw["slug"] = slug
            return Dossier(**raw)
        if folder.is_dir():  # files copied by hand, no metadata yet
            return Dossier(slug=slug, name=slug.replace("-", " ").title())
        raise DossierError(f"Dossier {slug!r} not found")

    def save(self, d: Dossier) -> Dossier:
        folder = self.folder(d.slug)
        folder.mkdir(parents=True, exist_ok=True)
        d.updated_at = now()
        if not d.created_at:
            d.created_at = d.updated_at
        data = d.model_dump(exclude={"slug"}, exclude_none=True)
        (folder / META).write_text(
            yaml.safe_dump(data, allow_unicode=True, sort_keys=False, width=100), encoding="utf-8"
        )
        return d

    def create(self, name: str, market: str, currency: str, slug: str | None = None) -> Dossier:
        slug = slug or slugify(name)
        if self.exists(slug):
            raise DossierError(f"Dossier {slug!r} already exists")
        return self.save(Dossier(slug=slug, name=name, market=market, currency=currency))

    # ------------------------------------------------------------------ files
    def files(self, slug: str) -> list[dict[str, Any]]:
        """Documents of a dossier (everything except metadata and derived outputs)."""
        folder = self.folder(slug)
        if not folder.is_dir():
            raise DossierError(f"Dossier {slug!r} not found")
        notes = self.get(slug).file_notes
        out = []
        for p in sorted(folder.rglob("*")):
            rel = p.relative_to(folder).as_posix()
            if not p.is_file() or rel == META or rel.startswith((DERIVED + "/", CHAT + "/")):
                continue
            if p.name.startswith((".", "~$")):
                continue
            st = p.stat()
            ext = p.suffix.lower()
            out.append(
                {
                    "path": rel,
                    "name": p.name,
                    "kind": KIND_BY_EXT.get(ext, "other"),
                    "ext": ext,
                    "bytes": st.st_size,
                    "modified": datetime.fromtimestamp(st.st_mtime, UTC).isoformat(
                        timespec="seconds"
                    ),
                    "mime": mimetypes.guess_type(p.name)[0] or "application/octet-stream",
                    "note": notes.get(rel, ""),
                    "processed": (self.derived_dir(slug, rel) / "summary.json").is_file(),
                }
            )
        return out

    def add_file(self, slug: str, filename: str, data: bytes) -> dict[str, Any]:
        """Store an upload in ``docs/`` (never overwrites: adds a numeric suffix)."""
        if len(data) > MAX_UPLOAD_BYTES:
            raise DossierError("File too large (max 200 MB)")
        if not self.folder(slug).is_dir():
            raise DossierError(f"Dossier {slug!r} not found")
        clean = Path(filename).name.strip().replace("\x00", "")
        if not clean or clean in (META,) or clean.startswith("."):
            raise DossierError("Invalid file name")
        target = self.safe_path(slug, f"{UPLOADS}/{clean}")
        target.parent.mkdir(parents=True, exist_ok=True)
        stem, ext, n = target.stem, target.suffix, 1
        while target.exists():
            n += 1
            target = target.with_name(f"{stem} ({n}){ext}")
        target.write_bytes(data)
        return {
            "path": target.relative_to(self.folder(slug)).as_posix(),
            "bytes": len(data),
            "sha1": hashlib.sha1(data).hexdigest(),  # noqa: S324 - identity, not security
        }

    def derived_dir(self, slug: str, rel: str) -> Path:
        """Folder for outputs computed from one document."""
        key = re.sub(r"[^A-Za-z0-9._-]+", "_", rel)[:120]
        return self.folder(slug) / DERIVED / key

    def layers(self, slug: str) -> list[dict[str, Any]]:
        """GeoJSON layers produced from the documents (survey slopes, contours, boundaries)."""
        base = self.folder(slug) / DERIVED
        if not base.is_dir():
            return []
        out = []
        for p in sorted(base.rglob("*.geojson")):
            out.append(
                {
                    "path": p.relative_to(self.folder(slug)).as_posix(),
                    "source": p.parent.name,
                    "layer": p.stem,
                    "bytes": p.stat().st_size,
                }
            )
        return out
