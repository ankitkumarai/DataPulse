"""Decision boundaries, hard protection, immutable inputs, and executable compatibility."""

import json
import math
from collections.abc import Sequence
from uuid import UUID, uuid4

import pandas as pd
import pytest
from pandas.testing import assert_frame_equal
from pydantic import ValidationError

from backend.app.cleaning.pipeline import CleaningPipeline
from backend.app.decision.engine import CleaningDecisionEngine
from backend.app.decision.models import CleaningPlan, Decision, DecisionItem, Operation, item_order
from backend.app.profiling.errors import ProfileInputError
from backend.app.profiling.models import DatasetProfile, ProfileOptions
from backend.app.profiling.profiler import DatasetProfiler
from backend.app.quality.engine import QualityEngine

DATASET_ID = UUID("11111111-1111-4111-8111-111111111111")


def profile(frame: pd.DataFrame, options: ProfileOptions | None = None) -> DatasetProfile:
    return DatasetProfiler(options).profile(frame, dataset_id=DATASET_ID)


def decide(frame: pd.DataFrame) -> CleaningPlan:
    original = frame.copy(deep=True)
    detected = profile(frame)
    assessed = QualityEngine().evaluate(detected)
    before_profile, before_quality = detected.model_dump_json(), assessed.model_dump_json()
    engine = CleaningDecisionEngine()
    result = engine.evaluate(detected, assessed)
    assert result == engine.evaluate(detected, assessed)
    assert detected.model_dump_json() == before_profile
    assert assessed.model_dump_json() == before_quality
    assert_frame_equal(frame, original, check_exact=True)
    json.dumps(result.model_dump(mode="json"), allow_nan=False)
    return result


def items(plan: CleaningPlan, rule: str) -> list[DecisionItem]:
    return [
        item
        for item in (*plan.actions, *plan.review_items, *plan.abstentions)
        if item.rule_id == rule
    ]


def with_identity(values: Sequence[object], name: str = "value") -> pd.DataFrame:
    return pd.DataFrame({name: values, "record_id": range(len(values))})


@pytest.mark.parametrize(
    ("count", "expected"),
    [
        (0, None),
        (1, Decision.APPLY),
        (4, Decision.APPLY),
        (5, Decision.REVIEW),
        (19, Decision.REVIEW),
        (20, Decision.REVIEW),
        (99, Decision.REVIEW),
    ],
)
def test_duplicates(count: int, expected: Decision | None) -> None:
    frame = pd.DataFrame({"value": list(range(100 - count)) + [0] * count})
    plan = decide(frame)
    found = items(plan, "duplicates")
    if expected is None:
        assert not found
    else:
        action = found[0]
        assert action.decision == expected
        assert action.operation_type == Operation.DUPLICATES
        assert action.priority == 10 and action.parameters == {"keep": "first"}
        assert action.evidence[0].value == count
        assert action.evidence[1].value == count
        assert action.issue_ids == ("duplicate_rows:dataset",)


@pytest.mark.parametrize(
    ("missing", "expected"),
    [
        (0, None),
        (1, Decision.APPLY),
        (4, Decision.APPLY),
        (5, Decision.REVIEW),
        (19, Decision.REVIEW),
        (20, Decision.REVIEW),
        (49, Decision.REVIEW),
        (50, Decision.ABSTAIN),
        (99, Decision.ABSTAIN),
        (100, Decision.ABSTAIN),
    ],
)
def test_numeric_missing_boundaries(missing: int, expected: Decision | None) -> None:
    values: list[object] = [float(i) + 0.5 for i in range(100 - missing)] + [None] * missing
    frame = with_identity(values)
    frame["value"] = frame["value"].astype(float)
    plan = decide(frame)
    if missing == 100:
        assert items(plan, "all_null")[0].decision == Decision.REVIEW
        assert items(plan, "undefined_imputation")[0].decision == expected
    elif missing == 99:
        assert items(plan, "constant")[0].decision == Decision.REVIEW
        assert not items(plan, "missing")
    elif expected is None:
        assert not items(plan, "missing")
    else:
        action = items(plan, "missing")[0]
        assert action.decision == expected
        assert action.parameters == {"strategy": "median"}
        assert action.operation_type == Operation.NUMERIC
        if expected == Decision.APPLY:
            output = CleaningPipeline().run(frame, plan.to_execution_plan())
            assert output.cleaned_dataframe["value"].isna().sum() == 0


