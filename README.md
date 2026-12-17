# From Order to Doorstep Without Dropping a Parcel — app

Onward Logistics ordering and delivery: the code that runs.

- Discovery report: https://claude.ai/artifact/7w1aaFMAARz4ZYDGidMzp7
- Architecture diagram: https://claude.ai/artifact/XuMA9kDRK6nnjh6dtwNQtt

This repository holds the **Lambda functions, the web frontend and their unit
tests**. Everything that defines and deploys the AWS resources (the one SAM
template, environments, pipeline, ops scripts) lives in the
**from-order-to-doorstep-infra** repository. That template builds the code
from this repository, so clone the two side by side:

```
workspace/
├── from-order-to-doorstep-app/      # this repository
│   ├── src/
│   │   ├── layers/common/           # shared helpers: roles, reliable SQS, idempotency, outbox relay
│   │   ├── identity/post_confirmation/   # sign-up -> customers group
│   │   ├── orders/{api,outbox_relay,status_updater}/
│   │   ├── deliveries/{api,intake,completion,outbox_relay}/
│   │   └── notifications/{rider_alerts,customer_alerts}/
│   ├── frontend/                    # index.html, app.js, style.css (no build step)
│   ├── amplify.yml                  # Amplify Hosting build for frontend/
│   ├── tests/                       # unit tests (pytest)
│   └── .github/
│       ├── workflows/ci.yaml        # tests + secret scan; triggers the infra pipeline
│       └── actions/test/            # unit-test step (also used by the infra pipeline)
└── from-order-to-doorstep-infra/    # infra repository
```

Backend: Python 3.12 on AWS Lambda (Arm). Frontend: one static web app for
customers and riders, hosted by AWS Amplify. The infra stack creates the
Amplify app, connects it to this repository and sets its `ONWARD_*`
environment variables; `amplify.yml` writes them into `frontend/config.js`
at build time (that file is git-ignored; see `frontend/config.example.js`).

## Tests

```bash
pip install pytest boto3
python3 -m pytest -q tests     # roles, poison handling, idempotency, event contents
```

## CI

`.github/workflows/ci.yaml` runs the unit tests and a gitleaks secret scan on
every push and pull request. On a push to `main` it sends an `app-updated`
event to the infra repository, whose pipeline then builds and deploys this
version. Settings in this repository:

| Name | Kind | Value |
|---|---|---|
| `INFRA_REPOSITORY` | variable | `<org>/from-order-to-doorstep-infra` |
| `INFRA_DISPATCH_TOKEN` | secret | fine-grained token, infra repository only, Contents read and write. Optional: without it, run the infra pipeline by hand. |

No credentials, passwords or tokens are ever committed here.
