"""Configure process diagnostics for the CLI and the local table server."""

import logging
from logging.handlers import RotatingFileHandler
from pathlib import Path


LEVELS = ("DEBUG", "INFO", "WARNING", "ERROR", "CRITICAL")


def configure_logging(level, filename=None):
    if level not in LEVELS:
        raise ValueError("日志级别须为 " + "、".join(LEVELS))
    handlers = [logging.StreamHandler()]
    if filename:
        path = Path(filename).expanduser()
        path.parent.mkdir(parents=True, exist_ok=True)
        handlers.append(RotatingFileHandler(path, maxBytes=5 * 1024 * 1024, backupCount=3, encoding="utf-8"))
    logging.basicConfig(level=level, format="%(asctime)s %(levelname)s %(name)s %(message)s",
                        datefmt="%Y-%m-%d %H:%M:%S", handlers=handlers, force=True)
