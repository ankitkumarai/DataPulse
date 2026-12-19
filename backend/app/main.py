"""FastAPI composition root; keep business logic outside this module."""

from fastapi import FastAPI

from backend.app.analysis.models import EDAOptions
from backend.app.analysis.service import EDAService
from backend.app.api.analysis import router as analysis_router
from backend.app.api.ask import router as ask_router
from backend.app.api.cleaned import router as cleaned_router
from backend.app.api.cleaning import cleaning_error_handler
from backend.app.api.cleaning import router as cleaning_router
from backend.app.api.dashboard import dashboard_error_handler
from backend.app.api.dashboard import router as dashboard_router
from backend.app.api.datasets import ingestion_error_handler, profile_error_handler
from backend.app.api.datasets import router as datasets_router
from backend.app.api.decision import router as decision_router
from backend.app.api.export import export_error_handler
from backend.app.api.export import router as export_router
from backend.app.api.health import router as health_router
from backend.app.api.insights import router as insights_router
from backend.app.api.reports import report_error_handler
from backend.app.api.reports import router as reports_router
from backend.app.api.visualization import router as visualization_router
from backend.app.api.visualization import visualization_error_handler
from backend.app.ask.models import AskOptions
from backend.app.ask.service import AskService
from backend.app.cleaning.errors import CleaningError
from backend.app.cleaning.export_service import CleanedExportService
from backend.app.cleaning.service import CleaningService
from backend.app.core.config import Settings
from backend.app.core.logging import configure_logging
from backend.app.dashboard.errors import DashboardError
from backend.app.dashboard.repository import InMemoryDashboardRepository
from backend.app.dashboard.service import DashboardService
from backend.app.decision.service import CleaningDecisionService
from backend.app.export.errors import ExportError
from backend.app.export.models import ExportOptions
from backend.app.export.service import DashboardExportService
from backend.app.ingestion.errors import IngestionError
from backend.app.ingestion.registry import InMemoryDatasetRegistry
from backend.app.ingestion.service import DatasetService
from backend.app.insights.service import InsightService
from backend.app.profiling.errors import ProfileInputError
from backend.app.profiling.models import ProfileOptions
from backend.app.profiling.service import ProfilingService
from backend.app.quality.service import QualityService
from backend.app.reports.errors import ReportError
from backend.app.reports.service import ReportService
from backend.app.visualization.errors import VisualizationError
from backend.app.visualization.service import VisualizationService


def create_app(settings: Settings | None = None) -> FastAPI:
    """Build an application with validated configuration."""
    config = settings if settings is not None else Settings()
    configure_logging()
    application = FastAPI(title=config.app_name, version="0.1.0", debug=config.debug)
    datasets = DatasetService(config, InMemoryDatasetRegistry())
    application.state.dataset_service = datasets
    application.state.eda_service = EDAService(datasets)
    application.state.insight_service = InsightService(
        datasets,
        config.insight_options(),
        eda_options=EDAOptions(top_n_categories=config.profile_top_n),
    )
    application.state.visualization_service = VisualizationService(
        datasets, config.visualization_options()
    )
    application.state.ask_service = AskService(
        datasets,
        application.state.visualization_service,
        AskOptions.model_validate(
            {name: getattr(config, f"ask_{name}") for name in AskOptions.model_fields}
        ),
    )
    application.state.report_service = ReportService(
        datasets,
        application.state.insight_service,
        profile_top_n=config.profile_top_n,
        visualization_options=config.visualization_options(),
        options=config.report_options(),
    )
    application.state.dashboard_service = DashboardService(
        datasets, application.state.visualization_service, InMemoryDashboardRepository()
    )
    application.state.dashboard_export_service = DashboardExportService(
        application.state.dashboard_service,
        datasets,
        application.state.visualization_service.artifacts,
        application.state.report_service,
        ExportOptions(
            max_pages=config.export_max_pages,
            max_file_size_mb=config.export_max_file_size_mb,
            max_seconds=config.export_max_seconds,
        ),
    )
    application.state.cleaning_service = CleaningService(datasets)
    profiling = ProfilingService(datasets, ProfileOptions(top_n=config.profile_top_n))
    application.state.profiling_service = profiling
    application.state.quality_service = QualityService(profiling)
    application.state.decision_service = CleaningDecisionService(
        profiling, application.state.quality_service
    )
    application.state.cleaned_export_service = CleanedExportService(
        datasets, application.state.decision_service, application.state.cleaning_service, config
    )
    application.add_exception_handler(IngestionError, ingestion_error_handler)
    application.add_exception_handler(ProfileInputError, profile_error_handler)
    application.add_exception_handler(CleaningError, cleaning_error_handler)
    application.add_exception_handler(VisualizationError, visualization_error_handler)
    application.add_exception_handler(ReportError, report_error_handler)
    application.add_exception_handler(DashboardError, dashboard_error_handler)
    application.add_exception_handler(ExportError, export_error_handler)
    application.include_router(health_router)
    application.include_router(datasets_router)
    application.include_router(cleaning_router)
    application.include_router(cleaned_router)
    application.include_router(decision_router)
    application.include_router(analysis_router)
    application.include_router(visualization_router)
    application.include_router(insights_router)
    application.include_router(reports_router)
    application.include_router(dashboard_router)
    application.include_router(export_router)
    application.include_router(ask_router)
    return application


app = create_app()
