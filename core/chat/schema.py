"""JSON Schema of a chat answer (given to the model) and its lenient validation."""

from __future__ import annotations

import json
from typing import Any

from pydantic import BaseModel, Field, field_validator


def _obj(props: dict[str, Any], required: list[str]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": props,
        "required": required,
        "additionalProperties": False,
    }


_STR_LIST = {"type": "array", "items": {"type": "string"}}

ANSWER_SCHEMA: dict[str, Any] = _obj(
    {
        "answer": {"type": "string", "description": "Markdown answer in Spanish"},
        "reasoning": {**_STR_LIST, "description": "Steps followed, in order, with numbers"},
        "evidence": {
            "type": "array",
            "items": _obj(
                {
                    "claim": {"type": "string"},
                    "source": {"type": "string"},
                    "status": {
                        "type": "string",
                        "enum": ["observed", "estimated", "owner", "unverified"],
                    },
                },
                ["claim", "source", "status"],
            ),
        },
        "assumptions": _STR_LIST,
        "unverified": _STR_LIST,
        "confidence": {"type": "string", "enum": ["alta", "media", "baja"]},
        "visuals": {
            "type": "array",
            "items": _obj(
                {
                    "title": {"type": "string"},
                    "label": {"type": "string", "description": "short text on the map"},
                    "note": {"type": "string"},
                    "shape": {"type": "string", "description": "shape recipe as a JSON string"},
                    "explode": {"type": "boolean"},
                    "style": _obj(
                        {
                            "color": {"type": "string"},
                            "fill_opacity": {"type": "number"},
                            "dashed": {"type": "boolean"},
                        },
                        [],
                    ),
                },
                ["title", "shape"],
            ),
        },
        "charts": {
            "type": "array",
            "items": _obj(
                {
                    "title": {"type": "string"},
                    "type": {"type": "string", "enum": ["bar", "line"]},
                    "unit": {"type": "string"},
                    "labels": _STR_LIST,
                    "series": {
                        "type": "array",
                        "items": _obj(
                            {
                                "name": {"type": "string"},
                                "values": {"type": "array", "items": {"type": "number"}},
                            },
                            ["name", "values"],
                        ),
                    },
                },
                ["title", "type", "labels", "series"],
            ),
        },
        "what_if": {
            "type": "array",
            "items": _obj(
                {
                    "label": {"type": "string"},
                    "changes": {
                        "type": "array",
                        "items": _obj(
                            {"field": {"type": "string"}, "value": {"type": "number"}},
                            ["field", "value"],
                        ),
                    },
                },
                ["label", "changes"],
            ),
        },
        "follow_ups": _STR_LIST,
    },
    ["answer", "reasoning", "confidence"],
)


class Answer(BaseModel):
    """What we keep from the model's JSON (unknown keys dropped, bad parts defaulted)."""

    answer: str
    reasoning: list[str] = Field(default_factory=list)
    evidence: list[dict[str, Any]] = Field(default_factory=list)
    assumptions: list[str] = Field(default_factory=list)
    unverified: list[str] = Field(default_factory=list)
    confidence: str = "media"
    visuals: list[dict[str, Any]] = Field(default_factory=list)
    charts: list[dict[str, Any]] = Field(default_factory=list)
    what_if: list[dict[str, Any]] = Field(default_factory=list)
    follow_ups: list[str] = Field(default_factory=list)

    @field_validator("visuals", mode="before")
    @classmethod
    def _shapes(cls, v: Any) -> Any:
        """Accept the recipe as a JSON string (schema) or as an object (assisted mode)."""
        out = []
        for item in v or []:
            if not isinstance(item, dict):
                continue
            item = dict(item)
            if isinstance(item.get("shape"), str):
                try:
                    item["shape"] = json.loads(item["shape"])
                except json.JSONDecodeError:
                    item["shape"] = {"op": "invalid", "text": item["shape"][:200]}
            out.append(item)
        return out

    @field_validator("what_if", mode="before")
    @classmethod
    def _changes(cls, v: Any) -> Any:
        """``changes`` as a list of {field, value} (schema) or a plain dict."""
        out = []
        for item in v or []:
            if not isinstance(item, dict):
                continue
            ch = item.get("changes")
            if isinstance(ch, list):
                ch = {c.get("field"): c.get("value") for c in ch if isinstance(c, dict)}
            out.append({"label": str(item.get("label") or "Escenario"), "changes": ch or {}})
        return out

    @field_validator("confidence", mode="before")
    @classmethod
    def _conf(cls, v: Any) -> str:
        return v if v in ("alta", "media", "baja") else "media"
