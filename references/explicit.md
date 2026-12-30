# 有感 · 私网网关

首次采用此路径时说明客户端需要修改 URL、认证和证书。调用者必须有到 PSC 的私网路由。直接使用原 Vertex 地址不会经过此代理。

- 使用 install.md 的有感环境。发布前验证目标项目 global 上所选模型可用，确认请求可以将对话发送到 Decision 2。不要把业务模型权限授予探针账号。脚本将 caller 的数字 uniqueId 写入 VerifyJWT 的 Subject，Audience 固定为 https://HOST。服务账号改变需重新发布并复测。
- 取 Apigee 组织的公开 CA 证书，核对证书链和 SAN。直连 PSC 时，若环境组域名不在证书内，在私有 DNS 中将证书覆盖的实际 TLS 名（通常 ENV.PROJECT.apigee.internal）另指向 PSC，探针传 --tls-name 实际名，HTTP Host 和令牌目标仍用 HOST。用 openssl s_client 的 -servername、-verify_hostname、-CAfile 和 -verify_return_error 复核。证书不匹配就停，禁止跳过校验。
- 按 install.md 发布后检查 gemini-native-gateway 和 gemini-gateway 的 TargetServer、绑定身份和共享流程。原生入口为 /gemini-native/v1/projects/PROJECT/locations/global/publishers/google/models/MODEL:generateContent，聊天入口为 /gemini/v1/chat/completions，聊天模型写 google/MODEL。仅支持模板放行的文本和生成参数，原生每轮显式传 role，最多 16 条。带调用者的 Google ID 令牌。实际回源账号为 runtime。
- 按 verify.md 在私网探针验证。切流获准后，检查组和继承权限，再移除业务用户和工作负载的模型预测权限，限制模拟或绑定 runtime 的权限和修改代理的能力。不得直接删除整个项目 IAM 绑定。确认同一身份直连被 IAM 拒绝。只限制新建服务账号不能阻止绕过。

[Google ID 令牌](https://docs.cloud.google.com/docs/authentication/get-id-token) · [Apigee VerifyJWT](https://docs.cloud.google.com/apigee/docs/api-platform/reference/policies/verify-jwt-policy)
