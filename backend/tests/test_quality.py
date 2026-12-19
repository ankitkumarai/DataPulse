"""Quality rules, scoring boundaries, uncertainty, and profile-only determinism."""

import json
import math
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

import pandas as pd
import pytest
from pandas.testing import assert_frame_equal
from pydantic import ValidationError

from backend.app.profiling.models import DatasetProfile, ProfileOptions
from backend.app.profiling.profiler import DatasetProfiler
from backend.app.quality.engine import QualityEngine
from backend.app.quality.models import (
    DatasetQualityReport,
    Dimension,
    DimensionEvidence,
    DimensionScore,
    IssueCategory,
    QualityIssue,
    ScoreStatus,
    Severity,
)
from backend.app.quality.scoring import (
    DIMENSION_WEIGHTS,
    overall_score,
    score_dimensions,
    score_status,
)

DATASET_ID = UUID("11111111-1111-4111-8111-111111111111")


def make_profile(frame: pd.DataFrame, options: ProfileOptions | None = None) -> DatasetProfile:
    return DatasetProfiler(options).profile(frame, dataset_id=DATASET_ID)


def assess(frame: pd.DataFrame) -> DatasetQualityReport:
    return QualityEngine().evaluate(make_profile(frame))


def dimension(report: DatasetQualityReport, name: Dimension) -> DimensionScore:
    return next(item for item in report.dimensions if item.dimension == name)


def issue(report: DatasetQualityReport, rule: str) -> QualityIssue:
    return next(item for item in report.issues if item.id.startswith(rule + ":"))


@pytest.mark.parametrize(
    ("missing", "severity"),
    [
        (0, None),
        (1, Severity.INFO),
        (19, Severity.INFO),
        (20, Severity.WARNING),
        (49, Severity.WARNING),
        (50, Severity.CRITICAL),
        (100, Severity.CRITICAL),
    ],
)
def test_completeness_boundaries(missing: int, severity: Severity | None) -> None:
    values: list[int | None] = list(range(100 - missing)) + [None] * missing
    report = assess(pd.DataFrame({"income": values}))
    assert dimension(report, Dimension.COMPLETENESS).score == 100 - missing
    found = [item for item in report.issues if item.category == IssueCategory.COMPLETENESS]
    if severity is None:
        assert not found
    else:
        assert len(found) == 1
        assert found[0].severity == severity
        assert found[0].affected_rows == missing
        assert found[0].affected_percentage == missing
        assert found[0].recommendation
    if missing == 100:
        assert found[0].id.startswith("all_null_column:")
        assert not any(item.id.startswith("constant_column:") for item in report.issues)


@pytest.mark.parametrize(
    ("duplicates", "severity"),
    [
        (0, None),
        (1, Severity.INFO),
        (4, Severity.INFO),
        (5, Severity.WARNING),
        (19, Severity.WARNING),
        (20, Severity.CRITICAL),
        (99, Severity.CRITICAL),
    ],
)
def test_duplicate_boundaries(duplicates: int, severity: Severity | None) -> None:
    values = [0] * (duplicates + 1) + list(range(1, 100 - duplicates))
    report = assess(pd.DataFrame({"value": values}))
    assert dimension(report, Dimension.UNIQUENESS).score == 100 - duplicates
    found = [item for item in report.issues if item.id == "duplicate_rows:dataset"]
    if severity is None:
        assert not found
    else:
        assert found[0].severity == severity
        assert found[0].affected_rows == duplicates
        assert found[0].affected_percentage == duplicates


def test_duplicate_comparison_uses_full_row() -> None:
    report = assess(pd.DataFrame({"a": [1, 1, 1], "b": [1, 2, 3]}))
    assert dimension(report, Dimension.UNIQUENESS).score == 100
    assert not any(item.id == "duplicate_rows:dataset" for item in report.issues)


@pytest.mark.parametrize("name", ["customer_id", "salary"])
def test_identifiers_and_high_cardinality_do_not_reduce_quality(name: str) -> None:
    report = assess(pd.DataFrame({name: range(100)}))
    assert report.overall_score == 100
    assert dimension(report, Dimension.UNIQUENESS).score == 100
    rule = "potential_identifier" if name == "customer_id" else "high_cardinality_context"
    assert issue(report, rule).severity == Severity.INFO
    assert not issue(report, rule).affects_score


@pytest.mark.parametrize(
    ("infinite", "severity"), [(1, Severity.WARNING), (4, Severity.WARNING), (5, Severity.CRITICAL)]
)
@pytest.mark.parametrize("sign", [1, -1])
def test_infinity_severity(infinite: int, severity: Severity, sign: int) -> None:
    values = [sign * math.inf] * infinite + list(range(100 - infinite))
    report = assess(pd.DataFrame({"revenue": values}))
    found = issue(report, "positive_infinity" if sign == 1 else "negative_infinity")
    assert found.severity == severity
    assert found.affected_rows == infinite
    assert found.affected_percentage == infinite
    assert dimension(report, Dimension.VALIDITY).score == 100 - infinite


