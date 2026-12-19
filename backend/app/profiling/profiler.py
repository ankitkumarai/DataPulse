"""Exact DataFrame profiling without HTTP, storage, cleaning, or mutation."""

from uuid import UUID

import pandas as pd
from pandas.api.types import is_scalar

from backend.app.profiling.errors import ProfileInputError
from backend.app.profiling.models import (
    SEMANTIC_TYPES,
    ColumnProfile,
    DatasetProfile,
    ProfileOptions,
)
from backend.app.profiling.statistics import (
    categorical_statistics,
    datetime_statistics,
    numeric_statistics,
    percentage,
    text_statistics,
)
from backend.app.profiling.type_inference import infer_semantic_type


class DatasetProfiler:
    def __init__(self, options: ProfileOptions | None = None) -> None:
        self.options = options if options is not None else ProfileOptions()

    def _column(self, series: pd.Series) -> ColumnProfile:
        # Reject nested/unhashable cells explicitly; CSV/XLSX ingestion yields scalars.
        if not all(is_scalar(value) for value in series):
            raise ProfileInputError("Profiling supports scalar cells only, not nested objects.")
        non_null = series.dropna()
        unique_count = int(non_null.nunique(dropna=True))
        row_count, non_null_count = len(series), len(non_null)
        missing_count = row_count - non_null_count
        inference = infer_semantic_type(series, non_null, unique_count, self.options)
        kind = inference.semantic_type
        return ColumnProfile(
            outer_whitespace_count=sum(
                isinstance(value, str) and value != value.strip() for value in non_null
            ),
            column_name=str(series.name),
            pandas_dtype=str(series.dtype),
            inferred_dtype=inference.inferred_dtype,
            semantic_type=kind,
            inference_reasons=inference.reasons,
            identifier_signals=inference.identifier_signals,
            numeric_like=inference.numeric_like,
            row_count=row_count,
            missing_count=missing_count,
            missing_percentage=percentage(missing_count, row_count),
            non_null_count=non_null_count,
            unique_count=unique_count,
            unique_percentage=percentage(unique_count, non_null_count),
            is_constant=unique_count == 1,
            is_all_null=row_count > 0 and non_null_count == 0,
            is_potential_identifier=kind == "identifier",
            is_high_cardinality=(
                unique_count >= self.options.high_cardinality_min_unique
                and unique_count / max(non_null_count, 1) >= self.options.high_cardinality_min_ratio
            ),
            numeric_statistics=numeric_statistics(non_null) if inference.native_numeric else None,
            categorical_statistics=(
                categorical_statistics(non_null, self.options)
                if kind in {"categorical", "boolean"}
                else None
            ),
            text_statistics=text_statistics(non_null) if kind == "text" else None,
            datetime_statistics=(
                datetime_statistics(non_null, is_candidate=kind == "datetime_candidate")
                if kind in {"datetime", "datetime_candidate"}
                else None
            ),
        )

    def profile(
        self,
        dataframe: pd.DataFrame,
        *,
        dataset_id: UUID,
        original_filename: str | None = None,
    ) -> DatasetProfile:
        if not dataframe.columns.is_unique or any(
            not isinstance(name, str) or not name.strip() for name in dataframe.columns
        ):
            raise ProfileInputError("Profiling requires unique, non-blank string column names.")
        columns = tuple(self._column(dataframe[name]) for name in dataframe.columns)
        row_count, column_count = dataframe.shape
        missing = sum(column.missing_count for column in columns)
        duplicates = (
            int(dataframe.duplicated(keep="first").sum()) if column_count else max(row_count - 1, 0)
        )
        return DatasetProfile(
            dataset_id=dataset_id,
            original_filename=original_filename,
            options=self.options,
            row_count=row_count,
            column_count=column_count,
            memory_usage_bytes=int(dataframe.memory_usage(index=True, deep=True).sum()),
            columns=columns,
            missing_cell_count=missing,
            missing_percentage=percentage(missing, row_count * column_count),
            duplicate_row_count=duplicates,
            duplicate_row_percentage=percentage(duplicates, row_count),
            semantic_type_counts={
                kind: sum(column.semantic_type == kind for column in columns)
                for kind in SEMANTIC_TYPES
            },
            constant_columns=tuple(column.column_name for column in columns if column.is_constant),
            high_cardinality_columns=tuple(
                column.column_name for column in columns if column.is_high_cardinality
            ),
            potential_identifier_columns=tuple(
                column.column_name for column in columns if column.is_potential_identifier
            ),
            positive_infinity_count=sum(
                column.numeric_statistics.positive_infinity_count
                for column in columns
                if column.numeric_statistics is not None
            ),
            negative_infinity_count=sum(
                column.numeric_statistics.negative_infinity_count
                for column in columns
                if column.numeric_statistics is not None
            ),
        )
