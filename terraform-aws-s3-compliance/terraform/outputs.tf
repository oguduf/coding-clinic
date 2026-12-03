output "config_rule_name" {
  description = "AWS Config custom rule name."
  value       = aws_config_config_rule.s3_public_access.name
}

output "evaluation_lambda_name" {
  description = "Evaluation Lambda function name."
  value       = aws_lambda_function.evaluate.function_name
}

output "remediation_lambda_name" {
  description = "Remediation Lambda function name."
  value       = aws_lambda_function.remediate.function_name
}

output "remediation_event_rule_name" {
  description = "EventBridge rule name; disabled unless enable_remediation is true."
  value       = aws_cloudwatch_event_rule.noncompliant_bucket.name
}