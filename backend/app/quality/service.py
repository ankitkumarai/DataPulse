"""Application quality service reusing the existing profiling service once."""

from uuid import UUID

from backend.app.profiling.models import DatasetProfile
from backend.app.profiling.service import ProfilingService
from backend.app.quality.engine import QualityEngine
from backend.app.quality.models import DatasetQualityReport


class QualityService:
    def __init__(self, profiling: ProfilingService) -> None:
        self._profiling = profiling
        self._engine = QualityEngine()

    def assess(self, dataset_id: UUID) -> DatasetQualityReport:
        return self.assess_profile(self._profiling.profile(dataset_id))

    def assess_profile(self, profile: DatasetProfile) -> DatasetQualityReport:
        """Assess an existing profile without loading or profiling again."""
        return self._engine.evaluate(profile)
