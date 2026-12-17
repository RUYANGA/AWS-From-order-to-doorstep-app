"""Delivery intake: OrderPlaced -> an open delivery in the Deliveries table.

The deliveries service keeps its own copy of what riders need (items and
address) and nothing about who the customer is.
"""
import os
import time

import boto3
from botocore.exceptions import ClientError

from onward_common.log import log
from onward_common.messaging import eventbridge_detail, process_sqs_batch, require

table = boto3.resource("dynamodb").Table(os.environ["DELIVERIES_TABLE"])


def handle(record):
    _, detail = eventbridge_detail(record, ("OrderPlaced",))
    require(detail, "orderId", "items", "address")
    try:
        table.put_item(
            Item={
                "orderId": detail["orderId"],
                "items": str(detail["items"])[:500],
                "address": str(detail["address"])[:300],
                "status": "OPEN",
                "placedAt": int(detail.get("placedAt") or time.time()),
            },
            ConditionExpression="attribute_not_exists(orderId)",
        )
        log("info", "delivery opened", orderId=detail["orderId"])
    except ClientError as e:
        if e.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise
        log("info", "delivery already exists, duplicate ignored", orderId=detail["orderId"])


def handler(event, context):
    return process_sqs_batch(event, handle)
