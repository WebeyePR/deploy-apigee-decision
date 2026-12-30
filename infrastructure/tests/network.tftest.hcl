mock_provider "google" {
  mock_data "google_project" {
    defaults = { number = "123456789" }
  }
}
variables {
  deployment = {
    project     = "sample-app-123"
    region      = "us-central1"
    environment = "demo"
    number      = "123456789"
    mode        = "explicit"
    host        = "gw.example.test"
    caller      = "client@sample-app-123.iam.gserviceaccount.com"
    runtime     = "gateway@sample-app-123.iam.gserviceaccount.com"
    subnet      = "172.22.0.0/24"
    attachment  = "projects/sample-app-123/regions/us-central1/serviceAttachments/sample"
  }
}
run "explicit" {
  command = plan
  assert {
    condition     = length(google_network_services_gateway.gateway) == 0 && length(google_compute_address.endpoint) == 1 && length(google_dns_record_set.endpoint) == 1 && length(google_privateca_ca_pool_iam_member.issuer) == 0
    error_message = "有感不能创建 SWP 或签发权限"
  }
}
run "transparent" {
  command = plan
  variables {
    deployment = merge(var.deployment, { mode = "transparent", proxy_subnet = "172.23.0.0/23", proxy_host = "proxy.example.test", certificate = "demo-cert", ca_pool = "demo-pool" })
  }
  assert {
    condition     = length(google_network_services_gateway.gateway) == 1 && google_network_security_gateway_security_policy_rule.vertex[0].tls_inspection_enabled && length(google_dns_record_set.endpoint) == 2 && google_compute_firewall.probe["deny"].priority > google_compute_firewall.probe["allow"].priority
    error_message = "检查 TLS、DNS 和出口顺序"
  }
}
run "missing_certificate" {
  command = plan
  variables { deployment = merge(var.deployment, { mode = "transparent" }) }
  expect_failures = [var.deployment]
}
run "wrong_region" {
  command = plan
  variables { deployment = merge(var.deployment, { region = "us-east1" }) }
  expect_failures = [var.deployment]
}
run "wrong_project" {
  command = plan
  variables { deployment = merge(var.deployment, { number = "321" }) }
  expect_failures = [data.google_project.target]
}
