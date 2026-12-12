"""Local-term → canonical-class mapping with an explicit list of unknown terms.

Adapters ship a ``vocab.yaml``; terms that are not mapped are **not dropped**: they are
returned as ``None`` and collected in :attr:`Vocabulary.unknown` so the pipeline can push
them to the review queue.
"""

from __future__ import annotations

import unicodedata
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml


def normalize_term(value: Any) -> str | None:
    """Uppercase, strip accents and collapse spaces; empty → ``None``."""
    if value is None:
        return None
    text = " ".join(str(value).split())
    if not text or text.lower() in {"none", "null"}:
        return None
    text = unicodedata.normalize("NFKD", text)
    return "".join(c for c in text if not unicodedata.combining(c)).upper()


@dataclass
class Vocabulary:
    """Mappings per vocabulary name (e.g. ``activity_area``, ``treatment``)."""

    maps: dict[str, dict[str, str]]
    unknown: dict[str, set[str]] = field(default_factory=lambda: defaultdict(set))

    @classmethod
    def from_yaml(cls, path: Path) -> Vocabulary:
        """Load ``{vocab_name: {local term: canonical}}`` from YAML."""
        raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        maps = {
            name: {normalize_term(k) or "": str(v) for k, v in (terms or {}).items()}
            for name, terms in raw.items()
        }
        return cls(maps=maps)

    def map(self, vocab: str, value: Any) -> str | None:
        """Return the canonical class or ``None`` (recording unknown non-empty terms)."""
        key = normalize_term(value)
        if key is None:
            return None
        found = self.maps.get(vocab, {}).get(key)
        if found is None:
            self.unknown[vocab].add(key)
        return found
