"""Export backend OpenAPI contracts for frontend types and runtime validation."""

import json
import os
from pathlib import Path

from backend.app.core.config import Settings


def main() -> None:
    os.environ["DEBUG"] = "false"
    from backend.app.main import create_app

    target = Path(__file__).resolve().parents[1] / "frontend" / "types" / "openapi.json"
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(
        json.dumps(create_app(Settings(debug=False)).openapi(), indent=2) + "\n", encoding="utf-8"
    )


if __name__ == "__main__":
    main()
