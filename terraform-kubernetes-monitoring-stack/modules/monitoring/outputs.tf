output "namespace" { value = helm_release.monitoring.namespace }
output "release_name" { value = helm_release.monitoring.name }
output "status" { value = helm_release.monitoring.status }
output "grafana_service_name" { value = (strcontains(var.release_name, "grafana") ? var.release_name : "${var.release_name}-grafana") }
output "prometheus_service_name" { value = "${var.release_name}-prometheus" }
output "alertmanager_service_name" { value = "${var.release_name}-alertmanager" }
