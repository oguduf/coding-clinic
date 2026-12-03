"""AWS Config custom evaluator for S3 bucket-level Block Public Access."""
import json
import logging
from datetime import UTC, datetime

import boto3
from botocore.exceptions import ClientError

LOG = logging.getLogger()
LOG.setLevel(logging.INFO)
RESOURCE_TYPE = "AWS::S3::Bucket"
REQUIRED_SETTINGS = ("BlockPublicAcls", "IgnorePublicAcls", "BlockPublicPolicy", "RestrictPublicBuckets")
NO_BLOCK_CODES = {"NoSuchPublicAccessBlockConfiguration"}
DELETED_STATUSES = {"ResourceDeleted", "ResourceDeletedNotRecorded"}


def parse_timestamp(value):
    if not value:
        raise ValueError("AWS Config capture timestamp is required")
    parsed = datetime.fromisoformat(value)
    return parsed if parsed.tzinfo else parsed.replace(tzinfo=UTC)


def bucket_name(resource_id):
    prefix = "arn:aws:s3:::"
    return resource_id.removeprefix(prefix)


def lambda_handler(event, context):
    """Evaluate one normal or oversized AWS Config change event."""
    try:
        invoking = json.loads(event["invokingEvent"])
    except (KeyError, TypeError, json.JSONDecodeError) as exc:
        raise ValueError("Malformed AWS Config event") from exc
    token = event.get("resultToken")
    if not token:
        raise ValueError("AWS Config resultToken is required")
    message_type = invoking.get("messageType")
    if message_type not in {"ConfigurationItemChangeNotification", "OversizedConfigurationItemChangeNotification"}:
        raise ValueError(f"Unsupported AWS Config message type: {message_type}")
    item = invoking.get("configurationItem") or invoking.get("configurationItemSummary")
    if not isinstance(item, dict):
        raise TypeError("Configuration item must be a JSON object")

    resource_type = item.get("resourceType")
    resource_id = item.get("resourceId")
    if not resource_id:
        raise ValueError("Configuration item resourceId is required")
    region = item.get("awsRegion")
    account = item.get("awsAccountId") or event.get("accountId")
    status = item.get("configurationItemStatus")
    timestamp = parse_timestamp(item.get("configurationItemCaptureTime") or item.get("captureTime"))

    if resource_type != RESOURCE_TYPE or event.get("eventLeftScope", False) or status in DELETED_STATUSES:
        compliance = "NOT_APPLICABLE"
        annotation = "Resource is deleted or outside the S3 bucket rule scope."
    else:
        s3 = boto3.client("s3", region_name=region) if region else boto3.client("s3")
        request = {"Bucket": bucket_name(resource_id)}
        if account:
            request["ExpectedBucketOwner"] = account
        try:
            settings = s3.get_public_access_block(**request)["PublicAccessBlockConfiguration"]
        except ClientError as exc:
            code = exc.response.get("Error", {}).get("Code")
            if code in NO_BLOCK_CODES:
                compliance = "NON_COMPLIANT"
                annotation = "Bucket-level Block Public Access configuration is missing."
            elif code == "NoSuchBucket":
                compliance = "NOT_APPLICABLE"
                annotation = "Bucket no longer exists."
            else:
                LOG.exception("S3 configuration lookup failed for %s", resource_id)
                raise
        else:
            compliant = all(settings.get(key) is True for key in REQUIRED_SETTINGS)
            compliance = "COMPLIANT" if compliant else "NON_COMPLIANT"
            annotation = (
                "All four bucket-level Block Public Access settings are enabled."
                if compliant else
                "One or more bucket-level Block Public Access settings are missing or disabled."
            )

    config = boto3.client("config", region_name=region) if region else boto3.client("config")
    response = config.put_evaluations(
        Evaluations=[{
            "ComplianceResourceType": resource_type,
            "ComplianceResourceId": resource_id,
            "ComplianceType": compliance,
            "OrderingTimestamp": timestamp,
            "Annotation": annotation[:256],
        }],
        ResultToken=token,
    )
    failed = response.get("FailedEvaluations", [])
    if failed:
        LOG.error("AWS Config rejected %d evaluations", len(failed))
        raise RuntimeError("AWS Config rejected one or more evaluations")
    LOG.info("Reported %s for resource %s", compliance, resource_id)
    return {"compliance": compliance, "resourceId": resource_id, "failedEvaluations": failed}