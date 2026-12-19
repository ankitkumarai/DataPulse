"""Scoped orchestration, bounded provider calls, deterministic execution, safe telemetry."""

import logging
import re
from time import monotonic
from typing import Literal
from uuid import UUID

from starlette.concurrency import run_in_threadpool

from backend.app.ask.errors import AskError
from backend.app.ask.executor import Context, execute
from backend.app.ask.models import INTENT, AskOptions, AskRequest, AskResult
from backend.app.ask.narrative import IntentProvider, NarrativeProvider, narrate, provider_intent
from backend.app.ask.parser import BLOCKED, parse
from backend.app.ask.validator import columns as intent_columns
from backend.app.ingestion.service import DatasetService
from backend.app.visualization.service import VisualizationService

logger = logging.getLogger(__name__)
VALUE_AWARE_HINT = re.compile(
    r"\b(how many|different|distinct|each|per|percentage|percent|with|have|has|"
    r"gave|did|where|group|type|purchas\w*|rate|likely|breakdown|difference|among|average)\b",
    re.IGNORECASE,
)


def category_values(context: Context) -> dict[str, tuple[str, ...]]:
    values: dict[str, tuple[str, ...]] = {}
    for column in context.profile.columns:
        if (
            column.is_potential_identifier
            or column.semantic_type not in {"categorical", "boolean", "text"}
            or column.unique_count < 1
            or column.unique_count > context.options.max_groups
        ):
            continue
        selected: list[str] = []
        seen: set[str] = set()
        for raw in context.frame[column.column_name].dropna():
            value = str(raw).strip()
            key = value.casefold()
            if not value or len(value) > 256 or key in seen:
                continue
            seen.add(key)
            selected.append(value)
            if len(selected) >= context.options.max_groups:
                break
        if selected:
            values[column.column_name] = tuple(selected)
    return values


class AskService:
    def __init__(
        self,
        datasets: DatasetService,
        visualizations: VisualizationService,
        options: AskOptions | None = None,
        *,
        parser_provider: IntentProvider | None = None,
        narrative_provider: NarrativeProvider | None = None,
    ) -> None:
        self.datasets, self.visualizations = datasets, visualizations
        self.options = options or AskOptions()
        self.parser_provider, self.narrative_provider = parser_provider, narrative_provider

    async def ask(self, dataset_id: UUID, request: AskRequest) -> AskResult:
        start = monotonic()
        metadata = self.datasets.get(dataset_id)  # Existing generic 404, no other dataset lookup.
        question = request.question
        provider_status = "disabled" if not self.options.llm_enabled else "not_needed"
        parser = "deterministic"
        intent = None
        try:
            if len(question) > self.options.max_question_length:
                raise AskError(
                    "question_limit", "The question exceeds the configured length limit."
                )
            parsed = parse(question, metadata.columns, metadata.original_filename)
            intent = parsed.intent
            context = None
            unknown_reference = intent is not None and any(
                name not in metadata.columns for name in intent_columns(intent)
            )
            if not BLOCKED.search(question) and (
                unknown_reference or (intent is None and VALUE_AWARE_HINT.search(question))
            ):
                context = Context(dataset_id, self.datasets, self.visualizations, self.options)
                parsed = parse(
                    question,
                    metadata.columns,
                    metadata.original_filename,
                    category_values(context),
                )
                intent = parsed.intent
            if intent is None and parsed.status != "clarification" and not BLOCKED.search(question):
                if self.options.llm_enabled and self.parser_provider is not None:
                    context = Context(dataset_id, self.datasets, self.visualizations, self.options)
                    profile = await run_in_threadpool(getattr, context, "profile")
                    intent, provider_status = await provider_intent(
                        question, profile, self.parser_provider, self.options
                    )
                    if intent is not None:
                        parser = "provider"
                elif self.options.llm_enabled:
                    provider_status = "unavailable"
            if intent is None:
                result = AskResult.model_validate(
                    {
                        "dataset_id": dataset_id,
                        "question": question,
                        "status": parsed.status,
                        "answer_type": parsed.status,
                        "summary": parsed.summary,
                        "clarification_options": parsed.choices,
                    }
                )
            else:
                intent = INTENT.validate_python(intent.model_dump())
                context = context or Context(
                    dataset_id, self.datasets, self.visualizations, self.options
                )
                result = await run_in_threadpool(execute, context, intent, question)
            result = result.model_copy(
                update={
                    "execution_metadata": result.execution_metadata.model_copy(
                        update={"parser": parser, "provider_status": provider_status}
                    )
                }
            )
            result = await narrate(result, self.narrative_provider, self.options)
            if len(result.model_dump_json().encode()) > self.options.max_result_bytes:
                raise AskError(
                    "result_size_limit",
                    "The answer exceeds the configured size limit. Request a smaller result.",
                )
        except AskError as exc:
            status: Literal["clarification", "unsupported"] = (
                "clarification" if exc.code == "ambiguous_chart" else "unsupported"
            )
            result = AskResult(
                dataset_id=dataset_id,
                question=question,
                status=status,
                answer_type=status,
                summary=exc.message,
                error_code=exc.code,
            )
        except Exception:
            # Computation/provider diagnostics can include source text or paths: never expose them.
            result = AskResult(
                dataset_id=dataset_id,
                question=question,
                status="error",
                answer_type="error",
                summary="The analysis could not be completed. Please retry.",
                error_code="computation_failed",
            )
        if result.status in {"error", "unsupported"}:
            result = result.model_copy(
                update={
                    "execution_metadata": result.execution_metadata.model_copy(
                        update={"parser": parser, "provider_status": provider_status}
                    )
                }
            )
        # A failed oversized response must itself respect the same byte ceiling.
        if len(result.model_dump_json().encode()) > self.options.max_result_bytes:
            result = result.model_copy(update={"question": ""})
        logger.info(
            "ask_request dataset_id=%s operation=%s duration_ms=%.2f "
            "result_bytes=%s provider_status=%s status=%s",
            dataset_id,
            intent.operation if intent else "none",
            (monotonic() - start) * 1000,
            len(result.model_dump_json().encode()),
            provider_status,
            result.status,
        )
        return result
