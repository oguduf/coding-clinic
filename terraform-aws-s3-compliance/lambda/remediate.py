"""Guarded, idempotent S3 Block Public Access remediation."""
import logging
import os

import boto3
from botocore.exceptions import ClientError

LOG = logging.getLogger()
LOG.setLevel(logging.INFO)
SOURCE = "aws.config"
DETAIL_TYPE = "Config Rules Compliance Change"
RESOURCE_TYPE = "AWS::S3::Bucket"
REQUIRED = {"BlockPublicAcls": True, "IgnorePublicAcls": True, "BlockPublicPolicy": True, "RestrictPublicBuckets": True}
NO_BLOCK_CODES = {"NoSuchPublicAccessBlockConfiguration"}


def env_bool(name, default):
    raw = os.getenv(name, default).strip().lower()
    if raw not in {"true", "false"}:
        raise ValueError(f"{name} must be true or false")
    return raw == "true"


def is_protected(settings):
    return all(settings.get(key) is True for key in REQUIRED)


def bucket_name(resource_id):
    prefix = "arn:aws:s3:::"
    return resource_id.removeprefix(prefix)


def lambda_handler(event, context):
    """Validate event scope and write only when both remediation gates allow."""
    detail = event.get("detail") if isinstance(event, dict) else None
    if not isinstance(detail, dict):
        return {"status": "ignored", "reason": "missing detail"}
    expected_rule = os.getenv("CONFIG_RULE_NAME", "")
    if (
        event.get("source") != SOURCE
        or event.get("detail-type") != DETAIL_TYPE
        or detail.get("configRuleName") != expected_rule
        or detail.get("newEvaluationResult", {}).get("complianceType") != "NON_COMPLIANT"
        or detail.get("resourceType") != RESOURCE_TYPE
    ):
        return {"status": "ignored", "reason": "event does not match this remediation rule"}

    enabled = env_bool("ENABLE_REMEDIATION", "false")
    dry_run = env_bool("DRY_RUN", "true")
    bucket = bucket_name(detail.get("resourceId", ""))
    owner = detail.get("awsAccountId") or event.get("account")
    region = detail.get("awsRegion") or event.get("region")
    if not bucket or not owner or not str(owner).isdigit() or len(str(owner)) != 12:
        return {"status": "ignored", "reason": "bucket or expected account owner is missing"}

    s3 = boto3.client("s3", region_name=region) if region else boto3.client("s3")
    request = {"Bucket": bucket, "ExpectedBucketOwner": str(owner)}
    try:
        current = s3.get_public_access_block(**request)["PublicAccessBlockConfiguration"]
    except ClientError as exc:
        code = exc.response.get("Error", {}).get("Code")
        if code in NO_BLOCK_CODES:
            current = {}
        elif code == "NoSuchBucket":
            LOG.warning("Bucket no longer exists; skipping stale event")
            return {"status": "not_found", "bucket": bucket}
        else:
            LOG.exception("Unable to inspect S3 public access block for %s", bucket)
            raise

    if is_protected(current):
        return {"status": "already_compliant", "bucket": bucket}
    if not enabled:
        LOG.info("Remediation disabled; bucket=%s", bucket)
        return {"status": "disabled", "bucket": bucket}
    if dry_run:
        LOG.info("Dry run: would enable all Block Public Access settings; bucket=%s", bucket)
        return {"status": "simulated", "bucket": bucket}

    s3.put_public_access_block(**request, PublicAccessBlockConfiguration=REQUIRED.copy())
    verified = s3.get_public_access_block(**request)["PublicAccessBlockConfiguration"]
    if not is_protected(verified):
        raise RuntimeError(f"Post-remediation verification failed for bucket {bucket}")
    LOG.info("Enabled all bucket-level Block Public Access settings for %s", bucket)
    return {"status": "remediated", "bucket": bucket}