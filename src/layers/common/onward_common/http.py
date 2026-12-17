"""HTTP API helpers: JSON responses and role enforcement from the verified JWT.

API Gateway's JWT authorizer has already checked the token's signature, issuer,
audience and expiry before any of this code runs. What is left for the backend
is to decide whether the signed-in user is allowed to call *this* route, which
we do from the `cognito:groups` claim. Group membership can only be changed by
an administrator (or by our PostConfirmation trigger, which only ever adds the
customers group), so nothing a user does in the browser can change it.
"""
import json

CUSTOMERS = "customers"
RIDERS = "riders"
ROLES = (CUSTOMERS, RIDERS)


class HttpError(Exception):
    def __init__(self, status: int, message: str):
        super().__init__(message)
        self.status = status
        self.message = message


def response(status: int, body) -> dict:
    return {
        "statusCode": status,
        "headers": {"content-type": "application/json", "cache-control": "no-store"},
        "body": json.dumps(body, default=str),
    }


def claims(event: dict) -> dict:
    try:
        return event["requestContext"]["authorizer"]["jwt"]["claims"]
    except (KeyError, TypeError):
        raise HttpError(401, "Not signed in")


def parse_groups(raw) -> set:
    """HTTP APIs pass list claims as a string such as "[riders]" or "[a b]"."""
    if raw is None:
        return set()
    if isinstance(raw, list):
        return {str(g) for g in raw}
    text = str(raw).strip().strip("[]")
    return {g for g in text.replace(",", " ").split() if g}


def require_role(event: dict, role: str) -> dict:
    """Return the caller's claims if they hold exactly this role, else raise 403.

    A user who somehow held both roles is refused for both: customers and
    riders must never overlap.
    """
    c = claims(event)
    groups = parse_groups(c.get("cognito:groups")) & set(ROLES)
    if groups != {role}:
        raise HttpError(403, f"This action is only available to {role}")
    return c


def json_body(event: dict) -> dict:
    raw = event.get("body") or "{}"
    if event.get("isBase64Encoded"):
        import base64

        raw = base64.b64decode(raw).decode("utf-8")
    try:
        body = json.loads(raw)
    except json.JSONDecodeError:
        raise HttpError(400, "Body must be JSON")
    if not isinstance(body, dict):
        raise HttpError(400, "Body must be a JSON object")
    return body


def text_field(body: dict, name: str, max_len: int, required: bool = True) -> str:
    value = body.get(name)
    if value is None or (isinstance(value, str) and not value.strip()):
        if required:
            raise HttpError(400, f"'{name}' is required")
        return ""
    if not isinstance(value, str):
        raise HttpError(400, f"'{name}' must be text")
    value = value.strip()
    if len(value) > max_len:
        raise HttpError(400, f"'{name}' must be at most {max_len} characters")
    return value


def route(handlers: dict):
    """Build a Lambda handler that dispatches on the HTTP API routeKey."""

    def handler(event, context):
        fn = handlers.get(event.get("routeKey"))
        if fn is None:
            return response(404, {"error": "Not found"})
        try:
            return fn(event)
        except HttpError as e:
            return response(e.status, {"error": e.message})

    return handler
