variable "aws_region" {
  description = "AWS region for AWS Config, Lambda, and EventBridge."
  type        = string
  default     = "us-east-1"
}

variable "environment" {
  description = "Deployment environment label."
  type        = string
  default     = "dev"
}

variable "project_name" {
  description = "Prefix for named resources; use lowercase letters, digits, and hyphens."
  type        = string
  default     = "s3-compliance"

  validation {
    condition     = can(regex("^[a-z][a-z0-9-]{2,30}$", var.project_name))
    error_message = "project_name must be 3-31 lowercase letters, digits, or hyphens and start with a letter."
  }
}

variable "enable_remediation" {
  description = "Enable the EventBridge trigger. Remediation Lambda writes remain gated separately."
  type        = bool
  default     = false
}

variable "dry_run" {
  description = "Prevent the remediation function from writing S3 settings."
  type        = bool
  default     = true
}

variable "bucket_arns" {
  description = "Bucket ARNs that the evaluator may inspect and remediation may update. Use explicit bucket ARNs to narrow scope."
  type        = list(string)
  default     = ["arn:aws:s3:::*"]
}

variable "tags" {
  description = "Additional resource tags."
  type        = map(string)
  default     = {}
}