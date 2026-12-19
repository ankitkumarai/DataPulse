"""One profile, one quality assessment, no execution or second load."""

from uuid import UUID

from backend.app.decision.engine import CleaningDecisionEngine
from backend.app.decision.models import CleaningPlan
from backend.app.profiling.service import ProfilingService
from backend.app.quality.service import QualityService


class CleaningDecisionService:
    def __init__(self, profiling: ProfilingService, quality: QualityService) -> None:
        self._profiling = profiling
        self._quality = quality
        self._engine = CleaningDecisionEngine()

    def plan(self, dataset_id: UUID) -> CleaningPlan:
        profile = self._profiling.profile(dataset_id)
        return self._engine.evaluate(profile, self._quality.assess_profile(profile))
