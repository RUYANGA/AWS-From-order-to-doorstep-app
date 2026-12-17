"""Structured JSON logging so every log line can be searched in CloudWatch Logs Insights."""
import json
import logging
import os

_logger = logging.getLogger("onward")
_logger.setLevel(os.environ.get("LOG_LEVEL", "INFO"))


def log(level: str, message: str, **fields):
    """Write one JSON log line, e.g. log("info", "order saved", orderId=...)."""
    record = {"message": message, **fields}
    getattr(_logger, level.lower(), _logger.info)(json.dumps(record, default=str))
