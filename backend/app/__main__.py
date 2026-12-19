"""Run the development backend with the configured host and port."""

import uvicorn

from backend.app.core.config import Settings


def main() -> None:
    settings = Settings()
    uvicorn.run("backend.app.main:app", host=settings.api_host, port=settings.api_port)


if __name__ == "__main__":
    main()
