"""Manizales layer catalogue: personal-data guard and internal consistency (offline)."""

from __future__ import annotations

from adapters.co_manizales.catalog import load_catalog, personal_fields
from core.vocab import Vocabulary, normalize_term


def test_no_personal_field_in_any_allow_list() -> None:
    cat = load_catalog()
    offenders = {layer.key: personal_fields(layer.fields) for layer in cat.layers}
    assert {k: v for k, v in offenders.items() if v} == {}


def test_personal_field_detector_catches_known_upstream_fields() -> None:
    upstream = [
        "CATASTRO.DBO.BDD_PREDIO_AVALUO_PROP_NEW.pri_nombre",
        "seg_apellido",
        "documento",
        "razon_social",
        "titular_o_representante_lic",
        "CONTRATIST",
        "npn",
        "nombre",  # name of a stream / centrality: allowed
    ]
    assert personal_fields(upstream) == upstream[:6]


def test_class_fields_are_requested_and_no_wildcards() -> None:
    for layer in load_catalog().layers:
        assert "*" not in layer.fields, layer.key
        if layer.class_field:
            assert layer.class_field in layer.fields, layer.key
        assert layer.class_field or layer.fixed_class or layer.ingest is not True, layer.key


def test_fixed_classes_are_in_vocabulary() -> None:
    from adapters.co_manizales.catalog import VOCAB_FILE

    vocab = Vocabulary.from_yaml(VOCAB_FILE)
    for layer in load_catalog().overlays():
        if layer.fixed_class:
            assert vocab.map("layer_class", layer.fixed_class), layer.key
    assert dict(vocab.unknown) == {}


def test_vocabulary_normalises_accents_and_collects_unknown() -> None:
    from adapters.co_manizales.catalog import VOCAB_FILE

    vocab = Vocabulary.from_yaml(VOCAB_FILE)
    assert vocab.map("treatment", "Consolidación") == "consolidation"
    assert vocab.map("treatment", "  ") is None
    assert vocab.map("treatment", "NUEVO TRATAMIENTO") is None
    assert vocab.unknown["treatment"] == {"NUEVO TRATAMIENTO"}
    assert normalize_term("RENOVACIÓN URBANA-REDESARROLLO") == "RENOVACION URBANA-REDESARROLLO"
