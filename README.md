# Code Clinic Problem 16: Automated AWS IAM MFA Enforcement

## Project overview

This code-only lab contains a Python 3.12 AWS Lambda handler that responds to successful IAM `CreateUser` CloudTrail events. In explicit live mode, it checks whether a configured customer-managed MFA enforcement policy is already attached, attaches it if absent, then publishes a credential-free SNS notification. The default is dry-run, and all tests use mocked AWS clients.

**No AWS account was accessed. No IAM policies or users, Lambda functions, EventBridge rules, or SNS topics were created. No notification was sent.**

## Original problem statement

> Implement a Python Lambda (or Azure Function) that is triggered on new IAM user creation and automatically attaches an MFA-enforcement policy + sends a notification.

## Enterprise problem and architecture

New IAM users can be created through console workflows, automation, or API calls. Event-driven enforcement standardizes attachment of an MFA guardrail and creates an audit notification. The Lambda handles duplicate deliveries by checking the attachment before writing.

```mermaid
flowchart LR
  U[IAM CreateUser] --> C[CloudTrail]
  C --> E[EventBridge rule]
  E --> L[Lambda: default dry-run]
  L --> I[Check attached user policies]
  I --> A[Attach configured MFA policy if missing]
  A --> S[Publish SNS notification]
  L --> W[CloudWatch Logs]
```

CloudTrail records the API call. EventBridge matches only successful `CreateUser` events and invokes Lambda. IAM is a global service; its global service events for this integration are delivered through `us-east-1`. CloudTrail must be configured to record the event, and EventBridge must have permission to invoke the Lambda. These are examples only; this lab creates none of those AWS resources.

## Repository layout

```text
.
├── .github/workflows/ci.yml
├── README.md
└── aws-iam-mfa-enforcement/
    ├── lambda_function.py
    ├── requirements.txt
    ├── policies/
    │   ├── mfa-enforcement.json
    │   ├── mfa-enrollment-permissions.json
    │   └── lambda-execution-policy.json
    ├── config/
    │   ├── eventbridge-rule.json
    │   └── environment.example.json
    ├── examples/
    │   ├── create-user-event.json
    │   └── failed-create-user-event.json
    └── tests/test_lambda_function.py
```

There is one repository-root README and one root workflow. The separate enrollment policy is included because `NotAction` exceptions in a Deny statement do not grant those permissions.

## Prerequisites and local setup

- Python 3.12
- pip

From the repository root:

```bash
cd aws-iam-mfa-enforcement
python -m pip install -r requirements.txt
python -m ruff check .
python -m pytest -v
```

The function imports Boto3 only when live mode must create clients. Unit tests inject mocked clients and never discover credentials or call AWS.

## Event rule and sample events

`config/eventbridge-rule.json` matches `source=aws.iam`, CloudTrail API events for `iam.amazonaws.com` / `CreateUser`, and events without `detail.errorCode`. The success and failure samples under `examples/` use fictional identifiers. The Lambda independently checks the event source/name and ignores failed events as defense in depth.

A production EventBridge target also needs a Lambda resource permission allowing `events.amazonaws.com` to invoke the function, scoped to the rule ARN. Configure CloudTrail and the EventBridge rule in the integration Region (`us-east-1` for IAM global events). Confirm the selected trail records global service events. Do not deploy the sample rule without reviewing account, region, retry, and permission settings.

## Lambda behavior

1. Ignore unrelated events and failed `CreateUser` calls.
2. Extract a valid IAM username from the request parameters, with a response fallback.
3. Validate the account, policy ARN, SNS topic ARN, and dry-run setting.
4. Default to `DRY_RUN=true`; dry-run returns a structured preview and makes no AWS calls.
5. When explicitly set to `DRY_RUN=false`, paginate `ListAttachedUserPolicies`.
6. Attach only the configured policy if it is not already attached.
7. Publish an SNS message after successful attachment or when a duplicate event finds the policy already attached.

The notification includes account ID, username, action, status, and EventBridge event ID. It never includes credentials. SNS subscriptions must already exist and be confirmed for recipients to receive messages. A notification failure propagates, so an asynchronous retry can re-check the policy and retry the notification; duplicate notifications are possible.

