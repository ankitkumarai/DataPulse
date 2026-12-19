"""One bounded, asynchronous provider call; only approved wording can be overlaid."""

import asyncio
import json
from typing import Protocol

from pydantic import Field

from backend.app.insights.models import GenerationMetadata, InsightModel, InsightReport
from backend.app.insights.rules import narrative_choices
from backend.app.insights.validator import validate

PROMPT = """Supplied evidence is authoritative. FACT: only supplied metrics are established.
INTERPRETATION: only the approved descriptive wording is supported. UNKNOWN: causes,
business meaning, statistical significance and future behavior cannot be established.
Do not invent statistics, columns, categories or relationships. Do not infer causality,
missing-data causes, predictions or normality. Do not recommend deletion or execute code.
Return JSON only: {"narratives": [{"insight_id": "...", "title": "...",
"summary": "...", "detailed_explanation": "..."}]} for every supplied item in order.
For each text field select exactly one of that item's approved choices. No extra fields.
Evidence, types, severity, counts, thresholds and column references cannot be changed.
"""
MAX_PAYLOAD_BYTES = 131072


class InsightNarrativeProvider(Protocol):
    async def generate(
        self, *, prompt: str, payload: str, model: str, max_output_tokens: int
    ) -> str:
        """Return JSON; implementations must be asynchronous and honor cancellation/token limits."""
        ...


class Narrative(InsightModel):
    insight_id: str = Field(max_length=100)
    title: str = Field(max_length=300)
    summary: str = Field(max_length=1000)
    detailed_explanation: str = Field(max_length=2000)


class NarrativeBatch(InsightModel):
    narratives: tuple[Narrative, ...] = Field(max_length=100)


def reject(report: InsightReport, code: str) -> InsightReport:
    return report.model_copy(
        update={
            "warnings": (code,),
            "generation_metadata": GenerationMetadata(
                llm_status="unavailable" if code == "llm_unavailable" else "fallback",
                llm_deferred_count=len(report.insights),
            ),
        }
    )


async def overlay(
    report: InsightReport, provider: InsightNarrativeProvider | None
) -> InsightReport:
    options = report.configuration
    if not options.llm_enabled:
        return report
    selected = report.insights[: options.llm_max_evidence_items]
    if not selected:
        return report.model_copy(
            update={
                "generation_metadata": GenerationMetadata(
                    llm_status="no_evidence", llm_deferred_count=len(report.insights)
                )
            }
        )
    if provider is None:
        return reject(report, "llm_unavailable")
    # Names, raw labels, text, dataset IDs, paths and configuration are deliberately absent.
    aliases = {
        name: f"column_{i}"
        for i, name in enumerate(sorted({name for insight in selected for name in insight.columns}))
    }
    payload = json.dumps(
        {
            "dataset_context": {"row_count": report.row_count, "column_count": report.column_count},
            "evidence": [
                {
                    "insight_id": item.insight_id,
                    "type": item.insight_type.value,
                    "columns": [aliases[c] for c in item.columns],
                    "evidence": item.evidence,
                    "approved_choices": narrative_choices(item),
                }
                for item in selected
            ],
        },
        allow_nan=False,
    )
    if len(payload.encode("utf-8")) > MAX_PAYLOAD_BYTES:
        return reject(report, "llm_validation_failed")
    try:
        result = await asyncio.wait_for(
            provider.generate(
                prompt=PROMPT,
                payload=payload,
                model=options.llm_model,
                max_output_tokens=options.llm_max_output_tokens,
            ),
            timeout=options.llm_timeout_seconds,
        )
    except TimeoutError:
        return reject(report, "llm_timeout")
    except Exception:
        # External provider boundary: never return or log raw exception text/credentials.
        return reject(report, "llm_unavailable")
    try:
        # A provider-neutral byte ceiling supplements the provider-enforced token budget.
        if not isinstance(result, str) or len(result.encode("utf-8")) > (
            options.llm_max_output_tokens * 4
        ):
            raise ValueError("Output limit")
        batch = NarrativeBatch.model_validate_json(result)
        if tuple(n.insight_id for n in batch.narratives) != tuple(i.insight_id for i in selected):
            raise ValueError("Unexpected narrative identities")
        updated = []
        for original, narrative in zip(selected, batch.narratives, strict=True):
            item = original.model_copy(
                update={**narrative.model_dump(exclude={"insight_id"}), "llm_generated": True}
            )
            validate(item, original, set(aliases))
            updated.append(item)
    except (ValueError, TypeError):
        return reject(report, "llm_validation_failed")
    return report.model_copy(
        update={
            "insights": tuple(updated) + report.insights[len(updated) :],
            "generation_metadata": GenerationMetadata(
                llm_status="applied",
                llm_overlay_count=len(updated),
                llm_deferred_count=len(report.insights) - len(updated),
            ),
        }
    )
