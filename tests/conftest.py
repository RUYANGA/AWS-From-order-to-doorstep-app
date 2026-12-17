import importlib.util
import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "src" / "layers" / "common"))

os.environ.setdefault("AWS_DEFAULT_REGION", "eu-west-1")
os.environ.setdefault("AWS_ACCESS_KEY_ID", "testing")
os.environ.setdefault("AWS_SECRET_ACCESS_KEY", "testing")
os.environ.setdefault("EVENT_BUS_NAME", "onward-test-events")
os.environ.setdefault("EVENT_SOURCE", "onward.test")
os.environ.setdefault("ORDERS_TABLE", "orders")
os.environ.setdefault("DELIVERIES_TABLE", "deliveries")
os.environ.setdefault("PHOTOS_BUCKET", "photos")
os.environ.setdefault("LEDGER_TABLE", "ledger")
os.environ.setdefault("DEAD_LETTER_QUEUE_URL", "https://sqs.eu-west-1.amazonaws.com/123456789012/dlq")
os.environ.setdefault("RIDER_TOPIC_ARN", "arn:aws:sns:eu-west-1:123456789012:riders")
os.environ.setdefault("CUSTOMER_TOPIC_ARN", "arn:aws:sns:eu-west-1:123456789012:customers")


def load(relative: str, name: str):
    """Load a function's app.py under a unique module name."""
    spec = importlib.util.spec_from_file_location(name, ROOT / "src" / relative / "app.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module