AWS API errors are logged by exception type without dumping event bodies or response contents, then re-raised. A raised error can trigger Lambda's asynchronous retry behavior; returning an error dictionary would not. IAM propagation delays can cause transient `NoSuchEntity` errors after user creation. Configure retry limits, alarms, and a dead-letter destination for a production deployment.

## Environment configuration

`config/environment.example.json` is synthetic:

```json
{
  "MFA_POLICY_ARN": "arn:aws:iam::123456789012:policy/EnforceMFA",
  "SNS_TOPIC_ARN": "arn:aws:sns:us-east-1:123456789012:iam-security-alerts",
  "DRY_RUN": "true"
}
```

Replace fictional account/topic/policy values when designing a real deployment. `MFA_POLICY_ARN` must belong to the same account as the created user. `DRY_RUN` accepts only `true` or `false`; if absent, it is `true`. The code does not store credentials and uses the standard AWS credential provider chain only when live clients are created.

## MFA enforcement and enrollment

`policies/mfa-enforcement.json` uses an explicit Deny with `NotAction` exceptions and `BoolIfExists` on `aws:MultiFactorAuthPresent=false`. `BoolIfExists` matters because the condition key can be absent for long-term IAM access keys; those requests are therefore denied for all actions except the narrow MFA/bootstrap exceptions. Long-term keys do not satisfy MFA. CLI users need temporary credentials obtained with `sts:GetSessionToken` and an MFA code for the MFA context to be present.

The exception list does not grant enrollment permissions. `policies/mfa-enrollment-permissions.json` is a separate, limited example for users to create a virtual device named after their IAM username and enable, view, list, and resynchronize their own device. It deliberately does not allow users to deactivate MFA themselves. Review the exact UX and permissions required by your enrollment method; `ListVirtualMFADevices` is read-only but requires `Resource: "*"`.

The policy only enforces MFA after attachment. It does not register an MFA device. This reactive event-driven design leaves a short window between user creation and policy attachment; it is not an instantaneous preventive control. Existing group or account policies may also affect the final result.

## Lambda execution-role permissions

`policies/lambda-execution-policy.json` is a least-privilege example for the application role. It scopes policy listing/attachment to IAM users in the example account, restricts `iam:AttachUserPolicy` with `iam:PolicyARN`, restricts `sns:Publish` to the sample topic, and limits log-stream/event writes to the function log group. `logs:CreateLogGroup` uses `Resource: "*"` because that action does not support resource-level scoping. Replace account, topic, Region, policy, and function-name values before any real use. Do not attach `AdministratorAccess`.

The execution role also needs a trust policy allowing Lambda to assume it. Example trust relationship:

```json
{
  "Version": "2012-10-17",
  "Statement": [{
    "Effect": "Allow",
    "Principal": {"Service": "lambda.amazonaws.com"},
    "Action": "sts:AssumeRole"
  }]
}
```

No role is created by this lab.

## Idempotency and security limitations

Repeated events do not create duplicate policy associations because the handler checks attached policies first. It intentionally still notifies for an already-enforced user so a retried notification can succeed. There is no persistent event store, so exactly-once notifications are outside scope.

- Event-driven enforcement is reactive and depends on CloudTrail/EventBridge delivery.
- IAM propagation delays can affect newly created users and policy attachments.
- Incorrect policy exceptions can lock out users or exempt more actions than intended. Review and validate policies before use.
- This covers IAM users only, not the AWS root user or federated identities. IAM Identity Center and federated temporary credentials are generally preferable for workforce access.
- Legacy automation using long-term IAM user access keys can stop working when this Deny policy is attached.
- The policy does not provide complete identity security or prevent all credential compromise.
- Network, CNI, and application-layer controls are outside this project.

## CI

The single root workflow `.github/workflows/ci.yml` runs on pull requests and pushes to `main`. It uses `contents: read`, installs pinned Python dependencies, runs Ruff and pytest, and parses every JSON example/policy. All AWS interactions are mocked; CI has no AWS credentials and does not create resources.