@pytest.mark.parametrize(
    ("missing", "expected"),
    [
        (1, Decision.APPLY),
        (4, Decision.APPLY),
        (5, Decision.REVIEW),
        (20, Decision.REVIEW),
        (49, Decision.REVIEW),
        (50, Decision.ABSTAIN),
    ],
)
def test_categorical_missing_boundaries(missing: int, expected: Decision) -> None:
    values: list[object] = ["A"] * (99 - missing) + ["B"] + [None] * missing
    frame = with_identity(values)
    action = items(decide(frame), "missing")[0]
    assert action.decision == expected
    assert action.parameters == {"strategy": "mode"}


def test_mode_ties_and_unavailable_evidence() -> None:
    frame = with_identity(["A"] * 49 + ["B"] * 49 + [None] * 2)
    detected = profile(frame, ProfileOptions(top_n=1))
    assert detected.columns[0].categorical_statistics is not None
    assert detected.columns[0].categorical_statistics.mode_is_unique is False
    assert items(decide(frame), "missing")[0].decision == Decision.REVIEW
    columns = list(detected.columns)
    stats = columns[0].categorical_statistics
    assert stats is not None
    columns[0] = columns[0].model_copy(
        update={"categorical_statistics": stats.model_copy(update={"mode_is_unique": None})}
    )
    old = detected.model_copy(update={"columns": tuple(columns)})
    plan = CleaningDecisionEngine().evaluate(old, QualityEngine().evaluate(old))
    assert items(plan, "missing")[0].decision == Decision.REVIEW


@pytest.mark.parametrize("name", ["customer_id", "order_id", "transaction_id"])
@pytest.mark.parametrize(
    "values",
    [
        ["001", "002", None],
        [1, 1, None],
        [None, None, None],
        [math.inf, 1, None],
        [" 001 ", "002", "003"],
    ],
)
def test_identifiers_dominate_every_column_rule(name: str, values: list[object]) -> None:
    plan = decide(with_identity(values, name))
    targeted = [
        item
        for item in (*plan.actions, *plan.review_items, *plan.abstentions)
        if item.column_name == name
    ]
    assert len(targeted) == 1
    assert targeted[0].rule_id == "identifier"
    assert targeted[0].decision == Decision.ABSTAIN
    assert targeted[0].operation_type is None


def test_high_cardinality_and_text_missing_are_not_cleaning_signals() -> None:
    plan = decide(with_identity([f"private description {i}" for i in range(99)] + [None], "notes"))
    assert not plan.actions
    assert items(plan, "cardinality")[0].decision == Decision.ABSTAIN
    assert items(plan, "missing")[0].operation_type is None
    assert "private description" not in plan.model_dump_json()


@pytest.mark.parametrize("values", [[1, 1, 1], ["fixed", "fixed", "fixed"], [1, None, 1]])
def test_constants_only_review(values: list[object]) -> None:
    plan = decide(with_identity(values))
    assert items(plan, "constant")[0].decision == Decision.REVIEW
    assert not any(item.column_name == "value" for item in plan.actions)


def test_whitespace_measurement_and_category_abstention() -> None:
    frame = with_identity([" New York ", "New York", "new york", None, "South"])
    detected = profile(frame)
    assert detected.columns[0].outer_whitespace_count == 1
    plan = decide(frame)
    assert items(plan, "whitespace")[0].decision == Decision.APPLY
    assert items(plan, "fragmentation")[0].operation_type is None
    assert "New York" not in plan.model_dump_json()
    output = CleaningPipeline().run(frame, plan.to_execution_plan())
    assert output.cleaned_dataframe["value"].dropna().tolist() == [
        "New York",
        "New York",
        "new york",
        "South",
    ]
    assert pd.isna(output.cleaned_dataframe["value"].iloc[3])


def test_free_text_whitespace_counts_and_legacy_profile() -> None:
    frame = with_identity([" prose ", "text", 3, None], "notes")
    assert profile(frame).columns[0].outer_whitespace_count == 1
    # Mixed types are unknown, so measurement alone cannot authorize a transform.
    assert not items(decide(frame), "whitespace")
    detected = profile(with_identity([" prose ", "text"], "notes"))
    columns = (
        detected.columns[0].model_copy(update={"outer_whitespace_count": None}),
        detected.columns[1],
    )
    old = detected.model_copy(update={"columns": columns})
    assert not items(
        CleaningDecisionEngine().evaluate(old, QualityEngine().evaluate(old)), "whitespace"
    )


