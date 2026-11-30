"""Enforce IAM MFA policy attachment for successful CreateUser events."""

from __future__ import annotations

import logging
import os
import re
from dataclasses import dataclass
from typing import Any, Mapping

logger = logging.getLogger()
logger.setLevel(logging.INFO)

USERNAME_PATTERN = re.compile(r"^[A-Za-z0-9+=,.@_-]{1,64}$")
POLICY_ARN_PATTERN = re.compile(r"^arn:[a-z0-9-]+:iam::(?P<account>\d{12}):policy/.+$")
SNS_ARN_PATTERN = re.compile(r"^arn:[a-z0-9-]+:sns:(?P<region>[a-z0-9-]+):\d{12}:[A-Za-z0-9_-]+$")


class InvalidEventError(ValueError):
    """Raised when a matching event is missing required CloudTrail fields."""


class ConfigurationError(ValueError):
    """Raised when required Lambda environment configuration is invalid."""


@dataclass(frozen=True)
class LambdaConfig:
    mfa_policy_arn: str
    sns_topic_arn: str
    dry_run: bool
    sns_region: str


def extract_username(detail: Mapping[str, Any]) -> str:
    """Extract and validate the IAM user name from a CloudTrail detail object."""
    request = detail.get("requestParameters")
    response = detail.get("responseElements")
    response_user = response.get("user") if isinstance(response, dict) else None
    username = request.get("userName") if isinstance(request, dict) else None
    if not username and isinstance(response_user, dict):
        username = response_user.get("userName")
    if not isinstance(username, str) or not USERNAME_PATTERN.fullmatch(username):
        raise InvalidEventError("CreateUser event is missing a valid IAM user name")
    return username


def load_config(environ: Mapping[str, str] | None = None) -> LambdaConfig:
    """Load and validate required environment variables; dry-run is the default."""
    values = os.environ if environ is None else environ
    policy_arn = values.get("MFA_POLICY_ARN", "")
    topic_arn = values.get("SNS_TOPIC_ARN", "")
    policy_match = POLICY_ARN_PATTERN.fullmatch(policy_arn)
    topic_match = SNS_ARN_PATTERN.fullmatch(topic_arn)
    if not policy_match:
        raise ConfigurationError("MFA_POLICY_ARN must be a customer-managed IAM policy ARN")
    if not topic_match:
        raise ConfigurationError("SNS_TOPIC_ARN must be an SNS topic ARN")
    dry_run_value = values.get("DRY_RUN", "true").strip().lower()
    if dry_run_value not in {"true", "false"}:
        raise ConfigurationError("DRY_RUN must be either 'true' or 'false'")
    return LambdaConfig(
        mfa_policy_arn=policy_arn,
        sns_topic_arn=topic_arn,
        dry_run=dry_run_value == "true",
        sns_region=topic_match.group("region"),
    )


def is_policy_attached(iam_client: Any, username: str, policy_arn: str) -> bool:
    """Check every page of attached user policies for the configured ARN."""
    paginator = iam_client.get_paginator("list_attached_user_policies")
    for page in paginator.paginate(UserName=username):
        attached = page.get("AttachedPolicies", [])
        if any(policy.get("PolicyArn") == policy_arn for policy in attached):
            return True
    return False


def send_notification(
    sns_client: Any,
    topic_arn: str,
    account_id: str,
    username: str,
    event_id: str,
    action: str,
) -> None:
    """Publish a credential-free success notification."""
    message = "\n".join(
        (
            "IAM MFA Enforcement",
            "",
            f"Account: {account_id}",
            f"IAM User: {username}",
            f"Action: {action}",
            "Status: SUCCESS",
            f"Event ID: {event_id}",
        )
    )
    sns_client.publish(TopicArn=topic_arn, Subject="IAM MFA Enforcement", Message=message)


def _event_details(event: Any) -> tuple[dict[str, Any] | None, str | None]:
    """Return matching successful CreateUser detail and ignore reason otherwise."""
    if not isinstance(event, dict):
        raise InvalidEventError("Event must be a JSON object")
    detail = event.get("detail")
    if not isinstance(detail, dict):
        return None, "missing CloudTrail detail"
    is_create_user = (
        event.get("source") == "aws.iam"
        and event.get("detail-type") == "AWS API Call via CloudTrail"
        and detail.get("eventSource") == "iam.amazonaws.com"
        and detail.get("eventName") == "CreateUser"
    )
    if not is_create_user:
        return None, "unrelated event"
    if "errorCode" in detail:
        return None, "failed CreateUser event"
    return detail, None


def lambda_handler(
    event: dict[str, Any],
    context: Any,
    *,
    iam_client: Any = None,
    sns_client: Any = None,
    environ: Mapping[str, str] | None = None,
) -> dict[str, Any]:
    """Enforce policy on a valid event; AWS API failures propagate for retry/DLQ."""
    detail, ignored_reason = _event_details(event)
    if detail is None:
        return {"status": "IGNORED", "reason": ignored_reason}

    username = extract_username(detail)
    account_id = event.get("account")
    if not isinstance(account_id, str) or not re.fullmatch(r"\d{12}", account_id):
        raise InvalidEventError("CreateUser event is missing a valid 12-digit account ID")
    event_id = event.get("id") or detail.get("eventID") or "unknown"
    if not isinstance(event_id, str):
        raise InvalidEventError("Event ID must be a string")

    config = load_config(environ)
    policy_account = POLICY_ARN_PATTERN.fullmatch(config.mfa_policy_arn).group("account")
    if policy_account != account_id:
        raise ConfigurationError("MFA_POLICY_ARN account must match the event account")
    if config.dry_run:
        logger.info("Dry run for IAM user %s in account %s", username, account_id)
        return {
            "status": "DRY_RUN",
            "username": username,
            "account_id": account_id,
            "event_id": event_id,
            "would_check_and_attach": True,
            "notification": "not_sent",
        }

    try:
        if iam_client is None or sns_client is None:
            import boto3

            if iam_client is None:
                iam_client = boto3.client("iam")
            if sns_client is None:
                sns_client = boto3.client("sns", region_name=config.sns_region)
        attached = is_policy_attached(iam_client, username, config.mfa_policy_arn)
        if attached:
            action = "MFA enforcement policy already attached"
            result_action = "already_attached"
        else:
            iam_client.attach_user_policy(
                UserName=username,
                PolicyArn=config.mfa_policy_arn,
            )
            action = "MFA enforcement policy attached"
            result_action = "attached"
        send_notification(
            sns_client,
            config.sns_topic_arn,
            account_id,
            username,
            event_id,
            action,
        )
    except Exception as error:
        # Avoid logging AWS response bodies or event payloads; re-raise for Lambda retries.
        logger.error(
            "MFA enforcement failed for IAM user %s (%s)",
            username,
            type(error).__name__,
        )
        raise

    logger.info("MFA policy enforcement completed for IAM user %s", username)
    return {
        "status": "SUCCESS",
        "action": result_action,
        "username": username,
        "account_id": account_id,
        "event_id": event_id,
        "notification": "sent",
    }
