"""Zone-scoring configuration (market-agnostic schema; values live in each adapter's YAML).

A market adapter ships a ``zones.yaml`` with the grid, the pillars, the indicators (each one a
generic *kind* evaluated by the core), the investor profiles (pillar weights) and the class
thresholds. The core never knows what "Desarrollo" or "VIS" means: those words only appear in
the adapter file as labels or as values mapped to scores.
"""

from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import Any, Literal

import yaml
from pydantic import BaseModel, Field, model_validator

IndicatorKind = Literal[
    "zoning_attribute_score",  # area-weighted score of a categorical attribute of a layer
    "polygon_attribute_mean",  # area-weighted mean of a numeric attribute of a layer
    "polygon_attribute_growth",  # area-weighted growth between two numeric attributes
    "layer_cover_share",  # share of the cell's land covered by the union of some layers
    "feature_count_within",  # number of features of a layer within a distance of the centre
    "distance_to_nearest",  # distance (m) from the centre to the nearest feature of a layer
    "parcel_share",  # share of parcel land matching a filter (vacant, underused)
    "parcel_count",  # number of parcels matching a filter (and a minimum area)
    "property_count",  # number of auctions / listings located inside the cell
    "raster_sample",  # class of a raster layer sampled at the cell's land point
]

_IDENT = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_ZONING_COLUMNS = {"treatment", "canonical_class", "local_class", "norm_code", "sub_norm_code"}


class Pillar(BaseModel):
    """One of the axes a zone is graded on (higher score = better for the investor)."""

    label: str
    description: str = ""


class Indicator(BaseModel):
    """One measurable signal per cell."""

    key: str
    pillar: str
    kind: IndicatorKind
    label: str
    explain: str = ""
    unit: str = ""
    weight: float = 1.0  # weight inside its pillar; 0 = shown in the zone card, not scored
    direction: Literal[1, -1] = 1  # -1: a lower raw value is better
    valuation: Literal["observed", "estimated"] = "observed"
    # Kind-specific parameters
    layers: list[str] = Field(default_factory=list)
    attribute: str | None = None
    attribute_from: str | None = None
    scores: dict[str, float] = Field(default_factory=dict)
    distance_m: float | None = None
    max_m: float | None = None
    filter: Literal["vacant", "underused", "any"] = "any"
    min_area_m2: float = 0.0
    channels: list[str] = Field(default_factory=list)
    severity: dict[str, float] = Field(default_factory=dict)
    scale: tuple[float, float] | None = None  # linear [min, max] -> [0, 100]; default percentile

    @model_validator(mode="after")
    def _check(self) -> Indicator:
        needs_layer = self.kind not in ("parcel_share", "parcel_count", "property_count")
        if needs_layer and not self.layers:
            raise ValueError(f"indicator {self.key}: 'layers' is required for {self.kind}")
        for name in (self.attribute, self.attribute_from):
            if name and not _IDENT.match(name):
                raise ValueError(f"indicator {self.key}: bad attribute name {name!r}")
        if self.kind in ("zoning_attribute_score", "polygon_attribute_mean") and not self.attribute:
            raise ValueError(f"indicator {self.key}: 'attribute' is required")
        if self.kind == "zoning_attribute_score" and not self.scores:
            raise ValueError(f"indicator {self.key}: 'scores' is required")
        if self.kind == "polygon_attribute_growth" and not (self.attribute and self.attribute_from):
            raise ValueError(f"indicator {self.key}: 'attribute' and 'attribute_from' required")
        if self.kind == "feature_count_within" and not self.distance_m:
            raise ValueError(f"indicator {self.key}: 'distance_m' is required")
        if self.kind == "raster_sample" and not self.severity:
            raise ValueError(f"indicator {self.key}: 'severity' (class -> 0..100) is required")
        return self

    def attribute_sql(self, name: str | None = None) -> str:
        """SQL expression reading the attribute from a ``zoning_rule`` row aliased ``z``."""
        name = name or self.attribute or ""
        if name in _ZONING_COLUMNS:
            return f"z.{name}"
        return f"z.attributes->>'{name}'"  # name validated by _IDENT above


class Grid(BaseModel):
    """Hexagonal grid over the study area."""

    cell_edge_m: float = 150.0
    study_area_layers: list[str]
    min_land_share: float = 0.25


class ParcelRules(BaseModel):
    """How the core reads the generic parcel attributes stored by the adapter."""

    built_area_attr: str = "area_construida_m2"
    lot_area_attr: str = "area_lote_privada_m2"
    use_attr: str = "destino_economico"
    vacant_use_patterns: list[str] = Field(default_factory=list)  # case-insensitive substrings
    vacant_use_codes: list[str] = Field(default_factory=list)  # exact use codes that mean a lot
    excluded_use_codes: list[str] = Field(default_factory=list)  # never vacant nor underused
    underused_ratio: float = 0.5  # built / lot below this (and not vacant) = underused


class Profile(BaseModel):
    """Pillar weights for one investor goal."""

    label: str
    description: str = ""
    weights: dict[str, float]


class Classes(BaseModel):
    """Traffic-light rule on the 0-100 zone index.

    ``absolute``: green >= ``green``, yellow >= ``yellow``. ``rank``: green = best
    ``green_top`` share of the scored cells, yellow = down to ``yellow_top`` (percentile scores
    cluster around 50-70, so fixed thresholds can paint half the city green).
    """

    mode: Literal["absolute", "rank"] = "absolute"
    green: float = 60.0
    yellow: float = 40.0
    green_top: float = 0.15
    yellow_top: float = 0.5
    min_confidence: float = 0.5


class ZoneConfig(BaseModel):
    """Whole zone-scoring configuration of one market."""

    version: int
    grid: Grid
    parcels: ParcelRules = Field(default_factory=ParcelRules)
    pillars: dict[str, Pillar]
    indicators: list[Indicator]
    profiles: dict[str, Profile]
    default_profile: str
    classes: Classes = Field(default_factory=Classes)
    to_verify: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)
    config_hash: str = ""

    @model_validator(mode="after")
    def _check(self) -> ZoneConfig:
        keys = [i.key for i in self.indicators]
        if len(keys) != len(set(keys)):
            raise ValueError("duplicate indicator keys")
        for ind in self.indicators:
            if ind.pillar not in self.pillars:
                raise ValueError(f"indicator {ind.key}: unknown pillar {ind.pillar!r}")
        for name, prof in self.profiles.items():
            unknown = set(prof.weights) - set(self.pillars)
            if unknown:
                raise ValueError(f"profile {name}: unknown pillars {sorted(unknown)}")
        if self.default_profile not in self.profiles:
            raise ValueError(f"default_profile {self.default_profile!r} is not a profile")
        return self


def load_zone_config(path: Path) -> ZoneConfig:
    """Parse and validate a ``zones.yaml``; the file hash is kept for traceability."""
    raw_text = path.read_text(encoding="utf-8")
    raw: dict[str, Any] = yaml.safe_load(raw_text)
    cfg = ZoneConfig.model_validate(raw)
    cfg.config_hash = hashlib.sha256(raw_text.encode("utf-8")).hexdigest()[:16]
    return cfg
