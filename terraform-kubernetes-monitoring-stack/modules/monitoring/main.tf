resource "helm_release" "monitoring" {
  name             = var.release_name
  repository       = "https://prometheus-community.github.io/helm-charts"
  chart            = "kube-prometheus-stack"
  version          = var.chart_version
  namespace        = var.namespace
  create_namespace = true
  wait             = true

  values = [
    file("${path.module}/values.yaml"),
    file("${path.module}/alert-rules.yaml"),
    yamlencode({
      fullnameOverride = var.release_name
      prometheus = { prometheusSpec = merge(
        { retention = var.prometheus_retention },
        var.persistence_enabled ? { storageSpec = { volumeClaimTemplate = { spec = merge(
          { accessModes = ["ReadWriteOnce"], resources = { requests = { storage = var.prometheus_storage_size } } },
          var.storage_class_name != "" ? { storageClassName = var.storage_class_name } : {}
        ) } } } : {}
      ) }
      grafana = {
        admin = { existingSecret = var.grafana_admin_existing_secret, userKey = "admin-user", passwordKey = "admin-password" }
        persistence = merge(
          { enabled = var.persistence_enabled, size = var.grafana_storage_size },
          var.storage_class_name != "" ? { storageClassName = var.storage_class_name } : {}
        )
      }
      alertmanager = { alertmanagerSpec = merge({}, var.persistence_enabled ? { storage = { volumeClaimTemplate = { spec = merge(
        { accessModes = ["ReadWriteOnce"], resources = { requests = { storage = var.alertmanager_storage_size } } },
        var.storage_class_name != "" ? { storageClassName = var.storage_class_name } : {}
      ) } } } : {}) }
    })
  ]
}
