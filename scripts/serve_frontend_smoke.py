"""Isolated live API and synthetic fixtures for frontend and dashboard browser checks."""

import os
import tempfile
from pathlib import Path

import uvicorn

from backend.app.core.config import Settings
from backend.tests.test_cleaned_export import sample
from backend.tests.test_insights import rich_frame
from backend.tests.test_visualization_intelligence import example


def main() -> None:
    os.environ["DEBUG"] = "false"
    from backend.app.main import create_app

    workspace = Path(__file__).resolve().parents[1]
    artifacts = workspace / "frontend" / ".browser-artifacts"
    artifacts.mkdir(exist_ok=True)
    frame = rich_frame()
    frame.to_csv(artifacts / "workflow.csv", index=False)
    frame.to_excel(artifacts / "workflow.xlsx", index=False)
    for extension in ("csv", "xlsx"):
        (artifacts / f"cleaning.{extension}").write_bytes(sample(extension))
    example("employee").to_excel(artifacts / "intelligence.xlsx", index=False)
    ask_frame = frame.rename(columns={"amount": "revenue", "category": "region"})
    ask_frame["region"] = ["West"] * 18 + ["East"] * 2
    ask_frame.to_excel(artifacts / "ask.xlsx", index=False)
    temporary_root = (workspace / ".pytest_cache").resolve()
    temporary_root.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix="frontend-live-", dir=temporary_root) as directory:
        scratch = Path(directory).resolve()
        assert scratch.is_relative_to(temporary_root)
        app = create_app(Settings(data_dir=scratch, debug=False, insights_llm_enabled=False))
        uvicorn.run(app, host="127.0.0.1", port=8020, log_level="warning")


if __name__ == "__main__":
    main()