@pytest.mark.parametrize("infinities", [[], [math.inf], [-math.inf], [math.inf, -math.inf]])
def test_infinity_and_missing_order(infinities: list[float]) -> None:
    frame = with_identity([float(i) for i in range(95)] + infinities + [None, 10000.0])
    plan = decide(frame)
    found = items(plan, "infinity")
    assert bool(found) == bool(infinities)
    if found:
        assert found[0].decision == Decision.APPLY
        assert [ev.value for ev in found[0].evidence] == [
            infinities.count(math.inf),
            infinities.count(-math.inf),
        ]
        assert items(plan, "missing")[0].decision == Decision.REVIEW
        assert (
            found[0].priority
            < items(plan, "missing")[0].priority
            < items(plan, "outliers")[0].priority
        )
    assert items(plan, "outliers")[0].decision == Decision.REVIEW
    assert all(action.operation_type != Operation.OUTLIERS for action in plan.actions)
    assert CleaningPipeline().run(frame, plan.to_execution_plan()).metadata.validation_result.passed


@pytest.mark.parametrize("extremes", [0, 1, 10])
def test_outlier_prevalence_never_authorizes_removal(extremes: int) -> None:
    frame = with_identity([float(i) for i in range(100)] + [10000.0] * extremes)
    plan = decide(frame)
    found = items(plan, "outliers")
    assert bool(found) == bool(extremes)
    assert all(item.decision == Decision.REVIEW for item in found)


@pytest.mark.parametrize(
    ("values", "numeric_like"),
    [(["1", "2.5", "3"], True), (["1", "abc", "3"], False), (["1", 2, None], False)],
)
def test_numeric_text_conservative(values: list[object], numeric_like: bool) -> None:
    plan = decide(with_identity(values))
    found = items(plan, "numeric_like")
    assert bool(found) == numeric_like
    assert all(action.decision == Decision.REVIEW for action in found)
    assert all(action.operation_type != Operation.CONVERT_NUMERIC for action in plan.actions)


@pytest.mark.parametrize(
    ("values", "candidate"),
    [
        (["2025-01-01", "2025-01-02"], True),
        (["2025-01-01T12:00:00Z", "2025-01-02T12:00:00Z"], True),
        (["01/02/2025", "02/03/2025"], False),
        (["2025-99-01", "invalid"], False),
    ],
)
def test_datetime_review_only(values: list[object], candidate: bool) -> None:
    plan = decide(with_identity(values))
    assert bool(items(plan, "datetime")) == candidate
    assert all(item.decision == Decision.REVIEW for item in items(plan, "datetime"))


def test_unknown_and_empty() -> None:
    assert (
        items(decide(with_identity([1, "mixed", None])), "unknown")[0].decision == Decision.ABSTAIN
    )
    for frame in (
        pd.DataFrame(),
        pd.DataFrame({"a": pd.Series(dtype=float)}),
        pd.DataFrame(index=range(3)),
    ):
        plan = decide(frame)
        assert not plan.actions
        assert items(plan, "empty")
        assert "no rows or columns" in plan.summary


def test_deduplication_demotes_imputation_and_exports_only_apply() -> None:
    values = [float(i) for i in range(98)] + [None, 0.0]
    frame = pd.DataFrame({"value": values})
    plan = decide(frame)
    assert items(plan, "duplicates")[0].decision == Decision.APPLY
    assert items(plan, "missing")[0].decision == Decision.REVIEW
    execution = plan.to_execution_plan()
    assert [item.operation_type for item in execution.operations] == ["remove_duplicates"]
    assert CleaningPipeline().run(frame, execution).cleaned_dataframe["value"].isna().sum() == 1


def test_input_mismatch_is_rejected() -> None:
    detected = profile(with_identity([1, 2, 3]))
    report = QualityEngine().evaluate(detected)
    engine = CleaningDecisionEngine()
    for invalid in (
        report.model_copy(update={"dataset_id": uuid4()}),
        report.model_copy(update={"profile_rule_version": "other"}),
    ):
        with pytest.raises(ProfileInputError):
            engine.evaluate(detected, invalid)
    for invalid_profile in (
        detected.model_copy(update={"column_count": 100}),
        detected.model_copy(update={"row_count": 100}),
        detected.model_copy(update={"duplicate_row_count": 1}),
    ):
        with pytest.raises(ProfileInputError):
            engine.evaluate(invalid_profile, report)


