# 单项目首次安装

以下命令由 AI 执行。控制端用 Bash，工作目录为技能根。脚本仅用标准库，探针另装依赖。变量以本轮确认值设置，不执行外部配置中的命令。全新隔离安装优先选 [Terraform](infrastructure.md)，复用客户资源时用 CLI。支持同项目、非对等互联、Google 管理密钥、独立环境及单个调用账号。共享 VPC、CMEK、数据驻留、多账号或已部署同名代理须先单独设计差异，勿迁移或重建已有组织。

## 配置与盘点

1. 执行 python3 --version、gcloud version。经允许用 gcloud config configurations list 在本机核对候选，避免粘贴完整清单。缺依赖按[官方安装](https://cloud.google.com/sdk/docs/install)适配平台，经许可安装。新建配置用 gcloud config configurations create "$CFG" --no-activate，已登录时复用已核实的配置。仅在缺登录时由本人执行 `gcloud auth login`（当前配置正是目标时）或 `gcloud auth login "$ACCOUNT" --configuration="$CFG"`（指定配置）。确认当前身份可用，禁止重写 ADC。禁用命令跟踪和 HTTP 调试。
   已获只读授权且只有项目、配置名和操作账号时，先运行 `python3 -B scripts/gateway.py discover --configuration="$CFG" --project="$P" --account="$ACCOUNT"`。它检查两种首装所需 API、组织、环境与部署，不读取密钥。现有环境不因首装依赖缺失而自动补开 API。

2. 在仓库外创建专用私有目录，设 WORK、ACCOUNT、CFG、P、R、ENV、INSTANCE、HOST、CALLER、RUNTIME。ENV 同时作新环境组和无感 SWP 名，HOST 用唯一小写私有 FQDN。无感使用独立域名，建议以 extproc 开头便于辨认。调用和运行身份均用本项目不同的自定义服务账号邮箱。首次只选一个实际开放的 gemini- 文本模型，使用 global。mode 为 explicit 或 transparent。secret 为本项目密钥名称，version 为数字字符串。配置无密钥值。

```bash
umask 077
: "${WORK:?请指定仓库外的独立工作目录}"
mkdir -p "$WORK" || exit 1
# 确认目录只允许当前用户访问，已有目录权限不符时另建
F="$WORK/config.json"
gc() { gcloud --quiet --account="${ACCOUNT:?请指定已核实的操作账号}" --configuration="$CFG" --project="$P" "$@"; }
gw() { python3 scripts/gateway.py "$1" "$F" "${@:2}"; }
test -e "$F" || (set -C && python3 -B scripts/gateway.py example > "$F")
# 用已确认字段编辑 F，核对 shell 变量与 F 一致后继续。不要把空白模板作为真实配置
gw plan
# 仅已获准访问目标项目时再单独执行 gw inventory
```

**接手已有安装**　保留原配置文件名、同版技能和整个私有工作目录。重新定义上面的 gc、gw，先执行 gw status，再执行 gw resume。前者只读本地，后者只读管理面。resume 按默认同名组约定探测，不自动创建资源。自定义组名需额外核实。若没有完整配置，先只读盘点，不要虚构 Secret 或账号。

3. inventory 只读项目、结算、API 与组织。再查项目有效组织约束、VPC、子网、路由、非重叠 CIDR、DNS、IAM、运行时和模型可用区。通过 [Apigee REST](https://docs.cloud.google.com/apigee/docs/reference/apis/apigee/rest) 回读 organizations/P 下 instances、environments、envgroups、两类 attachments、deployments、共享流程和代理。[部署列表](https://docs.cloud.google.com/apigee/docs/reference/apis/apigee/rest/v1/organizations.environments.deployments/list)必须分别查询默认代理和 sharedFlows=true。配置名与项目 ID 可不同。脚本在配置旁自动创建 .progress.json 和本机进程锁，仅覆盖合成测试和脚本内 Apigee 写入。不同机器或目录无法互锁。另为 IAM、网络、证书、工作负载维护台账。台账只记项目编号、提交、资源名、原版本、操作 ID、结果及时间。绝不保存令牌、KVM 值或原始请求。403、无法认证和请求超时均停止排查。已有同名部署只复验或出升级计划。

## 同项目隔离试装

适用于用户指定的既有项目，有感、无感各用一份新配置。仅复验旧服务时跳过本节，按[验收指南](verify.md)执行。禁止创建或关闭 GCP 项目、变更结算关系。

1. 获准后运行 discover。让用户确认复用的非对等 PAYG 组织和同区 ACTIVE 实例，核对 [PSC 服务附件](https://docs.cloud.google.com/apigee/docs/reference/apis/apigee/rest/v1/organizations.instances)、允许接入的项目与剩余容量。[PAYG 每组织最多 5 个 Intermediate 环境](https://docs.cloud.google.com/apigee/docs/api-platform/reference/limits)，按组织计数，两个模式同时保留需两个空位。共用实例仍共享容量和故障风险，不能当成全新项目验收。
2. 在空白配置中增加 `"reuse": "instance"`，instance 填已确认的实例名。每次选择全新 environment、[独立组域名](https://docs.cloud.google.com/apigee/docs/api-platform/fundamentals/environments-overview#hostnames)、调用和运行账号、VPC、地址段、PSC、DNS、工作目录和 Terraform 状态。无感另配代理域名及证书。旧 CA 池仅在确认签发权限与信任范围后复用。不要变更旧账号、策略或业务流量。
3. `gw plan` 应省略 org、instance，所有代理和共享流程自动加环境名前缀。后文的代理和共享流程名以计划为准，SWP 导入文件和 Terraform 会同步引用。路径和环境级 KVM 名不变。`gw inventory` 检查组织、实例、环境、组、域名及代理重名。缺 API、权限不足或冲突时先停下。网络、账号、配额与证书另查。环境已建后用原目录 resume，不重跑首装盘点。
4. 同时规划两种模式时，先按[网络参数表](infrastructure.md)在两个私有目录各填 config.json 和 network.json。付费前执行 `python3 -B scripts/infra.py pair "$EXPLICIT_WORK" "$TRANSPARENT_WORK"`。检查同一实例、附件、独立环境、域名、账号及网段。失败先修正，两套计划串行实施。单模式跳过此步。
5. 分列已有成本、新增小时费和请求预算。确认合成送检、收费时长、可新增资源和清理范围后，先做 decision-test，再从 environment 开始逐步执行下表。仍须新增实例附件和组附件。仅使用独立测试调用方。前后对比旧部署的修订、附件和路由。
6. 清理先核对本次台账，单独获准后按依赖逆序撤销新增项，包括本次附件。保留项目、组织、实例、原有资源和共用授权。无法证明归属时停下。最后回读残留与计费项。

## 批准后创建

- 由有相应权限的操作者按 inventory 缺项执行 gc services enable，按需另启用 serviceusage、cloudresourcemanager、run、logging、构建和镜像 API。确认结算。按[官方非对等 PAYG 开通步骤](https://docs.cloud.google.com/apigee/docs/api-platform/get-started/install-cli-non-peered-paygo)核对区域、服务代理及配额，执行 gc beta services identity create --service=apigee.googleapis.com。若要求 CMEK 或分析区不同，停止使用 org 快捷步骤，按官方流程单独创建。操作账号须有相应的 Apigee 资源管理、网络和服务账号部署权限，不授予项目 Owner。
- 使用 Terraform 时延后至实例就绪，由模板创建账号与预测角色，应用后仅检查及补齐其他必要权限。仅手动路径缺少身份时 gc iam service-accounts create 创建 caller 和 runtime。部署者仅对所需身份具备 actAs。按 [Apigee 后端认证](https://docs.cloud.google.com/apigee/docs/api-platform/security/google-auth/overview) 核对 Apigee 服务代理代表 runtime 签发令牌权限。有感仅 runtime 需要业务模型预测权限，无感仅 caller 需要。优先最小权限 aiplatform.endpoints.predict，按实际 API 增补必要权限。暂不撤原权限。
- 客户在 Secret Manager 录入仅限 Generative Language API 的有效付费凭据。授权发布者读取指定 secret，运行身份无需直接读它。批准测试后设置 CO 为 plan 返回的确认码，在创建收费环境前运行 gw decision-test --confirm "$CO/decision-test"，用两条合成数据验证五项评分及正常与拦截分界。若密钥按来源受限，在授权网络执行，不放宽密钥。密钥在发布时复制入加密 KVM，轮换后须同步更新。避免 Debug/Trace 记录正文。
- CO 为 plan 的发布确认码。它只用于避免计划混用，不代替身份授权，不能证明测试已执行。下表每个阶段单独运行 `gw 阶段 --confirm "$CO/阶段"`，例如 `gw instance --confirm "$CO/instance"`。只执行缺少项。不要循环提交。每步按下表验证实际资源，返回操作名时先执行下方只读检查。

| 阶段 | 回读要求 |
|---|---|
| org | 唯一 PAYG CLOUD 组织 ACTIVE，无 VPC peering |
| instance | 目标区 ACTIVE，取得 serviceAttachment |
| environment | INTERMEDIATE、PROXY、ACTIVE。仅无感启用 apigee-service-extension-enabled |
| group | HOST 唯一，无其他环境 |
| attach-instance | 实例附件包含 ENV |
| attach-group | 组附件只有 ENV |

### 等待长操作

执行 `gw operations` 只读查询本计划记录的 [Apigee 长操作](https://docs.cloud.google.com/apigee/docs/reference/apis/apigee/rest/v1/organizations.operations/get)。依据 [Google 操作状态定义](https://docs.cloud.google.com/apigee/docs/reference/apis/apigee/rest/v1/organizations.operations)，仅当 done 为 true 且没有 error 时继续核对资源。仅“尚未完成”可每 30 秒再查，累计 60 分钟仍未完成则暂停。失败、缺失、权限不足或记录不符时停止并核对管理审计。不要自动重发写请求。

脚本在下一次创建或发布前也会复查操作。同步返回的资源、网络和 IAM 变更须另查。换版本会改变确认码，未完任务请用原提交和原工作目录恢复。

## 私网与发布

**二选一**。全新独立环境按 [Terraform 流程](infrastructure.md) 配置，完成后直接继续 gw check。以下仅适用于手动路径。

优先新建隔离的 custom VPC 和普通 IPv4 子网，检查实例接受 PSC 消费项目。设置 NET、SUB、PSC、ATTACH、ZONE。仅在不存在时运行，ATTACH 从实例回读。
```bash
gc compute addresses create "$PSC" --region="$R" --subnet="$SUB"
gc compute forwarding-rules create "$PSC" --region="$R" --network="$NET" --subnet="$SUB" --address="$PSC" --target-service-attachment="$ATTACH" --disable-automate-dns-zone
gc compute forwarding-rules describe "$PSC" --region="$R" --format='value(pscConnectionStatus,IPAddress)'
```
必须 ACCEPTED。确认无重叠区域后用 gc dns managed-zones create 创建只绑定 NET 的私有区，用 gc dns record-sets create 写入 HOST 的 A 记录指向 PSC IP。验证 DNS、TCP 443 和证书，详见分支。

执行 gw check。核对台账中同一计划的合成测试成功、组织内无同名资源、环境无流量后运行 `gw publish --confirm "$CO"`。自动从 Secret Manager 读取指定版本，创建 decisions-runtime 和 gemini-routing，启用判定，配置一个模型。有感创建 TLS TargetServer vertex-ai-global。先导入部署共享流程 gemini-decision2-shared，再按模式部署代理，逐版等 READY。任何部分完成或同名冲突均停止。部署日志只保留非敏感状态。继续对应分支及验收，不要公开入口。
