import json
from datetime import UTC, datetime
from unittest.mock import Mock, patch

import evaluate
import pytest
from botocore.exceptions import ClientError


def config_event(status="OK", message="ConfigurationItemChangeNotification"):
    item = {
        "resourceType": "AWS::S3::Bucket",
        "resourceId": "lab-bucket",
        "configurationItemStatus": status,
        "configurationItemCaptureTime": "2026-01-15T12:00:00Z",
        "awsRegion": "us-east-1",
        "awsAccountId": "123456789012",
    }
    key = "configurationItemSummary" if message.startswith("Oversized") else "configurationItem"
    return {"invokingEvent": json.dumps({"messageType": message, key: item}), "resultToken": "token-1", "eventLeftScope": False}


def mocked_clients(s3_response=None, s3_error=None):
    s3 = Mock()
    config = Mock()
    if s3_error:
        s3.get_public_access_block.side_effect = s3_error
    else:
        s3.get_public_access_block.return_value = s3_response
    config.put_evaluations.return_value = {"FailedEvaluations": []}
    def client(name, **kwargs):
        return s3 if name == "s3" else config
    return s3, config, client


def block(**changes):
    settings = {key: True for key in evaluate.REQUIRED_SETTINGS}
    settings.update(changes)
    return {"PublicAccessBlockConfiguration": settings}


def api_error(code):
    return ClientError({"Error": {"Code": code, "Message": "mocked"}}, "GetPublicAccessBlock")


def test_all_four_settings_report_compliant():
    s3, config, client = mocked_clients(block())
    with patch.object(evaluate.boto3, "client", side_effect=client):
        result = evaluate.lambda_handler(config_event(), None)
    assert result["compliance"] == "COMPLIANT"
    evaluation = config.put_evaluations.call_args.kwargs["Evaluations"][0]
    assert evaluation["ComplianceType"] == "COMPLIANT"
    assert evaluation["OrderingTimestamp"] == datetime(2026, 1, 15, 12, tzinfo=UTC)
    assert config.put_evaluations.call_args.kwargs["ResultToken"] == "token-1"
    s3.get_public_access_block.assert_called_once_with(Bucket="lab-bucket", ExpectedBucketOwner="123456789012")


def test_any_disabled_setting_is_noncompliant():
    _, config, client = mocked_clients(block(IgnorePublicAcls=False))
    with patch.object(evaluate.boto3, "client", side_effect=client):
        result = evaluate.lambda_handler(config_event(), None)
    assert result["compliance"] == "NON_COMPLIANT"
    assert config.put_evaluations.call_args.kwargs["Evaluations"][0]["ComplianceType"] == "NON_COMPLIANT"


def test_missing_public_access_block_is_noncompliant():
    _, _, client = mocked_clients(s3_error=api_error("NoSuchPublicAccessBlockConfiguration"))
    with patch.object(evaluate.boto3, "client", side_effect=client):
        assert evaluate.lambda_handler(config_event(), None)["compliance"] == "NON_COMPLIANT"


def test_deleted_resource_is_not_applicable_without_s3_call():
    s3, config, client = mocked_clients()
    with patch.object(evaluate.boto3, "client", side_effect=client):
        result = evaluate.lambda_handler(config_event("ResourceDeleted"), None)
    assert result["compliance"] == "NOT_APPLICABLE"
    s3.get_public_access_block.assert_not_called()
    assert config.put_evaluations.call_args.kwargs["Evaluations"][0]["ComplianceType"] == "NOT_APPLICABLE"


def test_oversized_event_is_supported():
    _, _, client = mocked_clients(block())
    with patch.object(evaluate.boto3, "client", side_effect=client):
        result = evaluate.lambda_handler(config_event(message="OversizedConfigurationItemChangeNotification"), None)
    assert result["compliance"] == "COMPLIANT"


def test_invalid_event_and_missing_token_are_rejected():
    with pytest.raises(ValueError):
        evaluate.lambda_handler({}, None)
    event = config_event()
    del event["resultToken"]
    with pytest.raises(ValueError, match="resultToken"):
        evaluate.lambda_handler(event, None)


def test_aws_errors_never_report_false_compliance():
    _, config, client = mocked_clients(s3_error=api_error("AccessDenied"))
    with patch.object(evaluate.boto3, "client", side_effect=client), pytest.raises(ClientError):
        evaluate.lambda_handler(config_event(), None)
    config.put_evaluations.assert_not_called()