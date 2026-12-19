"""Minimal standard-library logging without configuration or payload dumps."""

import logging


def configure_logging() -> None:
    """Install a development handler only if the host has not configured logging."""
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s: %(message)s",
    )
    # PDF font subsetting logs glyph inventories at INFO. Keep those out of application logs.
    logging.getLogger("fontTools.subset").setLevel(logging.WARNING)
