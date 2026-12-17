"""Orders status updater: OrderDelivered (from deliveries) -> mark my order delivered.

The orders service learns about deliveries only through this event; it never
reads the deliveries table. The conditional update makes a repeated event
harmless: only the first one changes PLACED to DELIVERED, so only one
OrderCompleted event (and one customer email) can ever follow.
"""
import os
import time

import boto3
from botocore.exceptions import ClientError

from onward_common.log import log
from onward_common.messaging import PoisonMessage, eventbridge_detail, process_sqs_batch, require

table = boto3.resource("dynamodb").Table(os.environ["ORDERS_TABLE"])


def handle(record):
    _, detail = eventbridge_detail(record, ("OrderDelivered",))
    require(detail, "orderId")
    order_id = detail["orderId"]
    try:
        table.update_item(
            Key={"orderId": order_id},
            UpdateExpression="SET #s = :delivered, deliveredAt = :at",
            ConditionExpression="attribute_exists(orderId) AND #s = :placed",
            ExpressionAttributeNames={"#s": "status"},
            ExpressionAttributeValues={
                ":delivered": "DELIVERED",
                ":placed": "PLACED",
                ":at": int(detail.get("deliveredAt") or time.time()),
            },
        )
        log("info", "order marked delivered", orderId=order_id)
    except ClientError as e:
        if e.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise
        existing = table.get_item(Key={"orderId": order_id}).get("Item")
        if existing is None:
            raise PoisonMessage(f"Unknown order {order_id}")
        log("info", "order already delivered, duplicate ignored", orderId=order_id)


def handler(event, context):
    return process_sqs_batch(event, handle)