def test_plan_models_enforce_state_operation_and_order() -> None:
    plan = decide(with_identity([" text ", "plain", "other"], "notes"))
    payload = plan.model_dump(mode="json")
    first = plan.actions[0].model_dump(mode="json")
    with pytest.raises(ValidationError):
        DecisionItem.model_validate({**first, "operation_type": None})
    with pytest.raises(ValidationError):
        DecisionItem.model_validate({**first, "parameters": {"guess": True}})
    with pytest.raises(ValidationError):
        CleaningPlan.model_validate(
            {**payload, "actions": [*payload["actions"], *payload["actions"]]}
        )
    with pytest.raises(ValidationError):
        CleaningPlan.model_validate({**payload, "review_items": payload["actions"]})


def test_stable_order_bounded_ids_and_no_raw_labels() -> None:
    name = "測定" * 100
    frame = pd.DataFrame(
        {
            name: [1.0, 2.0, math.inf],
            "record_id": [1, 2, 3],
            "notes": [" private raw ", "private raw", "other"],
        }
    )
    plan = decide(frame)
    for group in (plan.actions, plan.review_items, plan.abstentions):
        assert group == tuple(sorted(group, key=item_order))
        assert all(len(item.action_id) <= 100 for item in group)
    plan.to_execution_plan()
    assert "private raw" not in plan.model_dump_json()
    reordered = profile(frame[list(reversed(frame.columns))])
    assert CleaningDecisionEngine().evaluate(reordered, QualityEngine().evaluate(reordered)) == plan


def test_insufficient_observations_and_unavailable_median() -> None:
    plan = decide(with_identity([1.0, 2.0, None]))
    assert items(plan, "missing")[0].decision == Decision.REVIEW
    detected = profile(with_identity([float(i) for i in range(99)] + [None]))
    stats = detected.columns[0].numeric_statistics
    assert stats is not None
    col = detected.columns[0].model_copy(
        update={"numeric_statistics": stats.model_copy(update={"median": None})}
    )
    detected = detected.model_copy(update={"columns": (col, detected.columns[1])})
    plan = CleaningDecisionEngine().evaluate(detected, QualityEngine().evaluate(detected))
    assert items(plan, "missing")[0].decision == Decision.ABSTAIN


def test_all_null_categorical_and_native_datetime() -> None:
    categorical = pd.DataFrame({"value": pd.Series([None] * 3, dtype="category")})
    plan = decide(categorical)
    assert items(plan, "all_null")[0].parameters == {"columns": ["value"]}
    assert items(plan, "undefined_imputation")[0].decision == Decision.ABSTAIN
    assert not items(plan, "missing")
    dates = pd.DataFrame({"value": pd.to_datetime(["2025-01-01", "2025-01-02"])})
    assert not decide(dates).actions


def test_zero_iqr_and_boolean_do_not_trigger_outlier_treatment() -> None:
    for values in ([1.0] * 98 + [2.0, None], [True, False, None]):
        plan = decide(with_identity(values))
        assert not items(plan, "outliers")
        if isinstance(values[0], bool):
            assert not any(action.operation_type == Operation.NUMERIC for action in plan.actions)


def test_precision_limit_abstains_and_model_rejects_nonfinite_evidence() -> None:
    frame = pd.DataFrame(
        {"value": pd.Series([10**400, 10**401, None], dtype=object), "record_id": [0, 1, 2]}
    )
    plan = decide(frame)
    assert items(plan, "precision")[0].decision == Decision.ABSTAIN
    action = items(plan, "precision")[0].model_dump(mode="json")
    with pytest.raises(ValidationError):
        DecisionItem.model_validate(
            {**action, "evidence": [{"source": "profile", "metric": "bad", "value": math.inf}]}
        )
    with pytest.raises(ValidationError):
        DecisionItem.model_validate({**action, "parameters": {"unknown": True}})


def test_plan_rejects_unsorted_actions() -> None:
    plan = decide(pd.DataFrame({"amount": [1.0, 2.0, math.inf], "notes": [" a ", "b", "c"]}))
    assert len(plan.actions) == 2
    payload = plan.model_dump(mode="json")
    with pytest.raises(ValidationError):
        CleaningPlan.model_validate({**payload, "actions": list(reversed(payload["actions"]))})
