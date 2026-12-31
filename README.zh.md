<p align="center"><img src="web/public/favicon.svg" width="56" height="56" alt="" /></p>
<h1 align="center">Datakeel</h1>
<p align="center"><strong>可核验数据与受控动作平面</strong></p>
<p align="center">本地优先，在同一工作台交付可核验数据集、追溯业务指标，并通过冻结计划、人工签批与持续评测管理智能体。</p>

<p align="center">
  <a href="https://pypi.org/project/datakeel/"><img alt="PyPI" src="https://img.shields.io/pypi/v/datakeel?color=2459a8" /></a>
  <a href="https://datakeel.jiawis.com/zh/"><img alt="官网与文档" src="https://img.shields.io/badge/docs-datakeel.jiawis.com-2459a8" /></a>
  <a href="https://github.com/chaw1/datakeel/releases"><img alt="发布版本" src="https://img.shields.io/github/v/release/chaw1/datakeel?color=2459a8" /></a>
  <a href="https://github.com/chaw1/datakeel/actions/workflows/ci.yml"><img alt="质量门禁" src="https://github.com/chaw1/datakeel/actions/workflows/ci.yml/badge.svg" /></a>
  <a href="pyproject.toml"><img alt="Python 3.12+" src="https://img.shields.io/badge/Python-3.12%2B-2459a8" /></a>
  <a href="LICENSE"><img alt="Apache-2.0 许可" src="https://img.shields.io/badge/license-Apache--2.0-536a1c" /></a>
</p>

<p align="center">
  <a href="README.md">English</a> ·
  <a href="https://datakeel.jiawis.com/zh/">官网与文档</a> ·
  <a href="#快速上手">快速上手</a> ·
  <a href="docs/DATASET_DELIVERY.zh.md">5 分钟图片查重与离线验包</a> ·
  <a href="docs/DEMO.md">演示导览</a> ·
  <a href="docs/README.zh.md">文档中心</a> ·
  <a href="CHANGELOG.md">更新日志</a>
</p>

![在街景实拍中查找漏标行人，查看零售额和人工签批单](docs/images/demo-walkthrough-zh.gif)

*18 秒实机导览。从[待复核的街景](docs/images/ui-evidence-zh.png)中找出漏标行人，再查询上季度零售额、查看人工签批单。[照片来源](docs/DEMO_PHOTOS.md)*

想亲手试试？用 5 分钟[找出训练集和测试集中重复的叉车照片，再离线验收修正后的交付包](docs/DATASET_DELIVERY.zh.md)。

供应方重新交付后，上次的重复样本修好了吗？在 v0.30.0 源码目录运行下方命令，比对两版数据，生成给供应方的退回单和内部复核清单。

```bash
uv run datakeel recheck-case docs/samples/recheck-batch-2.jsonl --before docs/samples/recheck-batch-1.jsonl --out recheck-case --lang zh
```

