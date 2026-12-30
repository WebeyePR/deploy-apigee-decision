# GCP Apigee X 防蒸馏部署助手

把 [SKILL.md](SKILL.md) 的 GitHub 链接发给能读仓库、操作终端的 AI。AI 会检查环境、推荐接入方式、列出费用和改动，经你确认后逐步部署并验证。无需自己下载 ZIP，也无需把密钥交给 AI。

**试装版** · 支持一个 GCP 项目、一个业务服务账号、一个 global Gemini 文本模型。已提供离线回归，独立仓库尚未完成全新项目的云端安装验收。

**请提前准备好 GCP 项目并提供项目 ID。** 安装助手不创建、关闭项目或调整结算关系。已有 Apigee 可只复验原服务，也可[复用实例隔离试装](references/install.md#同项目隔离试装)。后者会新建收费环境，须先确认。

## 怎么开始

1. 打开 [SKILL.md](SKILL.md)，复制浏览器地址。需要固定版本时，在 GitHub 文件页按 `y` 后复制。私有仓库需让 AI 的执行环境具备仓库读取权限。
2. 把链接发给 AI。也可以加一句「先给我部署计划和预算，确认后再执行」。只看方案无需登录 Google Cloud。
3. 确认项目、区域、调用程序所在环境和数据处理要求。需要登录时在自己的终端完成。不要在聊天中粘贴 API Key、服务账号 JSON 或令牌。

AI 需要 Linux、macOS 或 WSL 中的 Bash、Git、Python 3.10+。云端操作需要 gcloud 和相应权限，离线策略测试需要 Node.js 18+。只能聊天或浏览网页的 AI 可以讲解方案，不能代为执行。

也可在仓库根离线预览，无需项目、密钥或 gcloud。

```bash
python3 -B scripts/gateway.py preview explicit
python3 -B scripts/gateway.py preview transparent --location global --endpoint aiplatform.googleapis.com
```

## 选哪一种

| | 有感 · 推荐先试 | 无感 · 隔离试点 |
|---|---|---|
| 适合 | 可以修改 SDK 地址和认证 | 必须保留 Vertex AI 地址，能管理工作负载出口 |
| 调用方改动 | 接入私网、信任证书、使用网关地址和 ID 令牌 | 配置 VPC、HTTPS 代理、证书与出口限制，可能需要重新部署 |
| 向 Vertex AI 请求生成 | 网关运行账号 | 原业务账号 |
| 单区新建基础月费示例 | 1,460 美元 | 2,392.50 美元 |

按每月 730 小时估算，仅含 [Intermediate 环境](https://docs.cloud.google.com/apigee/docs/api-platform/reference/pay-as-you-go-updated-overview)，无感另含 [SWP Standard](https://cloud.google.com/secure-web-proxy/pricing) 和一个 [DevOps CA](https://cloud.google.com/certificate-authority-service/pricing)。判定、生成、代理调用、证书签发、私网和流量等另计。闲置资源也可能持续计费。

**重要限制**　Google 将 ServiceCallout 列为 [Extension Processor 不支持的策略](https://docs.cloud.google.com/apigee/docs/api-platform/service-extensions/extension-processor-overview#limitations)。无感试点通过共享流程使用它，未找到官方例外。需要正式支持时不要部署该组合。

## 怎样确认生效

- 网关将对话送到 Developer API 的 Decision 2 评分，高风险拒绝，中风险标记后放行。先确认数据处理许可。仅检查经过网关的请求，不能保证识别全部蒸馏行为。
- AI 依据 [安装指南](references/install.md) 和 [有感](references/explicit.md) 或 [无感](references/transparent.md) 分支执行。脚本负责预检、Apigee 分阶段创建与发布，全新环境可用 [Terraform 预览并创建私网、服务账号与 SWP](references/infrastructure.md)。模板包含预测角色、授权扩展和可选的检查 CA。前端证书可复用或经授权导入，业务工作负载迁移与直连限制需另行验收。
- 要求分别出示正常正文、策略拒绝、生成审计和直连限制的证据。未接入设备或仍有直连权限的账号可能绕过网关。
- 中断时保留仓库外的私有工作目录和原提交号，让 AI 按 [验收与恢复](references/verify.md) 接手。停止安装不会自动停止计费。

本地验证可在仓库根运行 `bash tests/offline.sh`，无需 Google Cloud 账号。完整检查使用 `bash tests/check.sh`，需干净的 main 分支 Git 克隆、OpenSSL 3、Terraform 1.14.3、httpx 0.28 和 google-auth[requests] 2.x。首次下载锁定的 provider 需要联网，测试不访问客户项目。
