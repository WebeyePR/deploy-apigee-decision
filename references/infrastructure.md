# 新建隔离基础设施

适合全新、同项目、单区域安装。新建两个服务账号、独立 VPC、普通子网、PSC、私有 DNS 与探针出口规则。无感另建专用子网、SWP、TLS 检查策略和 CA 池签发授权。**不接管既有资源，不修改业务流量。** 已有网络或账号时按安装指南逐项复用，不运行此模板。

## 1. 确认一次，自动取值

给用户一份摘要，列出目标、地址段、身份、权限、区域、持续费用及不覆盖的工作负载。询问能否新建独立网络和账号。无感还要确认能否启用 TLS 检查、向指定池授予签发权限及限制出口。已授权的同一范围不重复询问。

先按安装指南完成合成检查与 Apigee 实例创建。使用 Terraform 1.14.3 和锁定的 Google provider。核对账号、组织策略、配额、资源名无冲突。AI 在私有 WORK 下创建 network.json，所有值为字符串，字段如下。

| 字段 | 来源 |
|---|---|
| number、attachment | 项目编号和实例原样返回的 serviceAttachment；逐项与当前项目、区域和实例核对，生产者项目可能不同 |
| subnet | 获批的空闲 RFC1918 普通子网，建议 /24 |
| 仅无感 proxy_subnet、proxy_host | 独立代理专用段，建议 /23，另选受前端证书覆盖的私网域名 |
| 仅无感 certificate、ca_pool | 同项目同区已有区域证书名和专用 CA 池名，均为短名。核对有效期、SAN、根 CA 启用状态和 Network Security 服务代理已存在。缺失时按无感指南先准备证书与 CA |

账号名、环境、区域和模式从 config.json 获取。确认所有地址段与对等网络、现有路由无冲突。模板仅对带专用标签的 IPv4 探针限制出口。不授予模型权限，不生成证书私钥。

## 2. 预览并核对差异

在干净 Bash 中执行，沿用安装指南 gc、gw 定义。禁用命令跟踪、第三方 Terraform 钩子、身份模拟、凭据与端点覆盖。项目和账号必须与配置文件一致。配置、状态、计划和备份均留在仓库外受控目录，不上传聊天或 Git。使用前核对 [敏感状态管理](https://developer.hashicorp.com/terraform/language/manage-sensitive-data)。

```bash
set -euo pipefail
set +x
umask 077
gw inventory
python3 -B scripts/infra.py prepare "$F" "$WORK/network.json"
TF="$WORK/infra"
terraform -chdir="$TF" init -input=false -lockfile=readonly
terraform -chdir="$TF" validate
tf_cloud() (
  set +x
  token=$(gc auth print-access-token)
  test -n "$token" || exit 1
  GOOGLE_OAUTH_ACCESS_TOKEN="$token" terraform -chdir="$TF" "$@"
)
tf_cloud plan -input=false -out=approved.plan
terraform -chdir="$TF" show -json approved.plan | python3 -B scripts/infra.py review
```

review 仅过滤变更动作，不能验证资源归属。核实完整计划中的项目、网络、DNS、账号及签发授权，拒绝越权、额外资源、修改或删除。保留计划 SHA-256。任何变化须重新预览，禁止使用自动批准或跳过检查。

## 3. 应用与交接

确认同一授权范围且计划摘要未变，核对 SHA-256 后才运行 `tf_cloud apply -input=false approved.plan`。保存计划本身允许直接应用，没有二次交互。失败后先看状态与云端，禁止删除状态、重复初始化或自动 destroy。已建资源可能计费。

读取 `terraform -chdir="$TF" output` 的 network、subnet、tag、psc。检查 PSC 为 ACCEPTED、DNS 和证书匹配。有感按需补 TLS 别名。按安装指南补最小 IAM，仅获准账号可预测。无感必须完成扩展与两条授权策略后才允许接入探针。使用指定网络、子网和标签，应用全流量出站。验证直连限制后再讨论业务切换。

[SWP 子网](https://docs.cloud.google.com/secure-web-proxy/docs/initial-setup-steps) · [TLS 检查](https://docs.cloud.google.com/secure-web-proxy/docs/enable-tls-inspection) · [保存计划](https://developer.hashicorp.com/terraform/cli/commands/plan)