def test_nan_and_infinity_are_not_double_counted() -> None:
    report = assess(pd.DataFrame({"value": [1.0, math.inf, -math.inf, math.nan]}))
    assert dimension(report, Dimension.COMPLETENESS).score == 75
    assert dimension(report, Dimension.VALIDITY).score == 33.33
    assert dimension(report, Dimension.VALIDITY).indicators["evaluated_count"] == 3
    assert dimension(report, Dimension.VALIDITY).indicators["affected_count"] == 2
    json.dumps(report.model_dump(mode="json"), allow_nan=False)


def test_numeric_precision_uncertainty_is_not_invalidity() -> None:
    report = assess(pd.DataFrame({"value": [Decimal("1e999"), Decimal("2")]}))
    assert issue(report, "numeric_precision_limit").severity == Severity.WARNING
    assert not issue(report, "numeric_precision_limit").affects_score
    assert dimension(report, Dimension.VALIDITY).score == 100
    assert dimension(report, Dimension.VALIDITY).indicators["unrepresentable_count"] == 1


@pytest.mark.parametrize("other_columns", [1, 19])
def test_unknown_types_report_uncertainty(other_columns: int) -> None:
    frame = pd.DataFrame(
        {
            "mixed": pd.Series([1, "x", True], dtype=object),
            **{f"value{index}": [1, 2, 3] for index in range(other_columns)},
        }
    )
    report = assess(frame)
    found = issue(report, "ambiguous_semantic_type")
    assert found.severity == (Severity.WARNING if other_columns == 1 else Severity.INFO)
    assert not found.affects_score
    assert dimension(report, Dimension.VALIDITY).score == 100


def test_numeric_like_and_datetime_candidates_are_advisory() -> None:
    report = assess(
        pd.DataFrame(
            {"salary": ["001", "002", "003"], "date": ["2025-01-01", "2025-01-02", "2025-01-03"]}
        )
    )
    assert issue(report, "numeric_like_text").severity == Severity.INFO
    assert issue(report, "datetime_candidate").severity == Severity.INFO
    assert dimension(report, Dimension.VALIDITY).score is None
    assert report.overall_score == 100
    assert report.assessed_dimension_count == 2
    assert "unassessed properties" in report.summary


def test_datetime_uncertainty_is_reviewable() -> None:
    report = assess(
        pd.DataFrame(
            {
                "date": pd.Series(
                    [datetime(2025, 1, 1), datetime(2025, 1, 2, tzinfo=UTC)], dtype=object
                )
            }
        )
    )
    assert issue(report, "datetime_uncertainty").severity == Severity.WARNING
    assert not issue(report, "datetime_uncertainty").affects_score


def test_potential_category_fragmentation_is_bounded_and_private() -> None:
    frame = pd.DataFrame({"city": ["North", "north", " NORTH ", "South", None]})
    report = assess(frame)
    found = issue(report, "potential_category_fragmentation")
    assert found.severity == Severity.WARNING
    assert found.affected_rows == 2
    assert found.affected_percentage == 50
    assert found.value == 2
    assert dimension(report, Dimension.CONSISTENCY).score == 50
    assert dimension(report, Dimension.COMPLETENESS).score == 80
    assert dimension(report, Dimension.CONSISTENCY).indicators["categorical_missing_count"] == 1
    assert "North" not in report.model_dump_json()
    assert "potentially" in found.message


def test_top_n_coverage_and_truncated_labels_are_explicit() -> None:
    frame = pd.DataFrame({"city": ["North", "north", "South", "West"]})
    partial = QualityEngine().evaluate(make_profile(frame, ProfileOptions(top_n=1)))
    consistency = dimension(partial, Dimension.CONSISTENCY)
    assert consistency.score == 100
    assert consistency.indicators["category_observation_percentage"] == 25
    truncated = QualityEngine().evaluate(
        make_profile(frame, ProfileOptions(category_label_max_length=2))
    )
    assert dimension(truncated, Dimension.CONSISTENCY).score is None
    assert not any(
        item.id.startswith("potential_category_fragmentation") for item in truncated.issues
    )


def test_constant_and_high_cardinality_categories_are_not_penalized() -> None:
    frame = pd.DataFrame(
        {
            "country": ["India"] * 30,
            "category": pd.Categorical([f"item-{index}" for index in range(30)]),
        }
    )
    report = assess(frame)
    assert report.overall_score == 100
    assert issue(report, "constant_column").severity == Severity.INFO
    assert issue(report, "high_cardinality_context").severity == Severity.INFO
    assert dimension(report, Dimension.CONSISTENCY).score == 100


