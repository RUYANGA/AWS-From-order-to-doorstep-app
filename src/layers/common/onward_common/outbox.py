"""Turn DynamoDB Stream records into domain events on the EventBridge bus.

This is the "outbox" half of the stretch objective. A service only ever
writes to its own table. DynamoDB Streams records that change durably, in
order, for 24 hours. This relay reads the stream and announces the change.
If the relay or the bus is down, the stream position is not advanced, so the
change is announced as soon as it recovers: an order that was saved can never
be left silently unannounced.
"""
import json
import os

import boto3
from boto3.dynamodb.types import TypeDeserializer

from .log import log

_events = boto3.client("events")
_deserializer = TypeDeserializer()


def image(record: dict, which: str) -> dict:
    raw = record.get("dynamodb", {}).get(which)
    if not raw:
        return {}
    return {k: _plain(_deserializer.deserialize(v)) for k, v in raw.items()}


def _plain(value):
    # DynamoDB numbers come back as Decimal; events must be plain JSON.
    from decimal import Decimal

    if isinstance(value, Decimal):
        return int(value) if value == value.to_integral_value() else float(value)
    return value


def publish(source: str, detail_type: str, detail: dict, trace_id: str) -> None:
    result = _events.put_events(
        Entries=[
            {
                "EventBusName": os.environ["EVENT_BUS_NAME"],
                "Source": source,
                "DetailType": detail_type,
                "Detail": json.dumps(detail, default=str),
                "Resources": [],
                **({"TraceHeader": trace_id} if trace_id else {}),
            }
        ]
    )
    if result.get("FailedEntryCount"):
        raise RuntimeError(f"EventBridge rejected event: {result['Entries']}")


def relay(event: dict, to_events) -> dict:
    """Run to_events(record) -> list[(detail_type, detail)] for each stream record, in order.

    On the first failure we report that record's sequence number, so Lambda
    checkpoints just before it and retries from there. Nothing after it is
    skipped and nothing before it is re-sent.
    """
    source = os.environ["EVENT_SOURCE"]
    for record in event.get("Records", []):
        seq = record["dynamodb"]["SequenceNumber"]
        try:
            for detail_type, detail in to_events(record):
                publish(source, detail_type, detail, os.environ.get("_X_AMZN_TRACE_ID", ""))
                log("info", "event published", detailType=detail_type, orderId=detail.get("orderId"))
        except Exception as e:
            log("error", "relay failed, will retry from this record", sequenceNumber=seq, error=repr(e))
            return {"batchItemFailures": [{"itemIdentifier": seq}]}
    return {"batchItemFailures": []}
