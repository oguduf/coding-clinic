# Code Clinic Problem 18: Automated S3 Security Compliance and Remediation

## Project overview

This code-only lab uses Terraform, AWS Config, two Python 3.12 Lambda functions, EventBridge, and S3 to detect buckets missing any of the four bucket-level Block Public Access protections. A separate remediation function can enable those four settings after explicit opt-in.

**No AWS credentials were used. No buckets, Config rules, Lambda functions, or other AWS resources were created or changed. No Terraform plan, apply, or destroy was run.**

## Original problem statement

> Write a Terraform + AWS Config / Azure Policy custom rule that detects and remediates publicly accessible S3 buckets / Blob containers.

This implementation uses AWS Config and S3 only. It enforces a conservative bucket-level baseline; a missing setting does not prove that a bucket is currently public.

## Architecture

```mermaid
flowchart LR
  S3[S3 bucket configuration change] --> C[AWS Config custom rule]
  C --> E[Evaluation Lambda]
  E -->|all four settings enabled| OK[COMPLIANT]
  E -->|setting missing or disabled| NC[NON_COMPLIANT]
  NC --> EB[EventBridge rule, disabled by default]
  EB --> R[Remediation Lambda]
  R -->|ENABLE_REMEDIATION=true and DRY_RUN=false| P[S3 Block Public Access API]
  P --> V[Read back and verify]
  V --> C
  T[Terraform] --> C
  T --> E
  T --> EB
  T --> R
```

## Repository structure

```text
.github/workflows/ci.yml
README.md
terraform-aws-s3-compliance/
├── terraform/       # AWS Config, Lambdas, EventBridge, IAM and packaging
├── lambda/          # evaluator and guarded remediator
├── examples/        # synthetic AWS events
├── tests/           # mocked offline tests
├── requirements.txt
└── LICENSE
```

## Prerequisites and configuration

- Python 3.12 and pip
- Terraform 1.6 or later
- An existing AWS Config configuration recorder and delivery channel that record `AWS::S3::Bucket`
- AWS credentials only for a future, separately approved deployment; none are needed for the local tests or `terraform validate`

`terraform/terraform.tfvars.example` shows the inputs. Defaults keep `enable_remediation = false` and `dry_run = true`. The remediation function also requires both `ENABLE_REMEDIATION=true` and `DRY_RUN=false` before it can write. The EventBridge rule is disabled unless explicitly enabled. Set `bucket_arns` to a reviewed allowlist where possible. The evaluator needs account-wide read scope for an account-wide Config rule, so the default wildcard is documented and configurable.

Do not add credentials or real account IDs to the example configuration. Copy it to `terraform/terraform.tfvars` only when preparing a reviewed deployment; that file is ignored by Git.

## Terraform resources

Terraform packages each single-file Lambda with the archive provider and defines the evaluator and remediation Lambdas, their separate IAM roles and policies, log groups with retention, the AWS Config custom rule, the EventBridge compliance-change rule and target, and the Lambda invocation permissions. It assumes the account already has an AWS Config recorder and delivery channel; it does not create an S3 bucket or Config recorder.

The Config rule scope is limited to `AWS::S3::Bucket` and subscribes to normal and oversized configuration-item notifications. AWS Config must be allowed to invoke the evaluator. The EventBridge rule matches only this custom rule's `NON_COMPLIANT` S3 bucket evaluations; EventBridge has a separate Lambda permission scoped to its rule ARN.

## Evaluation Lambda

`lambda/evaluate.py` parses the AWS Config `invokingEvent`, including normal configuration items and oversized summaries. Deleted or out-of-scope resources report `NOT_APPLICABLE`. For an existing bucket, it reads the current bucket-level public access block and reports `COMPLIANT` only when all four settings are exactly true. A missing block is `NON_COMPLIANT`. Access denied, transient API, and Config reporting errors propagate; they never become false compliance results.

The four required settings are `BlockPublicAcls`, `IgnorePublicAcls`, `BlockPublicPolicy`, and `RestrictPublicBuckets`. AWS Config evaluation is detective; it observes changes and reports status but does not itself prevent a change.

## Remediation Lambda and idempotency

`lambda/remediate.py` independently validates the EventBridge source, detail type, rule name, resource type, and `NON_COMPLIANT` result. It checks the current S3 settings before writing. Already-protected buckets are skipped; repeated events converge without repeated writes. When both safety gates permit, it sets only the four Block Public Access values, supplies `ExpectedBucketOwner`, then reads the settings back and raises if verification fails. It does not delete buckets or objects, alter bucket policies or ACLs, or change encryption.

Dry-run logs the intended change and returns `simulated`, never live success. Disabling remediation returns `disabled`. Unexpected AWS API errors are logged and re-raised so Lambda retry and monitoring can act. Compliance change events do not guarantee repeated retries for a resource that remains noncompliant; production deployments should add alarms and a dead-letter destination, and decide on a periodic reevaluation strategy.

## Sample events and local validation

The examples use fictional account `123456789012` and a synthetic bucket name. The evaluation examples carry an AWS Config event and result token; the remediation example has an EventBridge compliance-change envelope. Tests mock all Boto3 clients and never use real credentials.

```powershell
python -m pip install -r terraform-aws-s3-compliance/requirements.txt
python -m ruff check terraform-aws-s3-compliance
python -m pytest terraform-aws-s3-compliance/tests -v
terraform -chdir=terraform-aws-s3-compliance/terraform fmt -check -recursive
terraform -chdir=terraform-aws-s3-compliance/terraform init -backend=false
terraform -chdir=terraform-aws-s3-compliance/terraform validate
```

`terraform init -backend=false` may download provider packages; it does not authenticate to AWS. These are validation commands only. Never run `terraform apply` or `destroy` for this lab.

## CI

The single root workflow `.github/workflows/ci.yml` runs on pull requests and pushes to `main`. It uses `contents: read`, Ruff, pytest, Terraform formatting, backend-disabled initialization, Terraform validation, and JSON parsing. It does not have AWS credentials or run `apply`.

## Security considerations and limitations

- Bucket-level Block Public Access is a preventive protection layer, but missing settings alone do not prove effective public access. Account-level controls may also restrict exposure.
- Block Public Access does not remove existing public bucket policies or ACLs. It can affect intentionally public workloads such as static websites; use an approved exception process and scoped remediation allowlist.
- Keep evaluator and remediator roles separate. `config:PutEvaluations` requires wildcard resource scope; the evaluator's bucket read and remediator's read/write use configurable bucket ARNs.
- S3 Block Public Access is a corrective control triggered by Config events; delivery is asynchronous and not a guaranteed periodic retry mechanism.
- Terraform configuration is a lab example. Review provider versions, recorder settings, cross-account architecture, rollout scope, alerting, and recovery procedures before production.
- No AWS resources have been deployed. Mocked tests do not prove IAM policies or live service behavior.

## Future improvements

Add an approved exception registry, periodic reevaluation for persistent violations, deployment-stage integration tests in a disposable AWS account, and operational dashboards for Config failures, Lambda retries, and dead-letter messages.