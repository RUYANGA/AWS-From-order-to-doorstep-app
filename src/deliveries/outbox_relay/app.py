"""Deliveries outbox relay: Deliveries table stream -> OrderDelivered events."""
from onward_common.outbox import image, relay


def to_events(record):
    if record.get("eventName") != "MODIFY":
        return
    new = image(record, "NewImage")
    old = image(record, "OldImage")
    if old.get("status") == "OPEN" and new.get("status") == "DELIVERED":
        yield "OrderDelivered", {
            "orderId": new["orderId"],
            "deliveredAt": new.get("deliveredAt"),
            "photoKey": new.get("photoKey"),
        }


def handler(event, context):
    return relay(event, to_events)
