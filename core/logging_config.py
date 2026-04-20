import logging
from logging.handlers import TimedRotatingFileHandler

import config


_STANDARD_RECORD_FIELDS = set(logging.makeLogRecord({}).__dict__.keys())


class ContextFormatter(logging.Formatter):
    """Appends logger extra fields to the rendered message."""

    def format(self, record):
        message = super().format(record)
        extra_parts = []

        for key in sorted(record.__dict__.keys()):
            if key in _STANDARD_RECORD_FIELDS or key.startswith("_"):
                continue

            value = record.__dict__[key]
            if value is None:
                continue

            extra_parts.append(f"{key}={value}")

        if extra_parts:
            return f"{message} | {' '.join(extra_parts)}"
        return message


def setup_logging():
    """Configures the root logger for console and optional file output."""
    root_logger = logging.getLogger()
    if getattr(root_logger, "_aura_logging_configured", False):
        return root_logger

    root_logger.setLevel(_get_log_level(config.LOG_LEVEL))
    formatter = ContextFormatter(config.LOG_FORMAT)

    console_handler = logging.StreamHandler()
    console_handler.setLevel(_get_log_level(config.LOG_LEVEL))
    console_handler.setFormatter(formatter)
    root_logger.addHandler(console_handler)

    if config.LOG_TO_FILE:
        try:
            config.LOG_DIR.mkdir(parents=True, exist_ok=True)
            file_handler = TimedRotatingFileHandler(
                filename=str(config.LOG_DIR / "aura.log"),
                when="midnight",
                backupCount=config.LOG_BACKUP_COUNT,
                encoding="utf-8",
            )
            file_handler.setLevel(_get_log_level(config.LOG_LEVEL))
            file_handler.setFormatter(formatter)
            root_logger.addHandler(file_handler)
        except OSError as exc:
            root_logger.warning(
                "File logging could not be initialized. Continuing with console logging only.",
                extra={"error": str(exc), "log_dir": str(config.LOG_DIR)},
            )

    root_logger._aura_logging_configured = True
    root_logger.debug("Logging configured.", extra={"stage": "startup"})
    return root_logger


def _get_log_level(level_name):
    return getattr(logging, str(level_name).upper(), logging.INFO)