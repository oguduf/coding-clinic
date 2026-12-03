from unittest.mock import Mock, patch

import pytest
import remediate
from botocore.exceptions import ClientError

RULE = "s3-compliance-dev-public-access"
EVENT = {
    "source": "aws.config",
    "detail-type": "Config Rules Compliance Change",
    "account": "123456789012",
    "region": "us-east-1",
    "detail": {
        "awsAccountId": "123456789012",
        "awsRegion": "us-east-1",
        "configRuleName": RULE,
        "resourceType": "AWS::S3::Bucket",
        "resourceId": "lab-bucket",
        "newEvaluationResult": {"complianceType": "NON_COMPLIANT"},
    },
}


def protected():
    return {key: True for key in remediate.REQUIRED}


def incomplete():
    value = protected()
    value["BlockPublicAcls"] = False
    return value


def api_error(code):
    return ClientError({"Error": {"Code": code, "Message": "mocked"}}, "GetPublicAccessBlock")


def invoke(monkeypatch, s3, *, enabled="true", dry_run="false", event=None):
    monkeypatch.setenv("CONFIG_RULE_NAME", RULE)
    monkeypatch.setenv("ENABLE_REMEDIATION", enabled)
    monkeypatch.setenv("DRY_RUN", dry_run)
    with patch.object(remediate.boto3, "client", return_value=s3):
        return remediate.lambda_handler(EVENT if event is None else event, None)


def test_live_action_enables_and_verifies_all_four_settings(monkeypatch):
    s3 = Mock()
    s3.get_public_access_block.side_effect = [
        {"PublicAccessBlockConfiguration": incomplete()},
        {"PublicAccessBlockConfiguration": protected()},
    ]
    assert invoke(monkeypatch, s3)["status"] == "remediated"
    s3.put_public_access_block.assert_called_once_with(
        Bucket="lab-bucket", ExpectedBucketOwner="123456789012",
        PublicAccessBlockConfiguration=protected(),
    )


def test_already_protected_bucket_is_skipped(monkeypatch):
    s3 = Mock()
    s3.get_public_access_block.return_value = {"PublicAccessBlockConfiguration": protected()}
    assert invoke(monkeypatch, s3)["status"] == "already_compliant"
    s3.put_public_access_block.assert_not_called()


def test_dry_run_and_disabled_modes_never_write(monkeypatch):
    for enabled, dry_run, expected in (("true", "true", "simulated"), ("false", "false", "disabled")):
        s3 = Mock()
        s3.get_public_access_block.return_value = {"PublicAccessBlockConfiguration": incomplete()}
        assert invoke(monkeypatch, s3, enabled=enabled, dry_run=dry_run)["status"] == expected
        s3.put_public_access_block.assert_not_called()


def test_unrelated_rule_and_compliant_event_are_ignored(monkeypatch):
    s3 = Mock()
    unrelated = {**EVENT, "detail": {**EVENT["detail"], "configRuleName": "other-rule"}}
    compliant = {**EVENT, "detail": {**EVENT["detail"], "newEvaluationResult": {"complianceType": "COMPLIANT"}}}
    assert invoke(monkeypatch, s3, event=unrelated)["status"] == "ignored"
    assert invoke(monkeypatch, s3, event=compliant)["status"] == "ignored"
    assert invoke(monkeypatch, s3, event={})["status"] == "ignored"
    s3.get_public_access_block.assert_not_called()


def test_missing_block_configuration_can_be_remediated(monkeypatch):
    s3 = Mock()
    s3.get_public_access_block.side_effect = [
        api_error("NoSuchPublicAccessBlockConfiguration"),
        {"PublicAccessBlockConfiguration": protected()},
    ]
    assert invoke(monkeypatch, s3)["status"] == "remediated"
    s3.put_public_access_block.assert_called_once()


def test_duplicate_event_converges_without_second_write(monkeypatch):
    s3 = Mock()
    s3.get_public_access_block.side_effect = [
        {"PublicAccessBlockConfiguration": incomplete()},
        {"PublicAccessBlockConfiguration": protected()},
        {"PublicAccessBlockConfiguration": protected()},
    ]
    assert invoke(monkeypatch, s3)["status"] == "remediated"
    assert invoke(monkeypatch, s3)["status"] == "already_compliant"
    s3.put_public_access_block.assert_called_once()


def test_access_denied_propagates(monkeypatch):
    s3 = Mock()
    s3.get_public_access_block.side_effect = api_error("AccessDenied")
    with pytest.raises(ClientError):
        invoke(monkeypatch, s3)
    s3.put_public_access_block.assert_not_called()


def test_failed_post_write_verification_does_not_claim_success(monkeypatch):
    s3 = Mock()
    s3.get_public_access_block.side_effect = [
        {"PublicAccessBlockConfiguration": incomplete()},
        {"PublicAccessBlockConfiguration": incomplete()},
    ]
    with pytest.raises(RuntimeError, match="verification failed"):
        invoke(monkeypatch, s3)