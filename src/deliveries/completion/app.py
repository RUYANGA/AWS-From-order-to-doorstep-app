"""Delivery completion: S3 'Object Created' for a proof photo -> delivery complete.

Completing on the storage event (not on a separate API call) means a delivery
can only be marked done once the photo really exists in the bucket.
"""
import os
import time
from urllib.parse import unquote_plus

import boto3
from botocore.exceptions import ClientError

from onward_common.log import log
from onward_common.messaging import PoisonMessage, eventbridge_detail, process_sqs_batch

table = boto3.resource("dynamodb").Table(os.environ["DELIVERIES_TABLE"])


def handle(record):
    _, detail = eventbridge_detail(record, ("Object Created",))
    key = unquote_plus(((detail.get("object") or {}).get("key")) or "")
    parts = key.split("/")
    if len(parts) != 3 or parts[0] != "proofs" or not parts[1] or not parts[2]:
        raise PoisonMessage(f"Unexpected photo key {key!r}")
    _, order_id, rider_id = parts

    try:
        table.update_item(
            Key={"orderId": order_id},
            UpdateExpression="SET #s = :delivered, deliveredAt = :at, deliveredBy = :rider, photoKey = :key",
            ConditionExpression="attribute_exists(orderId) AND #s = :open",
            ExpressionAttributeNames={"#s": "status"},
            ExpressionAttributeValues={
                ":delivered": "DELIVERED",
                ":open": "OPEN",
                ":at": int(time.time()),
                ":rider": rider_id,
                ":key": key,
            },
        )
        log("info", "delivery completed", orderId=order_id, rider=rider_id)
    except ClientError as e:
        if e.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise
        existing = table.get_item(Key={"orderId": order_id}).get("Item")
        if existing is None:
            # Could be a photo that arrived before intake caught up after an
            # outage; retry rather than discard, the DLQ catches the rest.
            raise RuntimeError(f"No delivery yet for order {order_id}")
        log("info", "delivery already complete, duplicate ignored", orderId=order_id)


def handler(event, context):
    return process_sqs_batch(event, handle)
