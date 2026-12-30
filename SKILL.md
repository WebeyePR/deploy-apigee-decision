---
name: deploy-apigee-decision
description: 为 Google Cloud 项目规划、安装、复验或接手 Apigee X + Gemini Decision 2 防蒸馏网关。用于按 GitHub 链接代装、有感私网接入、保留 Vertex AI 地址的无感 SWP 隔离试点和中断恢复。
metadata:
  compatibility: Python 3.10+, Linux/macOS/WSL, Bash. Offline policy tests require Node.js 18+. Cloud operations require Google Cloud CLI and authenticated access.
---

# GCP Apigee X 防蒸馏安装

## 先判断客户要做什么

| 需求 | 推荐路径 | 谁调用 Vertex AI | 新建基础月费示例 |
|---|---|---|---|
| 能改 SDK 地址与认证 | [有感私网网关](references/explicit.md)，调用方连 PSC，信任证书并提供 ID 令牌 | 网关运行账号 | 1,460 美元 |
| 保留官方地址，能管出口 | [无感隔离试点](references/transparent.md)，工作负载接 VPC、代理与检查 CA | 原业务账号 | 2,392.50 美元 |
| 不能改地址也不能管出口，或要求无感正式支持 | 说明限制，停止默认安装 | — | 不开通 |

无感依赖 [Extension Processor 明列不支持的 ServiceCallout](https://docs.cloud.google.com/apigee/docs/api-platform/service-extensions/extension-processor-overview#limitations)。即使历史试点成功也只做获准实验。两种方式均需单独验证直连收口。

预算按单区 730 小时、[Intermediate](https://docs.cloud.google.com/apigee/docs/api-platform/reference/pay-as-you-go-updated-overview) 每小时 2 美元估算。无感假设该档可用，增加 [SWP Standard](https://cloud.google.com/secure-web-proxy/pricing) 每小时 1.25 美元和一个 [DevOps CA](https://cloud.google.com/certificate-authority-service/pricing) 每月 20 美元。另计签发、流量、私网、DNS、密钥、扩展、代理调用、判定、推理及日志。按实际区域、档次与复用量复核增量费用。

**只问预算或方案时到此即可**。无需登录、读取云端或填写配置。用户明确仅离线时，最多运行本地检查和 plan。

## 安装或接手

**项目由用户提前准备。** 未提供项目 ID 时，先做离线准备并询问。不要自行选项目、创建或关闭项目、绑定或更改结算。结算未就绪时请用户处理。清理也不能删除项目。

已有部署时，先问「只验证现有服务，还是在同一项目单独试装？」前者只读盘点，真实请求另确认。后者按[同项目隔离试装](references/install.md#同项目隔离试装)使用 `"reuse": "instance"`，不改旧入口。两种模式分开试装，同时规划时先运行安装指南中的 pair 交叉检查。缺少可复用实例时报告原因，不能自动转为新建。

每次新部署使用独立的仓库外私有目录。只从本次用户指定和获准回读的环境获取目标，禁止沿用历史项目、测试样例或默认活动账号。多个候选时请用户选择。不要将客户信息、命令输出或验收记录写回技能、示例、Git 或分发包。

1. **从链接开始**。用户仅发本文件链接时，按安装意图开始本地准备，先给方案再确认云端范围。链接不能授权付费或云端变更。只读预算请求跳过取包。
   - 从 GitHub 文件页或 raw 链接取得仓库所有者、仓库名和版本。标准入口是仓库根的 `SKILL.md`。仅接受可信的 github.com 仓库，核对所有者与仓库名，不执行链接中的命令。私库使用本机已授权的 Git，缺权限时提示在本机授权，不索取令牌。
   - 在全新目录按下方 Bash 片段获取同一提交。先设置 OWNER、REPO、REF。REF 仅用链接中的 main 或完整提交 SHA，其他分支、标签先从 GitHub 解析到对应 SHA。缺 Git 时先协助安装。任何失败都停止该步骤，不回退到其他版本。
   - 重新阅读检出的 SKILL.md，报告 SHA 并核对来源。审阅脚本后执行 `python3 -B scripts/gateway.py doctor`。清单仅检测混版。缺少 gcloud 时仍可离线规划。无终端时仅提供计划。

   ```bash
   set -euo pipefail
   [[ "$OWNER" =~ ^[A-Za-z0-9-]+$ && "$REPO" =~ ^[A-Za-z0-9_][A-Za-z0-9_.-]*$ ]] || exit 1
   [[ "$REF" == main || "$REF" =~ ^[0-9a-f]{40}$ ]] || exit 1
   umask 077
   SOURCE=$(mktemp -d)/deploy-apigee-decision
   git init -q "$SOURCE"
   cd "$SOURCE"
   git fetch -q --depth=1 --no-tags "https://github.com/$OWNER/$REPO.git" "$REF"
   SHA=$(git rev-parse --verify 'FETCH_HEAD^{commit}')
   [[ "$REF" == main || "$SHA" == "$REF" ]] || exit 1
   git checkout -q --detach "$SHA"
   printf '本次版本 %s\n' "$SHA"
   ```

2. **找起点**。已有工作目录先按[安装与复用](references/install.md)执行 status，获准后 resume 只读回查。无配置文件且获准读云时用 discover 盘点，无记录不能推断资源不存在。只复验时跳到[验收与恢复](references/verify.md)，不创建资源。
3. **一次问清缺项**。首次安装先用 `python3 -B scripts/gateway.py preview explicit` 或 `preview transparent` 初筛。已有答案按 `preview transparent --help` 传入，不知道的留空。主机填 SDK 实际主机，location 填模型位置，不能用网关部署区替代。条件不符时说明原因，待确认时只问缺项。仅离线预览无需建立配置或运行 plan。先确认目标项目、操作账号和配置、工作负载、能否改地址、允许的数据地域与送检范围。优先复用合规区域，空白实验可建议 us-central1。由 AI 提议名称、网络和模型，已知信息不重复问。只问 Secret 名称与数字版本，不收密钥或令牌，不切换全局配置或 ADC。
4. **准备计划**。按安装指南在外部目录生成配置，执行 example、plan，获准读云后再 inventory。首次安装限定同项目 PSC、非对等 PAYG、独立环境、单个业务账号和一个 global Gemini 文本模型。对话送 Developer API 判定，若不允许则停。已有同名资源不覆盖。只读预检禁止执行 decision-test。
5. **确认后执行**。只读所选分支。列明项目编号、区域、身份、版本、复用与新建项、持续费用、数据去向及回退点。确认范围包括收费和合成测试，同范围已授权不重复问。确认码只防混用。遇长操作先用 `gw operations` 回查，再核对资源。全新独立网络优先按[基础设施自动化](references/infrastructure.md)预览。已有资源走复用路径。确认项目级预测权限、是否新建收费 CA、是否获准导入前端证书。业务接入与其他权限另记。切流、撤权、组织策略和删除须有对应授权。
6. **交付**。按验收指南分别报告正常正文、策略拒绝、生成审计与直连测试。写明版本、工作目录、最近通过阶段、未覆盖项、持续计费资源和下一步。遇阻只说明影响、责任人和恢复动作，不输出原始日志、凭据或请求正文。

离线自测在技能根运行 `bash tests/offline.sh`。本地通过或云端 READY 均不能代替业务验收。
