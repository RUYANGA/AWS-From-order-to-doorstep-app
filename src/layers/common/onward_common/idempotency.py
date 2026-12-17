"""Run a side effect (sending an email) at most once per business key.

Messages are delivered at least once, so the same "order placed" event can
arrive twice. Before sending, we claim the key in DynamoDB with a conditional
write. A second copy finds the key already COMPLETED and does nothing.

If a function crashes after claiming but before finishing, the claim is
IN_PROGRESS with a short lock. Retries during the lock are deferred; after the
lock expires the work is retried. This makes duplicates possible only if the
crash happens in the few milliseconds between the email being accepted by SNS
and the ledger being marked COMPLETED.
"""
import os
import time

import boto3
from botocore.exceptions import ClientError

from .log import log

_table = None
LOCK_SECONDS = 60
KEEP_SECONDS = 30 * 24 * 3600


class StillInProgress(Exception):
    """Another invocation holds the claim; let SQS retry this message later."""


def _ledger():
    global _table
    if _table is None:
        _table = boto3.resource("dynamodb").Table(os.environ["LEDGER_TABLE"])
    return _table


def run_once(key: str, action) -> bool:
    """Run action() unless it already completed for this key. Returns True if it ran."""
    now = int(time.time())
    table = _ledger()
    try:
        table.put_item(
            Item={"pk": key, "status": "IN_PROGRESS", "lockUntil": now + LOCK_SECONDS, "expiresAt": now + KEEP_SECONDS},
            ConditionExpression="attribute_not_exists(pk) OR (#s = :inprog AND lockUntil < :now)",
            ExpressionAttributeNames={"#s": "status"},
            ExpressionAttributeValues={":inprog": "IN_PROGRESS", ":now": now},
        )
    except ClientError as e:
        if e.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise
        existing = table.get_item(Key={"pk": key}, ConsistentRead=True).get("Item", {})
        if existing.get("status") == "COMPLETED":
            log("info", "duplicate ignored", key=key)
            return False
        raise StillInProgress(key)

    try:
        action()
    except Exception:
        # Release the claim so the retry can run straight away.
        table.delete_item(Key={"pk": key})
        raise

    table.update_item(
        Key={"pk": key},
        UpdateExpression="SET #s = :done, completedAt = :now",
        ExpressionAttributeNames={"#s": "status"},
        ExpressionAttributeValues={":done": "COMPLETED", ":now": int(time.time())},
    )
    return True
