# 新建隔离基础设施

适合全新、同项目、单区域安装。新建两个服务账号、独立 VPC、普通子网、PSC、私有 DNS 与探针出口规则。无感另建专用子网、SWP 和 TLS 检查策略。仅新建 CA 池时由模板管理签发授权。**不接管既有资源，不修改业务流量。** 已有网络或账号时按安装指南逐项复用，不运行此模板。

## 1. 确认一次，自动取值

给用户一份摘要，列出目标、地址段、身份、权限、区域、持续费用及不覆盖的工作负载。询问能否新建独立网络、账号、项目自定义角色并给专用账号新增项目级预测权限。Terraform 显示新增 IAM member 仍会写入项目 IAM 政策。确认时列清成员、权限和清理方式，禁止覆盖整份政策或删除其他成员。无感还要确认能否启用 TLS 检查、向指定池授予签发权限及限制出口。已授权的同一范围不重复询问。

先按安装指南完成合成检查与 Apigee 实例创建或复用核查。使用 Terraform 1.14.3 和锁定的 Google provider。核对账号、组织策略、配额、资源名无冲突。AI 在私有 WORK 下创建 network.json，所有值为字符串，字段如下。

| 字段 | 来源 |
|---|---|
| number、attachment | 项目编号和实例原样返回的 serviceAttachment；逐项与当前项目、区域和实例核对，生产者项目可能不同 |
| subnet | 获批的空闲 RFC1918 普通子网，建议 /24 |
| 仅无感 proxy_subnet、proxy_host | 独立代理专用段，建议 /23，另选受前端证书覆盖的私网域名 |
| 仅无感 certificate、ca_pool | 同项目同区的前端证书及检查 CA 池短名。核对 SAN、有效期、Network Security 服务代理和证书信任范围 |
| 仅无感 create_ca | 默认字符串 no，复用含已启用根 CA 的专用池。选 yes 会另建收费 DevOps 池与启用删除保护的根 CA，需明确确认。先核实池名未占用 |

**复用已有池**　先按 [Google SWP 指南](https://docs.cloud.google.com/secure-web-proxy/docs/enable-tls-inspection)核对 Network Security 服务代理、池及继承权限。官方示例使用 `roles/privateca.certificateManager`。[角色权限表](https://docs.cloud.google.com/iam/docs/roles-permissions/privateca)显示 `certificateRequester` 包含签发所需的 `privateca.certificates.create`，不含 Manager 的额外读取权限。核对同一服务代理、池、绑定条件和现有 TLS 策略，获准试验时用独立入口实际验证证书链和请求。不能仅凭角色名判定兼容或自动扩权。由池管理员核实签发能力及授权范围，未确认则暂停。已有池的 IAM 不纳入新 Terraform 状态，清理时保留。旧版状态含 issuer 时禁止直接套用新模板，以免计划删除原授权。

账号名、环境、区域和模式从 config.json 获取。确认所有地址段与对等网络、现有路由无冲突。模板仅对带专用标签的 IPv4 探针限制出口。Terraform 创建仅含 [aiplatform.endpoints.predict](https://docs.cloud.google.com/vertex-ai/generative-ai/docs/access-control) 的项目自定义角色，有感授予 runtime，无感授予 caller。该权限覆盖项目内可预测的资源，不限于模型名单。必须确认项目级授权范围且禁止未受管主体模拟这些账号。模板不创建账号密钥，不生成前端证书私钥。

**无感地址**　同区预留的 SWP 内网地址资源必须使用网关短名（environment），PSC 用 environment 加 `-psc`。先检查两者均未占用。遇到 `resource.addresses` 提示地址已用，先核对地址名称、区域、使用方和计划归属。不要释放现有业务地址。旧状态若计划替换地址，暂停首装，单独评估 DNS、防火墙及代理的影响。

### 无感前端证书

先用 [Certificate Manager](https://docs.cloud.google.com/certificate-manager/docs/reference/certificate-manager/rest/v1/projects.locations.certificates) 核对已有证书。若缺失，请客户通过组织 PKI 提供经过批准的 PEM 链、匹配的私钥文件和可信根路径。禁止把内容发给 AI。仅当允许在受控签发机器上导入时用以下命令。需要 OpenSSL 3，叶证书排第一，使用明确的代理 DNS SAN，私钥权限 600。检查与导入分开执行。

```bash
files=("$F" "$WORK/network.json" "$CHAIN" "$KEY" "$CA")
python3 -B scripts/certificate.py check "${files[@]}"
# 用户确认受控机器向指定项目上传证书和私钥，核对摘要后再单独执行
python3 -B scripts/certificate.py import "${files[@]}" --confirm "$CERT_CODE"
```

证书导入使用 create，不覆盖同名资源。仅支持本地可非交互读取的 PEM，硬件密钥或受密码保护的密钥走组织既有流程。检查 CA 用于签发流量检查证书，不能替代代理前端证书。更换证书后重新验证 TLS。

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

读取 `terraform -chdir="$TF" output` 的 network、subnet、tag、psc。检查 PSC 为 ACCEPTED、DNS 和证书匹配。有感按需补 TLS 别名。核实预测角色、服务代理和部署者权限。无感 Terraform 会创建扩展及两条授权策略，可能并行完成。在代理发布、授权与证书全部回读之前禁止接入任何工作负载。使用指定网络、子网和标签，应用全流量出站。验证直连限制后再讨论业务切换。

[SWP 子网](https://docs.cloud.google.com/secure-web-proxy/docs/initial-setup-steps) · [TLS 检查](https://docs.cloud.google.com/secure-web-proxy/docs/enable-tls-inspection) · [保存计划](https://developer.hashicorp.com/terraform/cli/commands/plan)
