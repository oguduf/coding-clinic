variable "kubeconfig_path" { type = string }
variable "kubeconfig_context" { type = string }
variable "release_name" {
  type    = string
  default = "monitoring"
}
variable "namespace" {
  type    = string
  default = "monitoring"
}
variable "grafana_admin_existing_secret" {
  type    = string
  default = "grafana-admin"
}
variable "persistence_enabled" {
  type    = bool
  default = false
}