def test_indistinguishable_rendered_categories_are_not_invented_variants() -> None:
    report = assess(pd.DataFrame({"category": pd.Categorical([1, "1", 2, "2"])}))
    consistency = dimension(report, Dimension.CONSISTENCY)
    assert consistency.score is None
    assert consistency.indicators["excluded_ambiguous_labels"] == 4
    assert not any(
        item.id.startswith("potential_category_fragmentation:") for item in report.issues
    )


def test_numeric_category_codes_are_excluded_from_outlier_score() -> None:
    report = assess(pd.DataFrame({"category": pd.Categorical([1, 2, 3, 4, 5, 1000])}))
    assert dimension(report, Dimension.OUTLIER_HEALTH).score is None
    assert report.overall_score == 100
    # Even an externally supplied profile with numeric summaries for a categorical
    # role must not turn category codes into outlier defects.
    profile = make_profile(pd.DataFrame({"category": [1, 2, 3, 4, 5, 1000]}))
    categorical = profile.columns[0].model_copy(update={"semantic_type": "categorical"})
    report = QualityEngine().evaluate(profile.model_copy(update={"columns": (categorical,)}))
    assert dimension(report, Dimension.OUTLIER_HEALTH).score is None
    assert dimension(report, Dimension.OUTLIER_HEALTH).indicators["excluded_context_columns"] == 1


def test_skewness_alone_is_not_a_quality_penalty() -> None:
    profile = make_profile(pd.DataFrame({"value": [index**2 for index in range(1, 51)]}))
    stats = profile.columns[0].numeric_statistics
    assert stats is not None and stats.skewness is not None and stats.skewness > 0.5
    report = QualityEngine().evaluate(profile)
    assert report.overall_score == 100
    assert not any(item.category == IssueCategory.OUTLIER for item in report.issues)


@pytest.mark.parametrize(
    ("values", "expected_count", "severity"),
    [
        (list(range(100)), 0, None),
        (list(range(1000)) + [1000000], 1, Severity.INFO),
        (list(range(20)) + [1000, 2000], 2, Severity.WARNING),
    ],
    ids=["no-outliers", "few", "substantial"],
)
def test_exact_outlier_counts(
    values: list[int], expected_count: int, severity: Severity | None
) -> None:
    profile = make_profile(pd.DataFrame({"value": values}))
    stats = profile.columns[0].numeric_statistics
    assert stats is not None and stats.outliers is not None
    assert stats.outliers.status == "assessed"
    assert stats.outliers.count == expected_count
    report = QualityEngine().evaluate(profile)
    score = dimension(report, Dimension.OUTLIER_HEALTH)
    assert score.score == round(100 * (1 - expected_count / len(values)), 2)
    found = [item for item in report.issues if item.category == IssueCategory.OUTLIER]
    if severity is None:
        assert not found
    else:
        assert found[0].severity == severity
        assert found[0].affected_rows == expected_count
        assert "may be legitimate" in found[0].message
        assert "invalid" not in found[0].message.lower()


@pytest.mark.parametrize(
    ("values", "status"),
    [
        ([1, 2, 3], "insufficient_data"),
        ([1] * 10, "zero_iqr"),
        ([1] * 9 + [100], "zero_iqr"),
        ([-1e308, -1e308, 1e308, 1e308], "unrepresentable_fences"),
    ],
)
def test_unassessable_outliers_are_not_silently_perfect(values: list[float], status: str) -> None:
    profile = make_profile(pd.DataFrame({"value": values}))
    stats = profile.columns[0].numeric_statistics
    assert stats is not None and stats.outliers is not None
    assert stats.outliers.status == status
    assert stats.outliers.count is None
    report = QualityEngine().evaluate(profile)
    assert dimension(report, Dimension.OUTLIER_HEALTH).status == ScoreStatus.NOT_ASSESSED
    assert dimension(report, Dimension.OUTLIER_HEALTH).effective_weight == 0


def test_legacy_profile_without_outlier_extension_still_works() -> None:
    data = make_profile(pd.DataFrame({"value": range(10)})).model_dump()
    data["columns"][0]["numeric_statistics"].pop("outliers")
    report = QualityEngine().evaluate(DatasetProfile.model_validate(data))
    assert dimension(report, Dimension.OUTLIER_HEALTH).score is None


