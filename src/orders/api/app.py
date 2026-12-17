"""Orders API (customers only): place an order, list my orders.

Writes only to the Orders table. It never calls another service: the order is
announced by the orders outbox relay, which reads this table's stream.
"""
import os
import time
import uuid

import boto3
from boto3.dynamodb.conditions import Key
from botocore.exceptions import ClientError

from onward_common.http import CUSTOMERS, HttpError, json_body, require_role, response, route, text_field
from onward_common.log import log

table = boto3.resource("dynamodb").Table(os.environ["ORDERS_TABLE"])
ORDER_NAMESPACE = uuid.UUID("6f1c2a52-9d7e-4b8a-9a43-0e0f6a2b7c11")


def place_order(event):
    c = require_role(event, CUSTOMERS)
    body = json_body(event)
    items = text_field(body, "items", 500)
    address = text_field(body, "address", 300)
    customer_id = c["sub"]

    # A retried click with the same Idempotency-Key maps to the same order id,
    # so a flaky network can never create the same order twice.
    key = (event.get("headers") or {}).get("idempotency-key")
    if key:
        if len(key) > 100:
            raise HttpError(400, "Idempotency-Key is too long")
        order_id = str(uuid.uuid5(ORDER_NAMESPACE, f"{customer_id}:{key}"))
    else:
        order_id = str(uuid.uuid4())

    now = int(time.time())
    item = {
        "orderId": order_id,
        "customerId": customer_id,
        "customerEmail": c.get("email", ""),
        "items": items,
        "address": address,
        "status": "PLACED",
        "createdAt": now,
    }
    try:
        table.put_item(Item=item, ConditionExpression="attribute_not_exists(orderId)")
    except ClientError as e:
        if e.response["Error"]["Code"] != "ConditionalCheckFailedException":
            raise
        existing = table.get_item(Key={"orderId": order_id}).get("Item")
        if not existing or existing.get("customerId") != customer_id:
            raise HttpError(409, "Order conflict")
        return response(200, _public(existing))

    log("info", "order placed", orderId=order_id)
    return response(201, _public(item))


def list_orders(event):
    c = require_role(event, CUSTOMERS)
    result = table.query(
        IndexName="byCustomer",
        KeyConditionExpression=Key("customerId").eq(c["sub"]),
        ScanIndexForward=False,
        Limit=50,
    )
    return response(200, {"orders": [_public(i) for i in result.get("Items", [])]})


def _public(item):
    return {
        "orderId": item["orderId"],
        "items": item["items"],
        "address": item["address"],
        "status": item["status"],
        "createdAt": int(item["createdAt"]),
        "deliveredAt": int(item["deliveredAt"]) if item.get("deliveredAt") else None,
    }


handler = route({"POST /orders": place_order, "GET /orders": list_orders})
