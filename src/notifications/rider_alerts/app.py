"""Rider alerts: OrderPlaced -> one email to every rider (SNS topic).

Riders are subscribed to the topic by the stack itself, so they only need to
click the AWS confirmation link once. The email holds what to deliver and
where, never who the customer is.
"""
import os

import boto3

from onward_common.idempotency import run_once
from onward_common.log import log
from onward_common.messaging import eventbridge_detail, process_sqs_batch, require

sns = boto3.client("sns")
TOPIC = os.environ["RIDER_TOPIC_ARN"]
APP_URL = os.environ.get("APP_URL", "")


def handle(record):
    _, detail = eventbridge_detail(record, ("OrderPlaced",))
    require(detail, "orderId", "items", "address")
    order_id = detail["orderId"]

    def send():
        sns.publish(
            TopicArn=TOPIC,
            Subject=f"New Onward order {order_id[:8]}",
            Message=(
                "A new order is waiting for a rider.\n\n"
                f"Order: {order_id}\n"
                f"Items: {detail['items']}\n"
                f"Deliver to: {detail['address']}\n\n"
                f"Open the Onward app to deliver it: {APP_URL}\n"
            ),
        )

    if run_once(f"rider-alert#{order_id}", send):
        log("info", "riders alerted", orderId=order_id)


def handler(event, context):
    return process_sqs_batch(event, handle)
