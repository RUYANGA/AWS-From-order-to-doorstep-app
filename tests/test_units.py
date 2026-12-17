"""Fast unit tests for the logic that matters most in review: roles, poison
messages, idempotency and what each event is allowed to carry."""
import json

import pytest
from botocore.exceptions import ClientError

from conftest import load
from onward_common import http, idempotency, messaging


# ---------------------------------------------------------------- roles
def api_event(groups, route="GET /orders"):
    return {"routeKey": route, "requestContext": {"authorizer": {"jwt": {"claims": {"sub": "u1", "cognito:groups": groups}}}}}


@pytest.mark.parametrize("raw,expected", [("[riders]", {"riders"}), ("[customers riders]", {"customers", "riders"}), (None, set()), (["customers"], {"customers"})])
def test_parse_groups(raw, expected):
    assert http.parse_groups(raw) == expected


def test_customer_allowed_rider_refused():
    assert http.require_role(api_event("[customers]"), http.CUSTOMERS)["sub"] == "u1"
    with pytest.raises(http.HttpError) as e:
        http.require_role(api_event("[riders]"), http.CUSTOMERS)
    assert e.value.status == 403


def test_user_in_both_groups_refused_for_both():
    for role in http.ROLES:
        with pytest.raises(http.HttpError):
            http.require_role(api_event("[customers riders]"), role)


def test_no_groups_refused():
    with pytest.raises(http.HttpError):
        http.require_role(api_event(None), http.RIDERS)


def test_router_turns_role_error_into_403():
    handler = http.route({"GET /x": lambda e: http.require_role(e, http.RIDERS)})
    assert handler(api_event("[customers]", "GET /x"), None)["statusCode"] == 403


# ---------------------------------------------------------------- poison messages
def test_bad_message_does_not_block_good_ones(monkeypatch):
    parked = []
    monkeypatch.setattr(messaging, "_park", lambda record, reason: parked.append((record["messageId"], reason)))
    handled = []

    def handle(record):
        detail_type, detail = messaging.eventbridge_detail(record, ("OrderPlaced",))
        messaging.require(detail, "orderId")
        if detail["orderId"] == "boom":
            raise RuntimeError("temporary")
        handled.append(detail["orderId"])

    good = {"messageId": "1", "body": json.dumps({"detail-type": "OrderPlaced", "detail": {"orderId": "a"}})}
    bad_json = {"messageId": "2", "body": "not json"}
    missing = {"messageId": "3", "body": json.dumps({"detail-type": "OrderPlaced", "detail": {}})}
    transient = {"messageId": "4", "body": json.dumps({"detail-type": "OrderPlaced", "detail": {"orderId": "boom"}})}
    good2 = {"messageId": "5", "body": json.dumps({"detail-type": "OrderPlaced", "detail": {"orderId": "b"}})}

    result = messaging.process_sqs_batch({"Records": [good, bad_json, missing, transient, good2]}, handle)
    assert handled == ["a", "b"]
    assert [p[0] for p in parked] == ["2", "3"]
    assert result == {"batchItemFailures": [{"itemIdentifier": "4"}]}


# ---------------------------------------------------------------- idempotency
class FakeLedger:
    def __init__(self):
        self.items = {}

    def put_item(self, Item, ConditionExpression, ExpressionAttributeNames, ExpressionAttributeValues):
        existing = self.items.get(Item["pk"])
        if existing and not (existing["status"] == "IN_PROGRESS" and existing["lockUntil"] < ExpressionAttributeValues[":now"]):
            raise ClientError({"Error": {"Code": "ConditionalCheckFailedException"}}, "PutItem")
        self.items[Item["pk"]] = dict(Item)

    def get_item(self, Key, ConsistentRead):
        return {"Item": self.items.get(Key["pk"])} if Key["pk"] in self.items else {}

    def update_item(self, Key, ExpressionAttributeValues, **_):
        self.items[Key["pk"]]["status"] = ExpressionAttributeValues[":done"]

    def delete_item(self, Key):
        self.items.pop(Key["pk"], None)


def test_email_sent_once_even_if_event_repeats(monkeypatch):
    monkeypatch.setattr(idempotency, "_table", FakeLedger())
    sent = []
    assert idempotency.run_once("rider-alert#o1", lambda: sent.append(1)) is True
    assert idempotency.run_once("rider-alert#o1", lambda: sent.append(1)) is False
    assert sent == [1]


def test_failed_send_can_be_retried(monkeypatch):
    monkeypatch.setattr(idempotency, "_table", FakeLedger())

    def fail():
        raise RuntimeError("SNS down")

    with pytest.raises(RuntimeError):
        idempotency.run_once("k", fail)
    sent = []
    assert idempotency.run_once("k", lambda: sent.append(1)) is True
    assert sent == [1]


# ---------------------------------------------------------------- what events carry
def stream_record(name, new=None, old=None):
    def ddb(d):
        return {k: ({"N": str(v)} if isinstance(v, int) else {"S": v}) for k, v in (d or {}).items()}

    return {"eventName": name, "dynamodb": {"SequenceNumber": "1", "NewImage": ddb(new), "OldImage": ddb(old)}}


ORDER = {"orderId": "o1", "customerId": "c1", "customerEmail": "c@example.com", "items": "2 boxes", "address": "1 Main St", "status": "PLACED", "createdAt": 1}


def test_order_placed_event_has_no_customer_details():
    relay = load("orders/outbox_relay", "orders_relay")
    events = list(relay.to_events(stream_record("INSERT", new=ORDER)))
    assert [e[0] for e in events] == ["OrderPlaced"]
    detail = events[0][1]
    assert "customerEmail" not in detail and "customerId" not in detail
    assert detail["address"] == "1 Main St"


def test_order_completed_emitted_once_on_transition():
    relay = load("orders/outbox_relay", "orders_relay2")
    delivered = {**ORDER, "status": "DELIVERED", "deliveredAt": 2}
    assert [e[0] for e in relay.to_events(stream_record("MODIFY", new=delivered, old=ORDER))] == ["OrderCompleted"]
    # A later unrelated update to an already-delivered order announces nothing.
    assert list(relay.to_events(stream_record("MODIFY", new=delivered, old=delivered))) == []


def test_delivery_relay_only_on_open_to_delivered():
    relay = load("deliveries/outbox_relay", "deliveries_relay")
    opened = {"orderId": "o1", "status": "OPEN"}
    done = {"orderId": "o1", "status": "DELIVERED", "deliveredAt": 3, "photoKey": "proofs/o1/r1"}
    assert [e[0] for e in relay.to_events(stream_record("MODIFY", new=done, old=opened))] == ["OrderDelivered"]
    assert list(relay.to_events(stream_record("INSERT", new=opened))) == []


def test_relay_stops_at_first_failure_and_reports_it(monkeypatch):
    from onward_common import outbox

    calls = []

    def publish(source, dt, detail, trace):
        calls.append(detail["orderId"])
        if detail["orderId"] == "o2":
            raise RuntimeError("bus down")

    monkeypatch.setattr(outbox, "publish", publish)
    recs = []
    for i in (1, 2, 3):
        r = stream_record("INSERT", new={**ORDER, "orderId": f"o{i}"})
        r["dynamodb"]["SequenceNumber"] = str(i)
        recs.append(r)
    relay = load("orders/outbox_relay", "orders_relay3")
    result = outbox.relay({"Records": recs}, relay.to_events)
    assert calls == ["o1", "o2"]  # o3 not attempted, will be retried after o2
    assert result == {"batchItemFailures": [{"itemIdentifier": "2"}]}
