module "monitoring" {
  source                        = "../../modules/monitoring"
  release_name                  = var.release_name
  namespace                     = var.namespace
  grafana_admin_existing_secret = var.grafana_admin_existing_secret
  persistence_enabled           = var.persistence_enabled
}
output "monitoring" {
  value = {
    namespace            = module.monitoring.namespace
    grafana_service      = module.monitoring.grafana_service_name
    prometheus_service   = module.monitoring.prometheus_service_name
    alertmanager_service = module.monitoring.alertmanager_service_name
  }
}
