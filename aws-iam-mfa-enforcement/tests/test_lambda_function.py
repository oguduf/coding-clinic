import json
import logging
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT))

from lambda_function import (  # noqa: E402
    ConfigurationError,
    InvalidEventError,
    extract_username,
    lambda_handler,
    load_config,
)

ACCOUNT_ID = "123456789012"
POLICY_ARN = f"arn:aws:iam::{ACCOUNT_ID}:policy/EnforceMFA"
TOPIC_ARN = f"arn:aws:sns:us-east-1:{ACCOUNT_ID}:iam-security-alerts"
ENV = {"MFA_POLICY_ARN": POLICY_ARN, "SNS_TOPIC_ARN": TOPIC_ARN, "DRY_RUN": "false"}


@pytest.fixture
def event():
    return json.loads((PROJECT / "examples/create-user-event.json").read_text(encoding="utf-8-sig"))


def mock_clients(pages=None):
    iam = MagicMock()
    paginator = iam.get_paginator.return_value
    paginator.paginate.return_value = pages or [{"AttachedPolicies": []}]
    sns = MagicMock()
    sns.publish.return_value = {"MessageId": "synthetic-message-id"}
    return iam, sns


def test_extract_username_from_request_and_response_fallback(event):
    detail = event["detail"]
    assert extract_username(detail) == "demo-user"
    assert (
        extract_username({"responseElements": {"user": {"userName": "demo-user"}}}) == "demo-user"
    )


def test_create_user_attaches_policy_and_sends_notification(event):
    iam, sns = mock_clients()
    result = lambda_handler(event, None, iam_client=iam, sns_client=sns, environ=ENV)
    assert result == {
        "status": "SUCCESS",
        "action": "attached",
        "username": "demo-user",
        "account_id": ACCOUNT_ID,
        "event_id": "example-event-id-0001",
        "notification": "sent",
    }
    iam.get_paginator.assert_called_once_with("list_attached_user_policies")
    iam.get_paginator.return_value.paginate.assert_called_once_with(UserName="demo-user")
    iam.attach_user_policy.assert_called_once_with(UserName="demo-user", PolicyArn=POLICY_ARN)
    sns.publish.assert_called_once()
    notification = sns.publish.call_args.kwargs
    assert notification["TopicArn"] == TOPIC_ARN
    assert notification["Subject"] == "IAM MFA Enforcement"
    assert "Account: 123456789012" in notification["Message"]
    assert "IAM User: demo-user" in notification["Message"]
    assert "Status: SUCCESS" in notification["Message"]
    assert "Event ID: example-event-id-0001" in notification["Message"]


def test_unrelated_event_is_ignored_without_configuration(event):
    event["detail"]["eventName"] = "DeleteUser"
    assert lambda_handler(event, None, environ={}) == {
        "status": "IGNORED",
        "reason": "unrelated event",
    }


def test_failed_create_user_event_is_ignored(event):
    failed = json.loads(
        (PROJECT / "examples/failed-create-user-event.json").read_text(encoding="utf-8-sig")
    )
    iam, sns = mock_clients()
    assert (
        lambda_handler(failed, None, iam_client=iam, sns_client=sns, environ=ENV)["status"]
        == "IGNORED"
    )
    iam.get_paginator.assert_not_called()
    sns.publish.assert_not_called()


def test_missing_username_is_rejected(event):
    event["detail"].pop("requestParameters")
    event["detail"].pop("responseElements")
    with pytest.raises(InvalidEventError, match="user name"):
        lambda_handler(event, None, environ=ENV)


def test_missing_and_invalid_configuration_is_rejected(event):
    with pytest.raises(ConfigurationError, match="MFA_POLICY_ARN"):
        lambda_handler(event, None, environ={})
    with pytest.raises(ConfigurationError, match="DRY_RUN"):
        load_config({**ENV, "DRY_RUN": "sometimes"})
    with pytest.raises(ConfigurationError, match="account must match"):
        lambda_handler(
            event,
            None,
            environ={**ENV, "MFA_POLICY_ARN": "arn:aws:iam::999999999999:policy/EnforceMFA"},
        )


