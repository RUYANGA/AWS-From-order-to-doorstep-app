"""Cognito PostConfirmation trigger: every self-registered user becomes a customer.

This is the only code path that ever puts a user into a group, and it only
ever adds the customers group. Riders are created by the stack itself and
placed in the riders group by CloudFormation, so signing up can never make
someone a rider.
"""
import json
import os

import boto3

from onward_common.log import log

cognito = boto3.client("cognito-idp")
events = boto3.client("events")

CUSTOMERS = "customers"
RIDERS = "riders"


def handler(event, context):
    # Fires for ConfirmSignUp and also ConfirmForgotPassword. Only a brand-new
    # self sign-up should be placed in a group.
    if event.get("triggerSource") != "PostConfirmation_ConfirmSignUp":
        return event

    pool_id = event["userPoolId"]
    username = event["userName"]
    attrs = event["request"]["userAttributes"]

    groups = cognito.admin_list_groups_for_user(UserPoolId=pool_id, Username=username).get("Groups", [])
    if any(g["GroupName"] == RIDERS for g in groups):
        log("warning", "rider passed through self sign-up confirmation; not changing groups", username=username)
        return event

    cognito.admin_add_user_to_group(UserPoolId=pool_id, Username=username, GroupName=CUSTOMERS)

    # Tell the customer-alerts part that a customer exists, so it can set up
    # their (confirmable) email subscription. Only the email and the opaque
    # customer id are shared, and only the customer-alerts rule listens.
    result = events.put_events(
        Entries=[
            {
                "EventBusName": os.environ["EVENT_BUS_NAME"],
                "Source": "onward.identity",
                "DetailType": "CustomerRegistered",
                "Detail": json.dumps({"customerId": attrs["sub"], "email": attrs["email"]}),
            }
        ]
    )
    if result.get("FailedEntryCount"):
        # Raising makes Cognito report the failure; the user is already in the
        # customers group, so they can still sign in and order.
        raise RuntimeError("Could not announce CustomerRegistered")

    log("info", "customer registered", customerId=attrs["sub"])
    return event