def test_infinite_values_are_excluded_from_outlier_denominator() -> None:
    profile = make_profile(pd.DataFrame({"value": list(range(20)) + [1000, math.inf, math.nan]}))
    stats = profile.columns[0].numeric_statistics
    assert stats is not None and stats.outliers is not None
    assert stats.outliers.finite_count == 21
    assert stats.outliers.count == 1
    assert stats.outliers.percentage == pytest.approx(100 / 21)


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (100, ScoreStatus.EXCELLENT),
        (90, ScoreStatus.EXCELLENT),
        (89.99, ScoreStatus.GOOD),
        (75, ScoreStatus.GOOD),
        (74.99, ScoreStatus.NEEDS_ATTENTION),
        (60, ScoreStatus.NEEDS_ATTENTION),
        (59.99, ScoreStatus.POOR),
        (40, ScoreStatus.POOR),
        (39.99, ScoreStatus.CRITICAL),
        (0, ScoreStatus.CRITICAL),
        (None, ScoreStatus.NOT_ASSESSED),
    ],
)
def test_status_boundaries(value: float | None, expected: ScoreStatus) -> None:
    assert score_status(value) == expected


def test_weighted_score_is_reproducible_from_components() -> None:
    evidence = {
        name: DimensionEvidence(
            affected_count=index * 10, evaluated_count=100, indicators={}, explanation="test"
        )
        for index, name in enumerate(Dimension)
    }
    scores = score_dimensions(evidence, ())
    assert math.fsum(DIMENSION_WEIGHTS.values()) == 1
    assert math.fsum(item.effective_weight for item in scores) == 1
    assert overall_score(scores) == 83.5
    assert [item.score for item in scores] == [100, 90, 80, 70, 60]
    assert all(0 <= item.score <= 100 for item in scores if item.score is not None)
    evidence[Dimension.COMPLETENESS] = DimensionEvidence(
        affected_count=100, evaluated_count=100, indicators={}, explanation="test"
    )
    assert overall_score(score_dimensions(evidence, ())) == 53.5


def test_unavailable_dimension_weights_are_renormalized() -> None:
    report = assess(pd.DataFrame({"text": ["1", "2", "3"]}))
    assert report.assessed_dimension_count == 2
    assert dimension(report, Dimension.COMPLETENESS).effective_weight == 0.6
    assert dimension(report, Dimension.UNIQUENESS).effective_weight == 0.4
    assert sum(item.weight for item in report.dimensions) == pytest.approx(1)


@pytest.mark.parametrize(
    "frame",
    [
        pd.DataFrame(),
        pd.DataFrame(index=range(3)),
        pd.DataFrame({"value": pd.Series(dtype="float64")}),
    ],
)
def test_empty_and_zero_column_datasets(frame: pd.DataFrame) -> None:
    report = assess(frame)
    assert report.overall_score is None
    assert report.overall_status == ScoreStatus.NOT_ASSESSED
    assert report.assessed_dimension_count == 0
    json.dumps(report.model_dump(mode="json"), allow_nan=False)


def test_all_null_and_single_row_datasets() -> None:
    null_report = assess(pd.DataFrame({"a": [None] * 4, "b": [math.nan] * 4}))
    assert null_report.critical_issue_count >= 2
    assert dimension(null_report, Dimension.COMPLETENESS).score == 0
    assert null_report.overall_score == 10
    single = assess(pd.DataFrame({"value": [3]}))
    assert single.overall_score == 100
    assert dimension(single, Dimension.OUTLIER_HEALTH).score is None


def test_determinism_source_immutability_and_issue_integrity() -> None:
    frame = pd.DataFrame(
        {
            "income:a": [1.0, 1.0, None, math.inf, -math.inf],
            "city": ["North", "north", "NORTH", None, "South"],
            "notes": ["private contents"] * 5,
        }
    )
    frame.attrs["source"] = "preserved"
    before = frame.copy(deep=True)
    profile = make_profile(frame)
    before_profile = profile.model_dump_json()
    first = QualityEngine().evaluate(profile)
    second = QualityEngine().evaluate(profile)
    assert first.model_dump_json() == second.model_dump_json()
    assert profile.model_dump_json() == before_profile
    assert_frame_equal(frame, before, check_exact=True)
    assert frame.attrs == before.attrs
    assert len({item.id for item in first.issues}) == len(first.issues)
    assert any("income%3Aa" in item.id for item in first.issues)
    assert (
        first.total_issues
        == first.critical_issue_count + first.warning_issue_count + first.info_issue_count
    )
    assert [item.issue_id for item in first.recommendations] == [item.id for item in first.issues]
    assert all(item.recommendation for item in first.issues)
    assert "North" not in first.model_dump_json()
    assert "private contents" not in first.model_dump_json()
    assert "generated_at" not in first.model_dump()
    json.dumps(first.model_dump(mode="json"), allow_nan=False)


def test_score_models_reject_nonfinite_numbers() -> None:
    data = assess(pd.DataFrame({"value": [1]})).model_dump()
    for score in (math.nan, math.inf, -1, 101):
        with pytest.raises(ValidationError):
            DatasetQualityReport.model_validate({**data, "overall_score": score})
