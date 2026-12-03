data "aws_iam_policy_document" "lambda_assume_role" {
  statement {
    effect  = "Allow"
    actions = ["sts:AssumeRole"]
    principals {
      type        = "Service"
      identifiers = ["lambda.amazonaws.com"]
    }
  }
}

resource "aws_iam_role" "evaluate" {
  name               = "${local.evaluator}-role"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume_role.json
}

resource "aws_iam_role" "remediate" {
  name               = "${local.remediator}-role"
  assume_role_policy = data.aws_iam_policy_document.lambda_assume_role.json
}

resource "aws_iam_role_policy" "evaluate" {
  name = "${local.evaluator}-least-privilege"
  role = aws_iam_role.evaluate.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "ReadBucketPublicAccessBlock"
        Effect   = "Allow"
        Action   = ["s3:GetBucketPublicAccessBlock"]
        Resource = var.bucket_arns
      },
      {
        Sid      = "ReportConfigEvaluation"
        Effect   = "Allow"
        Action   = ["config:PutEvaluations"]
        Resource = "*"
      },
      {
        Sid      = "WriteFunctionLogs"
        Effect   = "Allow"
        Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
        Resource = "${aws_cloudwatch_log_group.evaluate.arn}:*"
      }
    ]
  })
}

resource "aws_iam_role_policy" "remediate" {
  name = "${local.remediator}-least-privilege"
  role = aws_iam_role.remediate.id
  policy = jsonencode({
    Version = "2012-10-17"
    Statement = [
      {
        Sid      = "ReadAndSetBucketPublicAccessBlock"
        Effect   = "Allow"
        Action   = ["s3:GetBucketPublicAccessBlock", "s3:PutBucketPublicAccessBlock"]
        Resource = var.bucket_arns
      },
      {
        Sid      = "WriteFunctionLogs"
        Effect   = "Allow"
        Action   = ["logs:CreateLogStream", "logs:PutLogEvents"]
        Resource = "${aws_cloudwatch_log_group.remediate.arn}:*"
      }
    ]
  })
}