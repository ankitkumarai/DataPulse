"""Create a real saved-cleaning response from the synthetic integration fixture."""

import os
import tempfile
from io import BytesIO
from pathlib import Path

from backend.app.cleaning.export_service import CleanedExportService
from backend.app.cleaning.service import CleaningService
from backend.app.core.config import Settings
from backend.app.decision.service import CleaningDecisionService
from backend.app.ingestion.registry import InMemoryDatasetRegistry
from backend.app.ingestion.service import DatasetService
from backend.app.profiling.service import ProfilingService
from backend.app.quality.service import QualityService
from backend.tests.test_cleaned_export import sample


def main() -> None:
    os.environ["DEBUG"] = "false"
    root = Path(__file__).resolve().parents[1]
    with tempfile.TemporaryDirectory(dir=root / ".pytest_cache", prefix="cleaned-example-") as temp:
        settings = Settings(data_dir=Path(temp), debug=False)
        datasets = DatasetService(settings, InMemoryDatasetRegistry())
        dataset = datasets.ingest(BytesIO(sample("xlsx")), "sample.xlsx")
        profile = ProfilingService(datasets)
        exports = CleanedExportService(
            datasets,
            CleaningDecisionService(profile, QualityService(profile)),
            CleaningService(datasets),
            settings,
        )
        result = exports.execute(dataset.dataset_id, exports.status(dataset.dataset_id).plan_hash)
        (root / "docs" / "cleaned-export-example.json").write_text(
            result.model_dump_json(indent=2) + "\n", encoding="utf-8"
        )
        assert result.result is not None
        print(
            f"Rows {result.result.original_row_count} -> {result.result.cleaned_row_count}; "
            f"APPLY {result.actions_proposed}, REVIEW {result.review_actions}, "
            f"ABSTAIN {result.abstained_actions}"
        )
        datasets.delete(dataset.dataset_id)


if __name__ == "__main__":
    main()
