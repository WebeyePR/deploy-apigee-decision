resource "google_compute_subnetwork" "proxy" {
  count         = local.swp ? 1 : 0
  name          = "${local.name}-proxy"
  network       = google_compute_network.private.id
  ip_cidr_range = local.d.proxy_subnet
  purpose       = "REGIONAL_MANAGED_PROXY"
  role          = "ACTIVE"
}
resource "google_privateca_ca_pool_iam_member" "issuer" {
  depends_on = [google_privateca_certificate_authority.root, google_privateca_ca_pool.inspection]
  count      = local.swp && local.d.create_ca ? 1 : 0
  ca_pool    = local.d.ca_pool
  location   = local.region
  role       = "roles/privateca.certificateManager"
  member     = "serviceAccount:service-${data.google_project.target.number}@gcp-sa-networksecurity.iam.gserviceaccount.com"
}
resource "google_network_security_tls_inspection_policy" "inspect" {
  count      = local.swp ? 1 : 0
  name       = local.name
  location   = local.region
  ca_pool    = "${local.parent}/caPools/${local.d.ca_pool}"
  depends_on = [google_privateca_ca_pool_iam_member.issuer]
}
resource "google_network_security_gateway_security_policy" "policy" {
  count                 = local.swp ? 1 : 0
  name                  = local.name
  location              = local.region
  tls_inspection_policy = google_network_security_tls_inspection_policy.inspect[0].id
}
resource "google_network_security_gateway_security_policy_rule" "vertex" {
  count                   = local.swp ? 1 : 0
  name                    = "vertex-global"
  location                = local.region
  gateway_security_policy = google_network_security_gateway_security_policy.policy[0].name
  enabled                 = true
  priority                = 100
  basic_profile           = "ALLOW"
  tls_inspection_enabled  = true
  session_matcher         = "host() == 'aiplatform.googleapis.com'"
}
resource "google_network_services_gateway" "gateway" {
  count                   = local.swp ? 1 : 0
  name                    = local.name
  location                = local.region
  type                    = "SECURE_WEB_GATEWAY"
  routing_mode            = "EXPLICIT_ROUTING_MODE"
  network                 = google_compute_network.private.id
  subnetwork              = google_compute_subnetwork.clients.id
  addresses               = [google_compute_address.endpoint["swp"].address]
  ports                   = [443]
  certificate_urls        = ["${local.parent}/certificates/${local.d.certificate}"]
  gateway_security_policy = google_network_security_gateway_security_policy.policy[0].id
  depends_on              = [google_compute_subnetwork.proxy, google_network_security_gateway_security_policy_rule.vertex]
}

# 两条策略可能并行创建，全部回读前禁止接入工作负载。
resource "google_network_services_authz_extension" "decision" {
  count                 = local.swp ? 1 : 0
  name                  = local.name
  location              = local.region
  authority             = local.d.host
  service               = local.d.host
  load_balancing_scheme = "INTERNAL_MANAGED"
  timeout               = "5s"
  fail_open             = false
  metadata = {
    "apigee-extension-processor" = var.deployment.reuse_instance ? "${var.deployment.environment}-transparent-decision" : "transparent-decision"
    "apigee-request-body"        = "true"
  }
  depends_on = [google_dns_record_set.endpoint, google_compute_forwarding_rule.psc]
}
locals {
  paths = [for pair in setproduct(["v1", "v1beta1"], ["publishers/google/models/", "endpoints/openapi/chat/completions"]) :
    "/${pair[0]}/projects/${local.d.project}/locations/global/${pair[1]}"
  ]
}
resource "google_network_security_authz_policy" "decision" {
  for_each       = local.swp ? { decision = "CUSTOM", allow = "ALLOW" } : {}
  name           = "${local.name}-${each.key}"
  location       = local.region
  action         = each.value
  policy_profile = each.value == "CUSTOM" ? "CONTENT_AUTHZ" : "REQUEST_AUTHZ"
  target {
    resources             = ["projects/${local.d.number}/locations/${local.region}/gateways/${local.name}"]
    load_balancing_scheme = "INTERNAL_MANAGED"
  }
  dynamic "custom_provider" {
    for_each = each.value == "CUSTOM" ? [1] : []
    content {
      authz_extension { resources = [google_network_services_authz_extension.decision[0].id] }
    }
  }
  http_rules {
    to {
      operations {
        methods = ["POST"]
        hosts { exact = "aiplatform.googleapis.com" }
        dynamic "paths" {
          for_each = local.paths
          content { prefix = paths.value }
        }
      }
    }
  }
  depends_on = [google_network_services_gateway.gateway]
}

resource "google_privateca_ca_pool" "inspection" {
  count      = local.swp && local.d.create_ca ? 1 : 0
  location   = local.region
  name       = local.d.ca_pool
  tier       = "DEVOPS"
  depends_on = [data.google_project.target]
}
resource "google_privateca_certificate_authority" "root" {
  count                    = local.swp && local.d.create_ca ? 1 : 0
  location                 = local.region
  pool                     = google_privateca_ca_pool.inspection[0].name
  certificate_authority_id = "${local.name}-inspection"
  type                     = "SELF_SIGNED"
  desired_state            = "ENABLED"
  deletion_protection      = true
  key_spec { algorithm = "RSA_PKCS1_4096_SHA256" }
  config {
    subject_config {
      subject {
        common_name  = "${local.name} TLS inspection"
        organization = local.d.project
      }
    }
    x509_config {
      ca_options { is_ca = true }
      key_usage {
        base_key_usage {
          cert_sign = true
          crl_sign  = true
        }
        extended_key_usage {}
      }
    }
  }
}
