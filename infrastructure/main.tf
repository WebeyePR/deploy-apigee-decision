terraform {
  required_version = ">= 1.9, < 2.0"
  required_providers {
    google = {
      source  = "hashicorp/google"
      version = "= 8.12.0"
    }
  }
}
variable "deployment" {
  type = object({
    reuse_instance = optional(bool, false)
    project        = string
    region         = string
    environment    = string
    mode           = string
    host           = string
    caller         = string
    runtime        = string
    subnet         = string
    attachment     = string
    proxy_subnet   = optional(string, "")
    proxy_host     = optional(string, "")
    certificate    = optional(string, "")
    ca_pool        = optional(string, "")
    create_ca      = optional(bool, false)
    number         = string
  })
  validation {
    condition     = contains(["explicit", "transparent"], var.deployment.mode) && var.deployment.caller != var.deployment.runtime && alltrue([for sa in [var.deployment.caller, var.deployment.runtime] : endswith(sa, "@${var.deployment.project}.iam.gserviceaccount.com")]) && can(regex("^([a-z][a-z0-9-]*[a-z0-9]|[a-z])$", var.deployment.environment))
    error_message = "请核对模式、名称及两个独立的同项目身份。"
  }
  validation {
    condition     = can(regex("^(https://www[.]googleapis[.]com/compute/v1/)?projects/[^/]+/regions/${var.deployment.region}/serviceAttachments/[a-z0-9-]+$", var.deployment.attachment)) && can(cidrnetmask(var.deployment.subnet))
    error_message = "需要目标区域实例返回的服务附件和 IPv4 子网。"
  }
  validation {
    condition     = var.deployment.mode != "transparent" || (can(cidrnetmask(var.deployment.proxy_subnet)) && var.deployment.proxy_host != var.deployment.host && length(var.deployment.proxy_host) > 0 && alltrue([for item in ["certificates/${var.deployment.certificate}", "caPools/${var.deployment.ca_pool}"] : can(regex("^[a-zA-Z]+/[a-z][a-z0-9-]+$", item))]))
    error_message = "无感模式需要独立代理子网、代理域名、同区证书名及 CA 池名。"
  }
}
locals {
  d      = var.deployment
  name   = local.d.environment
  swp    = local.d.mode == "transparent"
  region = local.d.region
  parent = "projects/${local.d.project}/locations/${local.region}"
}
provider "google" {
  project = local.d.project
  region  = local.region
}
data "google_project" "target" {
  project_id = local.d.project
  lifecycle {
    postcondition {
      condition     = tostring(self.number) == local.d.number
      error_message = "项目编号与已确认目标不一致。"
    }
  }
}
resource "google_service_account" "identity" {
  for_each   = { caller = local.d.caller, runtime = local.d.runtime }
  account_id = split("@", each.value)[0]
  depends_on = [data.google_project.target]
}
resource "google_compute_network" "private" {
  name                    = "${local.name}-ai"
  auto_create_subnetworks = false
  depends_on              = [data.google_project.target]
}
resource "google_compute_subnetwork" "clients" {
  name          = "${local.name}-clients"
  network       = google_compute_network.private.id
  ip_cidr_range = local.d.subnet
}
resource "google_compute_address" "endpoint" {
  for_each = toset(local.swp ? ["psc", "swp"] : ["psc"])
  # SWP 预留地址必须与网关短名一致。PSC 继续使用独立名称。
  name         = each.key == "swp" ? local.name : "${local.name}-${each.key}"
  address_type = "INTERNAL"
  subnetwork   = google_compute_subnetwork.clients.id
}
resource "google_compute_forwarding_rule" "psc" {
  name                  = "${local.name}-psc"
  network               = google_compute_network.private.id
  ip_address            = google_compute_address.endpoint["psc"].id
  load_balancing_scheme = ""
  target                = local.d.attachment
  no_automate_dns_zone  = true
}
locals {
  records = merge({ psc = local.d.host }, local.swp ? { swp = local.d.proxy_host } : {})
}
resource "google_dns_managed_zone" "private" {
  for_each   = local.records
  name       = "${local.name}-${each.key}"
  dns_name   = "${each.value}."
  visibility = "private"
  private_visibility_config {
    networks { network_url = google_compute_network.private.id }
  }
}
resource "google_dns_record_set" "endpoint" {
  for_each     = local.records
  managed_zone = google_dns_managed_zone.private[each.key].name
  name         = "${each.value}."
  type         = "A"
  ttl          = 60
  rrdatas      = [google_compute_address.endpoint[each.key].address]
}
# 只约束带专用标签的新 IPv4 探针。未附加标签的业务不在范围内。
resource "google_compute_firewall" "probe" {
  for_each           = toset(["allow", "deny"])
  name               = "${local.name}-probe-${each.key}"
  network            = google_compute_network.private.id
  direction          = "EGRESS"
  priority           = each.key == "allow" ? 900 : 1000
  target_tags        = ["${local.name}-probe"]
  destination_ranges = each.key == "allow" ? ["${google_compute_address.endpoint[local.swp ? "swp" : "psc"].address}/32"] : ["0.0.0.0/0"]
  dynamic "allow" {
    for_each = each.key == "allow" ? [1] : []
    content {
      protocol = "tcp"
      ports    = ["443"]
    }
  }
  dynamic "deny" {
    for_each = each.key == "deny" ? [1] : []
    content { protocol = "all" }
  }
}
output "network" { value = google_compute_network.private.name }
output "subnet" { value = google_compute_subnetwork.clients.name }
output "tag" { value = "${local.name}-probe" }
output "psc" { value = google_compute_forwarding_rule.psc.name }

# 仅新增专用角色及一个成员。避免覆盖已有项目 IAM 策略。
resource "google_project_iam_custom_role" "predict" {
  role_id     = "gateway_${replace(local.name, "-", "_")}_predict"
  title       = "Gateway ${local.name} prediction"
  permissions = ["aiplatform.endpoints.predict"]
  depends_on  = [data.google_project.target]
}
locals {
  predictor = local.swp ? local.d.caller : local.d.runtime
}
resource "google_project_iam_member" "predict" {
  project    = local.d.project
  role       = google_project_iam_custom_role.predict.name
  member     = "serviceAccount:${local.predictor}"
  depends_on = [google_service_account.identity, google_network_security_authz_policy.decision]
}

# 仅有感代理代表本次专用回源账号签发令牌，禁止在项目范围授予此角色。
resource "google_project_iam_custom_role" "token" {
  count       = local.swp ? 0 : 1
  role_id     = "gateway_${replace(local.name, "-", "_")}_token"
  title       = "Gateway ${local.name} access token"
  permissions = ["iam.serviceAccounts.getAccessToken"]
  depends_on  = [data.google_project.target]
}
resource "google_service_account_iam_member" "apigee_token" {
  count              = local.swp ? 0 : 1
  service_account_id = google_service_account.identity["runtime"].name
  role               = google_project_iam_custom_role.token[0].name
  member             = "serviceAccount:service-${local.d.number}@gcp-sa-apigee.iam.gserviceaccount.com"
}
