"""Rule-based parcel interpretation (market rules live in each adapter)."""

from core.interpret.engine import Fact, extract_facts, interpret, load_config

__all__ = ["Fact", "extract_facts", "interpret", "load_config"]
