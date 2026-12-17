"""Customer alerts.

CustomerRegistered -> subscribe the customer's email to the customer topic
                      with a filter policy that matches only their own id.
OrderCompleted     -> publish once, tagged with the customer's id, so SNS
                      delivers it to that one customer and nobody else.
"""
import json
import os

import boto3

from onward_common.idempotency import run_once
from onward_common.log import log
from onward_common.messaging import eventbridge_detail, process_sqs_batch, require

sns = boto3.client("sns")
TOPIC = os.environ["CUSTOMER_TOPIC_ARN"]


def subscribe(detail):
    require(detail, "customerId", "email")
    customer_id = detail["customerId"]

    def do():
        sns.subscribe(
            TopicArn=TOPIC,
            Protocol="email",
            Endpoint=detail["email"],
            Attributes={"FilterPolicy": json.dumps({"customerId": [customer_id]})},
            ReturnSubscriptionArn=True,
        )

    if run_once(f"customer-subscribe#{customer_id}", do):
        log("info", "customer subscription requested", customerId=customer_id)


def delivered(detail):
    require(detail, "orderId", "customerId")
    order_id = detail["orderId"]

    def do():
        sns.publish(
            TopicArn=TOPIC,
            Subject=f"Your Onward order {order_id[:8]} has been delivered",
            Message=(
                "Good news: your order has been delivered.\n\n"
                f"Order: {order_id}\n"
                f"Items: {detail.get('items', '')}\n\n"
                "The rider photographed the parcel at your door as proof of delivery.\n"
            ),
            MessageAttributes={"customerId": {"DataType": "String", "StringValue": detail["customerId"]}},
        )

    if run_once(f"customer-delivered#{order_id}", do):
        log("info", "customer told order delivered", orderId=order_id)


def handle(record):
    detail_type, detail = eventbridge_detail(record, ("CustomerRegistered", "OrderCompleted"))
    if detail_type == "CustomerRegistered":
        subscribe(detail)
    else:
        delivered(detail)


def handler(event, context):
    return process_sqs_batch(event, handle)
