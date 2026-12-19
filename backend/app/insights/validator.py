"""Exact grounding against canonical candidates, including closed narrative validation."""

import json

from backend.app.insights.models import Insight
from backend.app.insights.rules import narrative_choices


def validate(insight: Insight, canonical: Insight, columns: set[str]) -> None:
    # Re-validate even model_copy/model_construct inputs; JSON prohibits hidden NaN/Infinity.
    Insight.model_validate(insight.model_dump(warnings=False))
    json.dumps(insight.model_dump(mode="json"), allow_nan=False)
    if not set(insight.columns).issubset(columns):
        raise ValueError("Unknown insight columns")
    mutable = {"title", "summary", "detailed_explanation", "llm_generated"}
    if insight.model_dump(exclude=mutable) != canonical.model_dump(exclude=mutable):
        raise ValueError("Insight evidence does not match the authoritative candidate")
    for field, choices in narrative_choices(canonical).items():
        if getattr(insight, field) not in choices:
            raise ValueError("Unsupported narrative")
