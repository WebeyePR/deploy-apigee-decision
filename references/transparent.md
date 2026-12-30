# 无感 · 标准 SWP 隔离试点

**仅限明确接受限制的试点**。[SWP 内容授权](https://docs.cloud.google.com/service-extensions/docs/configure-extensions-for-swp)曾为 Preview，[Extension Processor 限制](https://docs.cloud.google.com/apigee/docs/api-platform/service-extensions/extension-processor-overview#limitations)列出本模板依赖的 ServiceCallout。首次执行先重查支持矩阵。未取得支持或更换链路复验前不得承诺生产支持。不要改用 Flash 或放行失败。禁止开启正文日志。

使用 Terraform 时先完成第 2 步的证书和 CA 准备，再按[自动化指南](infrastructure.md)创建网络与代理。已自动创建的资源只回读，禁止重复创建。Terraform 路径同样需要发布 Apigee 代理，但必须跳过第 4 步的三个 import 命令，直接按第 5 步核对 Terraform 结果。

1. 按 install.md 建专用环境和 PSC。确认 HOST 为环境组的私有域名，域名解析与服务附件属客户。确认同区可用 SWP 扩展、内部地址、证书和配额。执行前用本机 gcloud --help 核实 beta 命令。R 是部署区，模型默认 global，不能由代理区推算模型可用区。
2. 按[初始设置](https://docs.cloud.google.com/secure-web-proxy/docs/initial-setup-steps)在 NET 建普通子网和同区 REGIONAL_MANAGED_PROXY 专用子网，普通子网预留 SWP 地址。按[TLS 检查](https://docs.cloud.google.com/secure-web-proxy/docs/enable-tls-inspection)创建私有 CA 池和启用的根 CA，仅给 Network Security 服务代理在该池签发的权限。创建指向池的 TLS Inspection Policy，绑定 Gateway Security Policy。用 Certificate Manager 区域证书覆盖代理的连接名或 IP SAN。公有证书链或私有 CA 通过受信渠道安装，私钥不进工作区。
3. 创建同名 ENV 的标准 SECURE_WEB_GATEWAY，显式代理、HTTPS 443、NET、普通子网、前端证书及上述安全策略。规则 priority 100、ALLOW、tlsInspectionEnabled=true，sessionMatcher 仅匹配 host() == 'aiplatform.googleapis.com'，其他默认拒绝。此时不得接入业务流量。
4. 按 install.md 发布共享流程及 transparent-decision。NUMBER 必须来自当前项目编号。以下仅在同名扩展和两条策略均不存在时运行，每条独立检查。生成的是 JSON 形式的 YAML。
```bash
D="$WORK/swp"
python3 scripts/swp.py "$F" "$NUMBER" "$D"
gc beta service-extensions authz-extensions import "$ENV" --location="$R" --source="$D/extension.yaml"
gc beta network-security authz-policies import "$ENV-decision" --location="$R" --source="$D/custom.yaml"
gc beta network-security authz-policies import "$ENV-allow" --location="$R" --source="$D/allow.yaml"
```
5. 用对应 describe 回读。要求 CUSTOM 与 ALLOW 指向同一网关及相同 POST 路径，CUSTOM 使用 CONTENT_AUTHZ、请求体开启、failOpen=false、超时 5s。检查没有放宽规则。只有检测通过才允许发往模型。超时和拒绝均需反向验证。
6. 用新建隔离工作负载，先允许到 SWP 的 TCP 443 和必要依赖，再拒绝其他出口，覆盖 IPv4 和启用的 IPv6。禁止放开全部 Google API。使用 Direct VPC 全流量出站。信任代理前端及检查 CA，设置 HTTPS_PROXY=https://代理证书名:443，NO_PROXY 仅 metadata.google.internal,169.254.169.254。SDK 使用 Vertex 模式，保留 base_url 和 caller 身份，关闭可选 mTLS 自动切换。测试见 verify.md。
7. 经单独授权后才在客户范围内强制 [run.allowedVPCEgress](https://docs.cloud.google.com/run/docs/securing/using-vpc-service-controls) 仅 all-traffic。它不选网络，不自动改旧版。限定可选子网和连接器，逐个迁移服务、Job 和旧版入口。VM/GKE 单独管理出口。对 Vertex AI 先[模拟服务边界](https://docs.cloud.google.com/vpc-service-controls/docs/dry-run-mode)核对 SWP 来源和例外，再按来源和身份强制，验证外部拒绝。无组织权限时列为未覆盖，不能声称全项目生效。

首装只允许 global、v1 或 v1beta1 的原生文本生成、SSE 和兼容 Chat。正文上限按 JS 字符串长度 32,768 计。拒绝区域端点、媒体输入、预测及轮询。SDK 若原本指定区域，需要调整 location 或另行设计。工具声明与生成配置不作为对话评分，函数参数和返回值可能送检，外部工具调用不在保护范围。
