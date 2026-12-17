"""Reliable message handling shared by every queue consumer.

* Each record in an SQS batch is handled on its own. If one fails, only that
  record is reported back (ReportBatchItemFailures), so a bad message never
  holds up the good ones next to it.
* A record that can never succeed (bad JSON, missing fields) raises
  PoisonMessage. We copy it straight to the queue's dead-letter queue with the
  reason attached, instead of retrying it pointlessly.
* Any other error is treated as temporary: the message becomes visible again
  and is retried. After maxReceiveCount attempts SQS moves it to the DLQ on
  its own, where it waits to be redriven once the fault is fixed.
"""
import json
import os

import boto3

from .log import log

_sqs = boto3.client("sqs")


class PoisonMessage(Exception):
    """The message is malformed or refers to something that cannot exist."""


def eventbridge_detail(record: dict, expected_types: tuple) -> tuple:
    """Unwrap an EventBridge event delivered to SQS. Returns (detail_type, detail)."""
    try:
        envelope = json.loads(record["body"])
    except (KeyError, TypeError, json.JSONDecodeError):
        raise PoisonMessage("Body is not valid JSON")
    if not isinstance(envelope, dict):
        raise PoisonMessage("Body is not a JSON object")
    detail_type = envelope.get("detail-type")
    detail = envelope.get("detail")
    if detail_type not in expected_types:
        raise PoisonMessage(f"Unexpected event type {detail_type!r}")
    if not isinstance(detail, dict):
        raise PoisonMessage("Event has no detail object")
    return detail_type, detail


def require(detail: dict, *names: str) -> None:
    missing = [n for n in names if not detail.get(n)]
    if missing:
        raise PoisonMessage(f"Missing field(s): {', '.join(missing)}")


def _park(record: dict, reason: str) -> None:
    """Copy a poison message to the dead-letter queue with the reason attached."""
    dlq_url = os.environ["DEAD_LETTER_QUEUE_URL"]
    _sqs.send_message(
        QueueUrl=dlq_url,
        MessageBody=record.get("body") or "",
        MessageAttributes={
            "rejectReason": {"DataType": "String", "StringValue": reason[:1000]},
            "sourceQueue": {"DataType": "String", "StringValue": record.get("eventSourceARN", "unknown")},
            "originalMessageId": {"DataType": "String", "StringValue": record.get("messageId", "unknown")},
        },
    )


def process_sqs_batch(event: dict, handle) -> dict:
    failures = []
    for record in event.get("Records", []):
        message_id = record.get("messageId")
        try:
            handle(record)
        except PoisonMessage as e:
            log("warning", "poison message set aside", messageId=message_id, reason=str(e))
            try:
                _park(record, str(e))
            except Exception as park_error:  # retry later rather than lose it
                log("error", "could not park poison message", messageId=message_id, error=str(park_error))
                failures.append({"itemIdentifier": message_id})
        except Exception as e:
            log("error", "message failed, will retry", messageId=message_id, error=repr(e))
            failures.append({"itemIdentifier": message_id})
    return {"batchItemFailures": failures}
