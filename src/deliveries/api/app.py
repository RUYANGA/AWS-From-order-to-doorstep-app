"""Deliveries API (riders only): list open deliveries, get a photo upload form.

The photo never passes through this code. We hand the rider's browser a
short-lived, pre-signed S3 POST that allows exactly one object, at a key we
choose, of an image type, up to 10 MB. The browser uploads straight to the
private bucket; S3 then announces the new object on EventBridge.
"""
import os
import re

import boto3
from boto3.dynamodb.conditions import Key
from botocore.config import Config

from onward_common.http import RIDERS, HttpError, json_body, require_role, response, route
from onward_common.log import log

table = boto3.resource("dynamodb").Table(os.environ["DELIVERIES_TABLE"])
s3 = boto3.client(
    "s3",
    region_name=os.environ.get("AWS_REGION"),
    config=Config(signature_version="s3v4", s3={"addressing_style": "virtual"}),
)
BUCKET = os.environ["PHOTOS_BUCKET"]
MAX_BYTES = 10 * 1024 * 1024
ALLOWED_TYPES = {"image/jpeg", "image/png", "image/webp", "image/heic"}
UUID_RE = re.compile(r"^[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}$")


def list_open(event):
    require_role(event, RIDERS)
    result = table.query(
        IndexName="byStatus",
        KeyConditionExpression=Key("status").eq("OPEN"),
        ScanIndexForward=True,
        Limit=100,
    )
    deliveries = [
        {"orderId": i["orderId"], "items": i["items"], "address": i["address"], "placedAt": int(i["placedAt"])}
        for i in result.get("Items", [])
    ]
    return response(200, {"deliveries": deliveries})


def photo_upload(event):
    c = require_role(event, RIDERS)
    order_id = (event.get("pathParameters") or {}).get("orderId", "")
    if not UUID_RE.match(order_id):
        raise HttpError(400, "Invalid order id")
    content_type = json_body(event).get("contentType", "image/jpeg")
    if content_type not in ALLOWED_TYPES:
        raise HttpError(400, "Photo must be JPEG, PNG, WebP or HEIC")

    delivery = table.get_item(Key={"orderId": order_id}).get("Item")
    if delivery is None:
        raise HttpError(404, "No such delivery")
    if delivery["status"] != "OPEN":
        raise HttpError(409, "This delivery is already complete")

    # The key carries the order and the rider (from the verified token), so a
    # rider cannot upload on someone else's behalf.
    key = f"proofs/{order_id}/{c['sub']}"
    post = s3.generate_presigned_post(
        Bucket=BUCKET,
        Key=key,
        Fields={"Content-Type": content_type},
        Conditions=[{"Content-Type": content_type}, ["content-length-range", 1, MAX_BYTES]],
        ExpiresIn=300,
    )
    log("info", "photo upload form issued", orderId=order_id, rider=c["sub"])
    return response(200, {"upload": post, "maxBytes": MAX_BYTES})


handler = route({"GET /deliveries": list_open, "POST /deliveries/{orderId}/photo": photo_upload})
