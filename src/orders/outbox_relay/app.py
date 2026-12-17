"""Orders outbox relay: Orders table stream -> OrderPlaced / OrderCompleted events.

OrderPlaced goes to riders and the delivery service, so it carries only what
is needed to deliver: no customer id, no email.
OrderCompleted goes only to the customer-alerts part, so it carries the
customer's id and email.
"""
from onward_common.outbox import image, relay


def to_events(record):
    new = image(record, "NewImage")
    old = image(record, "OldImage")
    name = record.get("eventName")

    if name == "INSERT" and new.get("status") == "PLACED":
        yield "OrderPlaced", {
            "orderId": new["orderId"],
            "items": new["items"],
            "address": new["address"],
            "placedAt": new["createdAt"],
        }
    elif name == "MODIFY" and old.get("status") != "DELIVERED" and new.get("status") == "DELIVERED":
        yield "OrderCompleted", {
            "orderId": new["orderId"],
            "customerId": new["customerId"],
            "customerEmail": new.get("customerEmail", ""),
            "items": new["items"],
            "deliveredAt": new.get("deliveredAt"),
        }


def handler(event, context):
    return relay(event, to_events)
