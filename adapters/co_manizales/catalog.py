"""Layer catalogue of the Manizales municipal ArcGIS server (``layers.yaml``)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

HERE = Path(__file__).resolve().parent
LAYERS_FILE = HERE / "layers.yaml"
VOCAB_FILE = HERE / "vocab.yaml"

# Field names that would carry personal data (Ley 1581 de 2012). Matched case-insensitively
# as substrings. A plain "nombre" (name of a stream, a centrality) is allowed; person-name
# variants are not.
PERSONAL_FIELD_PATTERNS = (
    r"pri_nombre",
    r"seg_nombre",
    r"apellido",
    r"documento",
    r"cedula",
    r"\bnit\b",
    r"propietari",
    r"titular",
    r"razon_social",
    r"telefono",
    r"correo",
    r"email",
    r"contratist",
    r"intervento",
    r"tomo",
    r"libro",
)


def personal_fields(fields: list[str]) -> list[str]:
    """Return the field names that look like personal data."""
    return [
        f
        for f in fields
        if any(re.search(p, f, flags=re.IGNORECASE) for p in PERSONAL_FIELD_PATTERNS)
    ]


@dataclass(frozen=True)
class LayerSpec:
    """One catalogued layer."""

    key: str
    service: str
    layer_id: int
    title: str
    theme: str
    fields: list[str]
    plan: str | None = None
    class_field: str | None = None
    fixed_class: str | None = None
    legal_act: str | None = None
    ingest: bool | str = True
    note: str | None = None
    server: str = "MapServer"  # or FeatureServer (hosted layers)
    extra: dict[str, Any] = field(default_factory=dict)

    @property
    def is_overlay(self) -> bool:
        """True for zoning/risk/etc. layers loaded into ``zoning_rule``."""
        return self.ingest is True and self.theme != "parcels"


@dataclass(frozen=True)
class Catalog:
    """All layers plus the server root."""

    services_root: str
    default_legal_act: str
    layers: list[LayerSpec]

    def get(self, key: str) -> LayerSpec:
        """Return the layer with ``key`` or raise ``KeyError``."""
        for layer in self.layers:
            if layer.key == key:
                return layer
        raise KeyError(key)

    def overlays(self) -> list[LayerSpec]:
        """Layers that the zoning provider ingests."""
        return [layer for layer in self.layers if layer.is_overlay]


def load_catalog(path: Path = LAYERS_FILE) -> Catalog:
    """Parse and sanity-check ``layers.yaml``."""
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    known = set(LayerSpec.__dataclass_fields__)
    layers = []
    for item in raw["layers"]:
        kwargs = {k: v for k, v in item.items() if k in known and k != "extra"}
        kwargs["extra"] = {k: v for k, v in item.items() if k not in known}
        layers.append(LayerSpec(**kwargs))
    keys = [layer.key for layer in layers]
    if len(keys) != len(set(keys)):
        raise ValueError("duplicate layer keys in layers.yaml")
    return Catalog(raw["services_root"], raw["default_legal_act"], layers)
