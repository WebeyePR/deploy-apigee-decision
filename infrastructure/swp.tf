resource "google_compute_subnetwork" "proxy" {
  count         = local.swp ? 1 : 0
  name          = "${local.name}-proxy"
  network       = google_compute_network.private.id
  ip_cidr_range = local.d.proxy_subnet
  purpose       = "REGIONAL_MANAGED_PROXY"
  role          = "ACTIVE"
}
resource "google_privateca_ca_pool_iam_member" "issuer" {
  count    = local.swp ? 1 : 0
  ca_pool  = local.d.ca_pool
  location = local.region
  role     = "roles/privateca.certificateManager"
  member   = "serviceAccount:service-${data.google_project.target.number}@gcp-sa-networksecurity.iam.gserviceaccount.com"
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