两版虚构样例都报两个泄漏对，退回单却能看出一处仍在、一处新出现、一处这次不再出现。对外只发 `recheck-case/return-note.md`；人工判断在你记录之前都以 `unknown` 留在 `case.json` 中，退出码 `0` 只表示已比对、不表示已验收。[把一次重交复盘成案例](docs/RECHECK.zh.md#把一次重交复盘成案例) · [接收方第一次复验](docs/RECHECK_RECEIVER.zh.md)

## 快速上手

安装 [uv](https://docs.astral.sh/uv/getting-started/installation/) 后，在仓库根目录运行下面的命令就能看到上图中的实拍样例。演示会在本机启动 API、worker 和 Web 界面，使用本地 SQLite 和离线演示模型。

```bash
uv sync --locked && uv run datakeel demo
# Web 界面：http://127.0.0.1:8765
# API 文档：http://127.0.0.1:8765/api/docs
# Ctrl+C 同时停止 API 和 worker。
```

在「证据」页点击「查找行人标注缺口」，打开 `val/quebec-winter/image.jpg`。三辆车都有框，看看左侧的行人是不是漏标了。[演示导览](docs/DEMO.md)

也可以用 `uvx datakeel demo` 运行已发布版本，样例可能与当前源码不同。

<details>
<summary>用命令行运行演示、问数与导出</summary>

```bash
uv run datakeel demo --once
uv run datakeel ask '上个季度华东区零售额是多少' --reference-instant 2026-10-01T00:00:00Z
uv run datakeel ask '退货率为什么上升' --reference-instant 2026-10-01T00:00:00Z
uv run datakeel ask '上个季度营业额是多少' --reference-instant 2026-10-01T00:00:00Z
uv run datakeel export --format openlineage --output events.json
uv run datakeel export --format croissant --output croissant.json
```

8 张街景照片以不同分辨率保存为 21 个 JPEG，另有 1 个文件模拟上传中断。验证集中有 4 张照片刻意漏标行人，另有 1 张缺少整个标注文件。港口复核记录、企业指标与知识图谱均为演示数据。

</details>

## 三条航道，一个工作台

默认的**聚焦视图**展示 11 个核心模块；切换**全部模块**即可展开所有侧栏入口。打开高级页面时，聚焦视图会自动保留它的入口。`⌘K / Ctrl+K` 在两种视图下都能查找对象与模块，已有深链接继续可用。

工作台优先列出有待办的队列。点数据集名称查看档案，或进入**证据**比对样本。窄屏先展开**筛选与排序**，即可加载已保存的切片。查看样本详情时，按 `J` 和 `K` 前后切换，按 `Esc` 回到列表。准备删除计划后若更换了选择，可沿计划链接前往**审批待办**单独核对原文件。在**标注工作台**中打开样本，编辑器会接替任务列表，给画布留出空间。

| 航道 | 从这里开始 | 按需展开 |
| --- | --- | --- |
| **数据质检与交付** | 工作台、数据库、证据、数据质量 | 标注、质量规则、目录、数据资产、标准、自定义算子 |
| **指标与知识图谱** | 问数、知识图谱、本体 | 从指标答案和图谱断言追溯到来源 |
| **智能体与评测运维** | 智能体、审批、工作流、调用轨迹 | 运行记录、记忆 |

## v0.30.0 · 复验供应方重新交付的数据

用 `audit --baseline` 区分仍在、新增和不再出现的问题。`recheck-case` 把退回单和内部记录分开，`recheck-summary` 汇总多轮结果并标出复核意见冲突。

[用样例走完两轮复验](docs/RECHECK_RECEIVER.zh.md) · [下载 GitHub Release](https://github.com/chaw1/datakeel/releases/tag/v0.30.0)

## 其他能力

- **官方 GitHub Action 与零依赖生态互通。** 在 PR 中一行接入 `uses: chaw1/datakeel@v0.30.0`，离线审计目录、COCO、YOLO、FiftyOne（`--format fiftyone`）、Hugging Face `imagefolder`（`--format hf-imagefolder`）、Parquet 与 LeRobot v2.1/v3.0 分集，或核验 Ed25519 交付包（`mode: reconcile`），自动输出 `GITHUB_STEP_SUMMARY` 与固定锚点 PR 评论。 [GitHub Action](docs/GITHUB_ACTION.zh.md) · [公开数据集实测](docs/PUBLIC_AUDIT_BENCHMARK.zh.md) · [GHCR 与在线演示](docs/LIVE_DEMO.zh.md)

- **MCP 2.0 与受保护证据网关。** 支持 `streamable-http`、stdio 与兼容 SSE，通过 `--profile`、`--dataset` 收窄工具范围，提供 `find_evidence_refs`（`resource_link`）、`get_trace_tree`、领域资源、治理 Prompts，以及逐用户 RS256 JWT / RFC 9728 只读授权。MCP 只准备动作计划，人工仍在 Web 或 CLI 签批并执行。 [MCP 指南](docs/MCP.md) · [受保护 MCP](docs/MCP_PROTECTED_EVIDENCE.md)
- **本机与 CI 一键离线审计。** Ollama 兼容回环端点无需 API Key；`datakeel audit` 支持普通目录、Parquet、LeRobot v2.1/v3.0 多相机分集泄漏，并支持 `datakeel corpus-shift` 分层语料代际漂移检查，门禁不通过直接返回非零退出码。 [本机模型](docs/AGENT.md#local-openai-compatible-models) · [LeRobot 审计](docs/EPISODE_AUDIT.md) · [语料漂移](docs/CORPUS_SHIFT.md)
- **离线 Ed25519 DSSE 验签与合规草案。** 离线生成 in-toto Statement v1 / DSSE 发布证明包，用流式 `datakeel reconcile --attestation` 独立核验负载与签名，并产出 EU AI Act Article 53 公开透明摘要草案。 [发布取证验签](docs/RELEASE_EVIDENCE.md)
- **智能体运维、Flow-Security 与研究工作台。** 调用轨迹页聚合 OTLP 层级执行树、缓存/词元/费用、Flow-Security 能力拦截策略、Conformal 路由校准、DeCoLe 标签怀疑度排序、SQLWitness 指标反例验证、CHyD 忠实源片段与 FadeMem 记忆衰减；配合 `eval-intents`、`agent export-golden`、HITL 拒绝重规划、页面感知 Copilot 及 `$DATAKEEL_HOME/{agents,workflows}/*.yaml` 覆盖。 [评测指南](docs/EVALUATION.md) · [Flow-Security](docs/FLOW_SECURITY.md)

```bash
# 零数据库启动自有数据（图片、COCO、YOLO、FiftyOne、HF imagefolder、Parquet 或 LeRobot）的 CI 质量与泄漏门禁。
uvx datakeel audit ./my-dataset --fail-on-leakage --fail-under 80
# 离线规划基准，无需 API Key 或真实模型。
uvx datakeel eval-intents --json
```

已在 Ollama 安装并启动 `llama3.2`、初始化 Datakeel 本地目录后：

```bash
DATAKEEL_OPENAI_BASE_URL=http://127.0.0.1:11434/v1 uv run datakeel agent chat "列出我的数据集"
```

本机推理默认按 $0 记账，不含硬件与电费，可自行配置本地价目；模型须支持所用工作流需要的对话与工具调用协议。

## 可以用它做什么

| 工作 | 可以核对的结果 | 指南 |
| --- | --- | --- |
| 图片集跨划分查重与离线验包 | 下载 3 张图样例，本地查出 train/test 精确与 dHash 重复图片，排除后生成 2 张图修正版，再用 `datakeel reconcile` 离线核验交付包。 | [5 分钟查重与离线验包案例](docs/DATASET_DELIVERY.zh.md) |
| 用 GitHub Action 拦截 PR 数据问题 | 在 CI 中一行接入 `uses: chaw1/datakeel@main`，离线审计 CV、FiftyOne、HF `imagefolder`、Parquet 或 LeRobot 数据集并核验 Ed25519 交付包。 | [GitHub Action](docs/GITHUB_ACTION.zh.md) · [公开数据集实测](docs/PUBLIC_AUDIT_BENCHMARK.zh.md) · [GHCR 与在线演示](docs/LIVE_DEMO.zh.md) |
| 审阅样本 | 从候选问题跳到图片、描述、标注或来源事件。证据区分「有」「无」「未知」。 | [证据审阅](docs/DEMO.md#2-审一个样本再生成版本约-2-分钟) |
| 准备训练数据 | 比较不可变版本、检查切分泄漏，并按任务需要导出 COCO、YOLO、Hugging Face 或 JSONL。 | [训练集](docs/TRAINING.zh.md) |
| 发布与交付 | 签批已冻结的发布计划，下载可复现的交付包，用 `datakeel reconcile` 核对清单。 | [数据集发布](docs/RELEASES.zh.md) |
| 解释一个业务数字 | 核对指标定义版本、来源字段、带参数 SQL 与时间窗口，按维度继续追问或查看血缘。 | [问数](docs/ASK.zh.md) |
| 审阅智能体建议 | 核对受影响对象、外发范围与费用，由人在 Web 或 CLI 签批和执行。 | [受控动作](docs/ACTIONS.md) · [MCP](#mcp-与模型) |

中英文界面提供样本校样快捷键，并可用 `⌘K / Ctrl+K` 查找对象、用 `⌘J / Ctrl+J` 打开带当前对象上下文的副驾。副驾首次创建会话时，如果关闭面板或切换上下文，尚未发出的文字会留在当前标签页。再次发送前请核对上下文，刷新页面会清空草稿。 [界面设计](docs/design/UI-DIRECTION-B.md)

标注生产、音视频处理、大模型数据检查、知识图谱和目录导入的专题指南收录在 [文档中心](docs/README.zh.md) 与 [在线文档站](https://datakeel.jiawis.com/zh/docs/)。

## 定位边界与常见对比

Datakeel 不替代数仓或模型训练框架，而是把平时分散在多套工具里的三件事放进同一条可审计工作流：

| 维度 | Datakeel | 常见单点工具组合 |
| --- | --- | --- |
| 部署与起步 | 本地优先，SQLite + 回环 Web 界面两条命令启动；团队可切换 PostgreSQL + S3。 | 数据目录常需多组件集群，视觉质检与标注常依赖云端 SaaS。 |
| 视觉校样与切分泄漏 | 三态证据（有 / 无 / 未知）、图像校样与跨划分精确 / dHash / SimHash 泄漏检查。 | 常分散在可视化工具（FiftyOne）、标注平台（Label Studio）与零散脚本之间。 |
| 可核验数据集交付 | 冻结发布计划签批、不可变 SHA-256 清单与 `datakeel reconcile` 离线对账。 | 文件版本工具（DVC）只记录哈希，不绑定人工审查结论与泄漏证明。 |
| 可追溯业务问数 | 绑定已登记指标口径、参数化 SQL 与血缘，遇歧义或越权明确追问或拒答。 | 自由生成型 Text-to-SQL 容易编造口径，缺少指标版本绑定。 |
| 智能体与 MCP 安全 | MCP 2.0 支持 stdio、Streamable HTTP 与 SSE；动作计划只准备，不可逆与外发动作须人工签批。 | 通用数据库 MCP 常直接执行写入，缺少绑定计划摘要的审批边界。 |

<details>
<summary>常见问题（FAQ）</summary>

- **试用需要外部数据库或模型 API Key 吗？** 不需要。`uv run datakeel demo` 直接读取随包提供的照片，使用本地 SQLite 和离线演示模型。
- **如何排查训练集与测试集的重复泄漏？** 支持精确哈希、64 位感知哈希 dHash、文本 SimHash 与组键泄漏检查，支持在浏览器中并排对比并将核查证明写入签批清单。
- **接入 MCP 后智能体会不会误删或私自改口径？** 不会。MCP 服务不暴露任何审批或写操作执行工具，必须由人在 Web 界面或 CLI 签批冻结计划摘要后才执行。
- **小团队如何共享部署？** 可切换到 PostgreSQL 和 S3 兼容对象存储，配合 Caddy 或 nginx + oauth2-proxy 反向代理运行，详见 [部署指南](docs/DEPLOYMENT.zh.md)。

</details>

## 架构

![Datakeel 架构图展示 API、worker、领域契约和存储层](docs/images/architecture-overview.svg)

Datakeel 运行 API 与带租约保护的 worker，使用 SQLite 或 PostgreSQL 记录事实，用本地或 S3 兼容存储保存对象。文件版本冻结 SHA-256 清单，血缘可从只追加事件重建，对外发或不可逆的动作由人签批确切的计划。 [架构决策](docs/ARCHITECTURE.md) · [持久化 Schema](docs/PERSISTENCE_SCHEMA.md) · [接口参考](docs/API_REFERENCE.zh.md)

## MCP 与模型

支持通过 **Agent Skill**（`npx skills add chaw1/datakeel`）或 Claude Code 插件（`/plugin install datakeel --marketplace chaw1/datakeel`）一键安装到主流编码智能体，自动加载离线 `uvx datakeel` 审计命令与人工签批红线。 [Agent Skill 指南](docs/AGENT_SKILL.zh.md)

用 `datakeel context DATASET_ID --lang zh` 或 `datakeel://datasets/{dataset_id}/context` 查看[数据集交接单](docs/MCP.md)。试试 `datakeel demo --once` 返回的 `annotation_quality.dataset_id`。港口样例返工后修正了 19 个疑点，当前批次仍需独立抽检。脚本可用 `--json` 读取同一份证据。

接着运行 `datakeel precedents annotation DATASET_ID --code invalid_span --lang zh`，查看哪条旧样本出现过同类问题、改了什么、抽检依据在哪。复核模型草稿时，用 `datakeel precedents production PROJECT_ID TASK_ID --lang zh` 对照[经独立审核的人工修改和原样通过的样本](docs/PRODUCTION.zh.md)。两项查询都不会改动当前标注。

MCP 2.0 网关提供可审计查询和动作计划准备，可通过本机 stdio、回环 Streamable HTTP（`/mcp`）或兼容 SSE 接入。将 `DATAKEEL_HOME` 设置为 Web 界面使用的目录，即可查看同一批数据。 [受控动作](docs/ACTIONS.md)

<details>
<summary>MCP 客户端配置示例</summary>

为 Claude Desktop（`claude_desktop_config.json`）或 Cursor（`.cursor/mcp.json`）配置本地 stdio 时，请替换相应的绝对路径：

```json
{
  "mcpServers": {
    "datakeel": {
      "command": "/absolute/path/to/uv",
      "args": [
        "--directory",
        "/absolute/path/to/datakeel",
        "run",
        "datakeel",
        "mcp"
      ],
      "env": {
        "DATAKEEL_HOME": "/absolute/path/to/datakeel/.datakeel"
      }
    }
  }
}
```

推荐使用回环网关：`uv run datakeel mcp --transport streamable-http --profile delivery`，客户端连接 `http://127.0.0.1:8766/mcp`。领域资源、治理 Prompts 和只读计划/工作流状态回查共用所选 profile。 [MCP 指南](docs/MCP.md)

如需兼容原有回环 SSE 服务，运行 `uv run datakeel mcp --transport sse --host 127.0.0.1 --port 8766`：

```json
{
  "mcpServers": {
    "datakeel": {
      "url": "http://127.0.0.1:8766/sse"
    }
  }
}
```

</details>

接入真实模型可在仓库外配置 `DATAKEEL_OPENAI_API_KEY` 或 `DATAKEEL_ANTHROPIC_API_KEY`，也可设置对应的 `DATAKEEL_OPENAI_BASE_URL` 或 `DATAKEEL_ANTHROPIC_BASE_URL`。内置 OpenAI 兼容路由与单价表已覆盖 OpenAI、**xAI Grok（`https://api.x.ai/v1`，`grok-4.3` / `grok-4.6` / `grok-4.7`）**、DeepSeek、百炼与本地回环模型；自定义模型须登记在 [价目表](contracts/model-prices.yaml)。

<details>
<summary>接入 xAI Grok API（OpenAI 兼容，支持文本与视觉证据审计）</summary>

```bash
export DATAKEEL_OPENAI_API_KEY="$XAI_API_KEY"
export DATAKEEL_OPENAI_BASE_URL="https://api.x.ai/v1"
# 可选：启用 grok-4.3 -> grok-4.7 分档路由与同服务商备用链
export DATAKEEL_MODEL_ROUTING_FILE="contracts/routing/models-tiered.example.yaml"
uv run datakeel serve
```

</details>

用 `uv run datakeel export-traces [--conversation-id <id>]` 将脱敏 OTLP/HTTP span 导出至采集器、Phoenix 或 Langfuse。 [Trace 导出参考](docs/API_REFERENCE.zh.md#opentelemetry-模型-trace-导出)

## 部署与贡献

GitHub Releases 提供 wheel、带哈希的依赖清单、许可说明和 SHA-256 校验文件。小团队共享部署可参考身份认证代理和 PostgreSQL 方案。 [发行文件](https://github.com/chaw1/datakeel/releases) · [部署指南](docs/DEPLOYMENT.zh.md) · [SQLite 维护](docs/DATABASE_MAINTENANCE.md)

<details>
<summary>分别启动进程或构建本地产物</summary>

```bash
uv run datakeel db upgrade
uv run datakeel api --port 8765
# 第二个终端使用相同数据库和对象存储配置。
uv run datakeel worker
```

源码构建使用 Python 3.12、uv、Node.js 22 和 Rust 1.96。下面的命令构建本地产物。

```bash
make build-wheel
make build-image
docker run --rm -p 127.0.0.1:8765:8765 -v datakeel-data:/data datakeel:local
```

完成本地镜像构建后，可以用 Compose 在回环地址运行 API、worker、迁移任务和 PostgreSQL。

```bash
docker compose up -d
docker compose run --rm api demo --once
```

</details>

<details>
<summary>运行仓库质量门禁</summary>

```bash
uv sync --locked
(cd web && npm ci)
uv run pre-commit install
make check
uv run python scripts/check_readme.py
bash scripts/ci-check.sh
```

CI 在 SQLite 与 PostgreSQL 上执行门禁、测试及变异检查。测试输入与门禁条件见 [评测与验证](docs/VERIFICATION.zh.md) 和 [代码规范](docs/CODE_STANDARDS.md)。

</details>

[贡献指南](CONTRIBUTING.md) · [支持与提问](SUPPORT.md) · [私密安全报告](SECURITY.md) · [行为准则](CODE_OF_CONDUCT.md) · [引用](CITATION.cff)

Datakeel 采用 [Apache-2.0](LICENSE) 许可。依赖与内置字体许可见 [第三方声明](THIRD_PARTY_NOTICES.md) 和 [前端声明](web/public/THIRD-PARTY-LICENSES.txt)。