def test_dry_run_is_default_and_performs_no_aws_calls(event):
    iam, sns = mock_clients()
    dry_run_env = {"MFA_POLICY_ARN": POLICY_ARN, "SNS_TOPIC_ARN": TOPIC_ARN}
    result = lambda_handler(event, None, iam_client=iam, sns_client=sns, environ=dry_run_env)
    assert result["status"] == "DRY_RUN"
    assert result["would_check_and_attach"] is True
    assert result["notification"] == "not_sent"
    iam.get_paginator.assert_not_called()
    iam.attach_user_policy.assert_not_called()
    sns.publish.assert_not_called()


def test_existing_policy_is_not_attached_but_success_is_notified(event):
    iam, sns = mock_clients([{"AttachedPolicies": [{"PolicyArn": POLICY_ARN}]}])
    result = lambda_handler(event, None, iam_client=iam, sns_client=sns, environ=ENV)
    assert result["action"] == "already_attached"
    iam.attach_user_policy.assert_not_called()
    sns.publish.assert_called_once()
    assert "already attached" in sns.publish.call_args.kwargs["Message"]


def test_policy_lookup_handles_multiple_pages(event):
    iam, sns = mock_clients()
    iam.get_paginator.return_value.paginate.return_value = [
        {"AttachedPolicies": [{"PolicyArn": "arn:aws:iam::123456789012:policy/Other"}]},
        {"AttachedPolicies": [{"PolicyArn": POLICY_ARN}]},
    ]
    result = lambda_handler(event, None, iam_client=iam, sns_client=sns, environ=ENV)
    assert result["action"] == "already_attached"
    assert iam.get_paginator.return_value.paginate.return_value.__len__() == 2
    iam.attach_user_policy.assert_not_called()


def test_duplicate_delivery_does_not_attach_twice(event):
    iam, sns = mock_clients()
    iam.get_paginator.return_value.paginate.side_effect = [
        [{"AttachedPolicies": []}],
        [{"AttachedPolicies": [{"PolicyArn": POLICY_ARN}]}],
    ]
    first = lambda_handler(event, None, iam_client=iam, sns_client=sns, environ=ENV)
    second = lambda_handler(event, None, iam_client=iam, sns_client=sns, environ=ENV)
    assert first["action"] == "attached"
    assert second["action"] == "already_attached"
    iam.attach_user_policy.assert_called_once()
    assert sns.publish.call_count == 2


def test_attachment_failure_prevents_success_notification(event):
    iam, sns = mock_clients()
    iam.attach_user_policy.side_effect = RuntimeError("synthetic IAM failure")
    with pytest.raises(RuntimeError, match="synthetic IAM failure"):
        lambda_handler(event, None, iam_client=iam, sns_client=sns, environ=ENV)
    sns.publish.assert_not_called()


def test_notification_failure_propagates_after_attachment(event):
    iam, sns = mock_clients()
    sns.publish.side_effect = RuntimeError("synthetic SNS failure")
    with pytest.raises(RuntimeError, match="synthetic SNS failure"):
        lambda_handler(event, None, iam_client=iam, sns_client=sns, environ=ENV)
    iam.attach_user_policy.assert_called_once()


def test_temporary_iam_errors_propagate_for_lambda_retry(event, caplog):
    iam, sns = mock_clients()
    iam.get_paginator.side_effect = TimeoutError("TOKEN_SHOULD_NOT_BE_LOGGED")
    with caplog.at_level(logging.ERROR):
        with pytest.raises(TimeoutError):
            lambda_handler(event, None, iam_client=iam, sns_client=sns, environ=ENV)
    assert "TOKEN_SHOULD_NOT_BE_LOGGED" not in caplog.text
    assert "TimeoutError" in caplog.text
    sns.publish.assert_not_called()


def test_all_json_configuration_and_policy_examples_are_valid():
    paths = [
        path
        for directory in ("config", "policies", "examples")
        for path in (PROJECT / directory).rglob("*.json")
    ]
    assert len(paths) == 7
    for path in paths:
        json.loads(path.read_text(encoding="utf-8-sig"))


def test_example_environment_defaults_to_dry_run():
    values = json.loads(
        (PROJECT / "config/environment.example.json").read_text(encoding="utf-8-sig")
    )
    assert load_config(values).dry_run is True
