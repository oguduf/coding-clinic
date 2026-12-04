variable "release_name" {
  type    = string
  default = "monitoring"
  validation {
    condition     = length(var.release_name) > 0 && length(var.release_name) <= 26 && can(regex("^[a-z0-9]([-a-z0-9]*[a-z0-9])?$", var.release_name))
    error_message = "Use a DNS-compatible release name of at most 26 characters."
  }
}
variable "namespace" {
  type    = string
  default = "monitoring"
  validation {
    condition     = length(var.namespace) <= 63 && can(regex("^[a-z0-9]([-a-z0-9]*[a-z0-9])?$", var.namespace))
    error_message = "Namespace must be a DNS label."
  }
}
variable "chart_version" {
  type    = string
  default = "70.4.1"
}
variable "prometheus_retention" {
  type    = string
  default = "7d"
  validation {
    condition     = can(regex("^[1-9][0-9]*(h|d|w|y)$", var.prometheus_retention))
    error_message = "Retention must be a positive duration, such as 7d."
  }
}
variable "persistence_enabled" {
  type    = bool
  default = false
}
variable "storage_class_name" {
  type    = string
  default = ""
}
variable "prometheus_storage_size" {
  type    = string
  default = "10Gi"
  validation {
    condition     = can(regex("^[1-9][0-9]*(Mi|Gi|Ti)$", var.prometheus_storage_size))
    error_message = "Use a positive Kubernetes storage size such as 10Gi."
  }
}
variable "grafana_storage_size" {
  type    = string
  default = "5Gi"
  validation {
    condition     = can(regex("^[1-9][0-9]*(Mi|Gi|Ti)$", var.grafana_storage_size))
    error_message = "Use a positive Kubernetes storage size such as 5Gi."
  }
}
variable "alertmanager_storage_size" {
  type    = string
  default = "2Gi"
  validation {
    condition     = can(regex("^[1-9][0-9]*(Mi|Gi|Ti)$", var.alertmanager_storage_size))
    error_message = "Use a positive Kubernetes storage size such as 2Gi."
  }
}
variable "grafana_admin_existing_secret" {
  type    = string
  default = "grafana-admin"
  validation {
    condition     = length(var.grafana_admin_existing_secret) > 0 && length(var.grafana_admin_existing_secret) <= 253 && can(regex("^[a-z0-9]([-a-z0-9.]*[a-z0-9])?$", var.grafana_admin_existing_secret))
    error_message = "Provide the name of an existing Grafana Secret."
  }
}
