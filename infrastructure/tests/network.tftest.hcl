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
  assert {
    condition     = length(google_project_iam_custom_role.token[0].permissions) == 1 && contains(google_project_iam_custom_role.token[0].permissions, "iam.serviceAccounts.getAccessToken") && google_service_account_iam_member.apigee_token[0].member == "serviceAccount:service-${var.deployment.number}@gcp-sa-apigee.iam.gserviceaccount.com"
    error_message = "有感网关服务代理缺少专用签发绑定"
  }
  assert {
    condition     = google_project_iam_member.predict.member == "serviceAccount:${var.deployment.runtime}" && length(google_network_security_authz_policy.decision) == 0
    error_message = "仅网关身份可以预测"
  }
  command = plan
  assert {
    condition     = length(google_network_services_gateway.gateway) == 0 && length(google_compute_address.endpoint) == 1 && length(google_dns_record_set.endpoint) == 1 && length(google_privateca_ca_pool_iam_member.issuer) == 0
    error_message = "有感不能创建 SWP 或签发权限"
  }
}
run "transparent" {
  assert {
    condition     = length(google_project_iam_custom_role.token) == 0 && length(google_service_account_iam_member.apigee_token) == 0
    error_message = "无感模式不能新增回源令牌签发授权"
  }
  assert {
    condition     = google_project_iam_member.predict.member == "serviceAccount:${var.deployment.caller}" && google_network_security_authz_policy.decision["decision"].policy_profile == "CONTENT_AUTHZ" && google_network_security_authz_policy.decision["allow"].action == "ALLOW" && !google_network_services_authz_extension.decision[0].fail_open && length(local.paths) == 4
    error_message = "核对无感授权、故障策略和回源身份"
  }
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
run "dedicated_ca" {
  command = plan
  variables {
    deployment = merge(var.deployment, { mode = "transparent", create_ca = true, proxy_subnet = "172.23.0.0/23", proxy_host = "proxy.example.test", certificate = "demo-cert", ca_pool = "demo-pool" })
  }
  assert {
    condition     = length(google_privateca_ca_pool_iam_member.issuer) == 1 && google_privateca_ca_pool.inspection[0].tier == "DEVOPS" && google_privateca_certificate_authority.root[0].deletion_protection
    error_message = "新 CA 必须显式选用并启用删除保护"
  }
}

run "reuse_transparent" {
  assert {
    condition     = google_compute_address.endpoint["swp"].name == google_network_services_gateway.gateway[0].name && google_compute_address.endpoint["psc"].name == "${var.deployment.environment}-psc"
    error_message = "SWP 预留地址须与网关同名，PSC 地址须独立"
  }
  command = plan
  variables {
    deployment = merge(var.deployment, { reuse_instance = true, mode = "transparent", proxy_subnet = "172.23.0.0/23", proxy_host = "proxy.example.test", certificate = "demo-cert", ca_pool = "demo-pool" })
  }
  assert {
    condition     = length(google_privateca_ca_pool_iam_member.issuer) == 0 && google_network_services_authz_extension.decision[0].metadata["apigee-extension-processor"] == "demo-transparent-decision"
    error_message = "隔离试装必须调用本环境的代理"
  }
}
