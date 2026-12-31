# Datakeel 文档中心

[English](README.md) · [仓库首页](../README.zh.md) · [接口参考](API_REFERENCE.zh.md)

## 先选一条航道

Datakeel 将**可核验数据与受控动作平面**放在同一工作台。侧栏默认用**聚焦视图**展示 11 个核心模块，**全部模块**展开高级工具。聚焦视图始终保留当前高级模块的入口，从对象档案或深链接进入也不迷路。`⌘K / Ctrl+K` 查找任意对象或模块，`⌘J / Ctrl+J` 打开页面感知 Copilot。

| 航道 | 第一项任务 | 指南 |
| --- | --- | --- |
| **数据质检与交付** | 审证据、查质量，交付可核验的版本 | [5 分钟交付案例](DATASET_DELIVERY.zh.md) · [训练集](TRAINING.zh.md) |
| **指标与知识图谱** | 解释一个指标，或核对图谱断言的来源 | [问数](ASK.zh.md) · [知识图谱](KG.md) |
| **智能体与评测运维** | 规划任务、签批动作、查轨迹并对比评测 | [智能体](AGENT.md) · [工作流](WORKFLOWS.md) · [评测](EVALUATION.md) |

## v0.30.0 · 复验供应方重新交付的数据

用 `audit --baseline` 区分仍在、新增和不再出现的问题。`recheck-case` 把退回单和内部记录分开，`recheck-summary` 汇总多轮结果并标出复核意见冲突。

[用样例走完两轮复验](RECHECK_RECEIVER.zh.md) · [下载 GitHub Release](https://github.com/chaw1/datakeel/releases/tag/v0.30.0)

## 其他能力

- **官方 GitHub Action 与零依赖 FiftyOne / HF `imagefolder` 审计：** 在 CI 一行接入 `uses: chaw1/datakeel@v0.30.0` 运行离线 `audit` 与 Ed25519 `reconcile` 门禁并自动更新 PR 评论，新增零依赖 `--format fiftyone` 与 `--format hf-imagefolder`、多架构 GHCR 容器镜像与公开 CV/LeRobot 复现报告。 [GitHub Action](GITHUB_ACTION.zh.md) · [公开数据集实测](PUBLIC_AUDIT_BENCHMARK.zh.md) · [GHCR 与在线演示](LIVE_DEMO.zh.md)

- **MCP 2.0 与受保护证据网关：** `streamable-http`、`--profile` 范围、`find_evidence_refs`（`resource_link`）、`get_trace_tree`、领域资源、治理 Prompts 与可选逐用户 RS256 JWT / RFC 9728 授权；动作工具只准备计划，人工在 MCP 之外签批并执行。 [MCP 指南](MCP.md) · [受保护 MCP](MCP_PROTECTED_EVIDENCE.md)
- **本机与 CI 一键离线审计：** Ollama 兼容回环模型无需 API Key。`uvx datakeel audit ./my-dataset --fail-on-leakage --fail-under 80` 支持普通目录、Parquet 与 LeRobot v2.1/v3.0 多相机分集泄漏检查，并支持 `datakeel corpus-shift` 分层语料代际漂移审计，门禁不通过返回非零。 [本机模型](AGENT.md#local-openai-compatible-models) · [LeRobot 审计](EPISODE_AUDIT.md) · [语料漂移](CORPUS_SHIFT.md)
- **离线 Ed25519 DSSE 取证验签：** 离线签发 in-toto Statement v1 / DSSE 发布证明包，使用流式 `datakeel reconcile --attestation` 独立核验负载与签名，并产出 EU AI Act Article 53 公开透明摘要草案。 [发布取证验签](RELEASE_EVIDENCE.md)
- **Agent Ops、Flow-Security 与研究工作台：** 调用轨迹页聚合 OTLP 执行树、Flow-Security 能力拦截策略、Conformal 路由校准、DeCoLe 标签怀疑度排序、SQLWitness 指标反例验证与 Eval Diff；配合 `eval-intents`、`agent export-golden`、HITL 拒绝重规划、页面感知 Copilot 与 `$DATAKEEL_HOME/{agents,workflows}/*.yaml` 声明式覆盖。 [评测闭环](EVALUATION.md) · [Flow-Security](FLOW_SECURITY.md)

## 从这里开始

- **试用工作台。** 启动离线演示，查看样本证据，再跟随一项改动完成审阅和签批。 [快速上手](../README.zh.md#快速上手) · [演示导览](DEMO.md) · [实拍照片来源](DEMO_PHOTOS.md)
- **5 分钟检查图片训练集/测试集重复并离线验包。** 下载 3 张图样例，本地查出跨划分重复图、排除生成 2 张图修正版，并用 `datakeel reconcile` 离线核验交付包。 [5 分钟可验证案例](DATASET_DELIVERY.zh.md)
- **使用业务数据。** 导入工程元数据，查询已登记的指标，再追溯到来源字段。 [元数据导入](METADATA_IMPORTS.md) · [问数](ASK.zh.md)
- **部署共享实例。** 配置身份认证代理，选择数据库和对象存储。 [部署指南](DEPLOYMENT.zh.md) · [数据库维护](DATABASE_MAINTENANCE.md)

## 多模态证据、媒体质量与知识图谱

| 文档 | 说明 | 语言 |
| --- | --- | --- |
| [图片与点云质量](MEDIA_QUALITY.md) | 五项图片可用性评分、PLY/PCD 清洗与降采样、离群点过滤及俯视预览 | EN / ZH |
| [音视频预处理](MEDIA.md) | 基于本机 `ffmpeg`/`ffprobe` 的录音录像切片、合成演示与原始时间区间血缘 | EN / ZH |
| [文本与图片知识图谱](KG.md) | 实体提及定位、跨块关系归并、图片 OCR/视觉路由、目录关联与外发签批 | EN / ZH |
| [图谱忠实源片段与 RRF 混合检索](KG_GROUNDING.md) | 服务端 NFC 坐标切片渲染、支持级别分级与有界词法+已接受边 RRF 排序 | EN / ZH |
| [证据审查查询切片](EVIDENCE_SLICES.md) | 浏览器本地命名筛选配方，支持严格校验的 JSON 导入导出 | EN / ZH |
| [受控多模态视觉证据代理](VISION_AGENT.md) | 只读 `inspect_image_samples` 看图工具、去 EXIF 缩略图复用与视觉调用计量 | EN / ZH |
| [版面文档交换与混合分块](DOCUMENT_INTERCHANGE.md) | 保留页几何/标题/表格溯源的 `layout-v1` 解析器与表头保留混合分块 | EN / ZH |
| [向量证据](VECTOR_FAKE.md) | 离线样例、受控云端向量编码、语义重复与聚类及覆盖缺口算子、只读查询 | EN |
| [离线向量评测](VECTOR_OFFLINE_EVALUATION.md) | 仅开发态使用的 FAISS 精确对照实验与冷/热/增量合成基准评测 | EN / ZH |
| [自定义算子](CUSTOM_OPERATORS.md) | 单文件 Python 算子提交、源码静态审查、SHA-256 签批与容器沙箱执行 | EN / ZH |
| [近重复 Rust 加速](RUST_ACCEL.md) | 可选 `datakeel-accel` 扩展（`DATAKEEL_ACCEL=auto\|off\|required`）加速 64 位 dHash 与训练文本指纹 | EN / ZH |

## 标注生产、训练集与发布交付

| 文档 | 说明 | 语言 |
| --- | --- | --- |
| [检查图片训练集与测试集重复并离线验包](DATASET_DELIVERY.zh.md) | 附可下载 3 张图样例的 5 分钟实操：跨划分查重、修正版本、签批发布与 `datakeel reconcile` 离线核验终端输出 | [ZH](DATASET_DELIVERY.zh.md) · [EN](DATASET_DELIVERY.md) |
| [数据生产流程](PRODUCTION.zh.md) | 标签集发布、只追加修订、小组/团队派单、审核返工与定稿到标准数据集版本 | [ZH](PRODUCTION.zh.md) · [EN](PRODUCTION.md) |
| [标注工作台](ANNOTATION_WORKBENCH.zh.md) | 快捷键标注、EXIF 摆正、模板属性表单、离线草稿与团队档项目驾驶舱 | [ZH](ANNOTATION_WORKBENCH.zh.md) · [EN](ANNOTATION_WORKBENCH.md) |
| [标注质量评估](ANNOTATION_QA.md) | 分类、二维框与文本片段标注的离线一致性指标与抽检验收 | EN / ZH |
| [局部难例选样与盲审](HARD_EXAMPLES.zh.md) | 用已确认的错例找同类局部目标，固定复核预算比较四种策略 | [ZH](HARD_EXAMPLES.zh.md) · [EN](HARD_EXAMPLES.md) |
| [预测驱动标签质量排序](LABEL_QUALITY_RANKING.md) | Self-confidence、归一化边际与 DeCoLe 风格分组去耦合置信怀疑度排序 | EN / ZH |
| [训练集切分与导出](TRAINING.zh.md) | 固定种子分层切分、精确/SimHash/dHash/组键泄漏检查，以及 COCO/YOLO/HF/JSONL 可复现导出 | [ZH](TRAINING.zh.md) · [EN](TRAINING.md) |
| [有界多模态复核批次](REVIEW_BATCHES.md) | 封顶策划复核批次、跳过桥接边审计与保留标题信息损失检查（与 split 防泄漏严格隔离） | EN / ZH |
| [大模型训练数据治理](LLM_DATA.zh.md) | SFT/指令/偏好对 JSONL 的试运行检查（结构、语言、去重、PII/密钥、评测集污染）与受控清洗 | [ZH](LLM_DATA.zh.md) · [EN](LLM_DATA.md) |
| [子文档重叠审计](SUBDOCUMENT_AUDIT.md) | 有界内存本地 SQLite 子文档重复审计（`training-subdocument-audit`）与来源片段见证 | EN / ZH |
| [数据集说明书](DATASHEETS.md) | 强制逐句引用平台事实的七章说明书，支持 Markdown 与 HTML 下载 | EN / ZH |
| [数据集版本对比与交付](RELEASES.zh.md) | 版本差分、不可变发布、可复现 tar/目录交付包及 `datakeel reconcile` 离线对账 | [ZH](RELEASES.zh.md) · [EN](RELEASES.md) |
| [本地 Parquet 审计](PARQUET_AUDIT.md) | `datakeel audit --format parquet` 投影分批读取、硬限校验与按需 PyArrow 导入 | EN / ZH |
| [LeRobot 分集区间与多相机时钟审计](EPISODE_AUDIT.md) | LeRobot v2.1/v3.0 跨集区间泄漏、共享 MP4 相邻防误报与多相机时钟核验（`episode-witness-v1`） | EN / ZH |
| [分层语料代际漂移审计](CORPUS_SHIFT.md) | 离线 `datakeel corpus-shift` 全局/分源 JSD、有效类别数与消失少数类见证审计 | EN / ZH |
| [离线发布取证验签与透明摘要草案](RELEASE_EVIDENCE.md) | Ed25519 DSSE / in-toto v1 离线签发、流式 `reconcile --attestation` 验签与 EU AI Act Article 53 摘要草案 | EN / ZH |
| [GitHub Action CI 门禁](GITHUB_ACTION.zh.md) | 根目录组合式 `action.yml`，支持 CV、FiftyOne、HF `imagefolder`、Parquet、LeRobot 审计与 Ed25519 交付验签，并自动输出 PR 摘要评论 | [ZH](GITHUB_ACTION.zh.md) · [EN](GITHUB_ACTION.md) |
| [重交复验](RECHECK.zh.md) | `datakeel audit --baseline` 按内容把重交批次与上一份回执比对：仍在、这次不再出现、新出现或无法比较。`datakeel recheck-case` 把一次比对留成给供应方的退回单、内部复核清单和人工判断从未知开始的案例记录。`datakeel recheck-summary` 按数据集、版本和问题合并已复核的案例，机器观测、人工记录和无法比较的修订对分开计 | [ZH](RECHECK.zh.md) · [EN](RECHECK.md) |
| [接收方第一次复验](RECHECK_RECEIVER.zh.md) | 用虚构样例走完两轮重交：哪个文件能发出团队、为什么退出码 `0` 不是验收、如何记录判断和原因、如何接着留下的回执比、如何把汇总的未完项追回到文件和行号 | [ZH](RECHECK_RECEIVER.zh.md) · [EN](RECHECK_RECEIVER.md) |
| [公开数据集可复现审计实测](PUBLIC_AUDIT_BENCHMARK.zh.md) | `lerobot/pusht`（v3.0 共享 MP4 边界）与 `AI-Lab-Makerere/beans`（1,295 图双格式一致性与重编码 JPEG dHash 捕获）完整复现报告 | [ZH](PUBLIC_AUDIT_BENCHMARK.zh.md) · [EN](PUBLIC_AUDIT_BENCHMARK.md) |
| [版本差异与双轨证据时间轴审阅](VERSION_EVIDENCE_REVIEW.md) | 窗口化 `episode-witness-v1` 双轨时间轴审阅、原行焦点返回与安全签批导航 | EN / ZH |

## 企业目录、可追溯问数与数据治理

| 文档 | 说明 | 语言 |
| --- | --- | --- |
| [问数图表与多轮追问](ASK.zh.md) | 确定性图表选择、多轮追问解析、双语时间窗识别与拒答护栏 | [ZH](ASK.zh.md) · [EN](ASK.md) |
| [外部工程元数据导入](METADATA_IMPORTS.md) | 本地 dbt 产物、Airflow REST v1、鉴权 OpenLineage RunEvent 导入与指标草稿确认 | [ZH](METADATA_IMPORTS.md) · [EN](METADATA_IMPORTS.en.md) |
| [dbt 语义兼容性诊断](DBT_COMPATIBILITY.md) | 15 个稳定原因码与有界修复建议，解释不可执行 dbt 指标草稿 | EN / ZH |
| [SQL 指标语义验证](METRIC_VERIFICATION.md) | 离线 `metric-verify` 最小化反例见证、独立参考求值器与跨修订交叉检查 | EN / ZH |
| [数据标准与落标检查](STANDARDS.md) | 可移植字段标准、双语码表、规则映射建议与落标覆盖率 | EN / ZH |
| [数据质量规则](QUALITY_RULES.md) | SQLite/PostgreSQL 表契约监控、worker 定时巡检、问题单指派与签名告警 | EN / ZH |
| [数据资产上架与使用](DATA_ASSETS.md) | 公开/内部/需申请/受限分级、授权申请签批，以及查询/导出/下载独立作用域 | [ZH](DATA_ASSETS.md) · [EN](DATA_ASSETS.en.md) |
| [表格与时序剖析](TIMESERIES.md) | 本地 CSV/TSV 剖析、确定性异常规则与受控目录剖析 | EN / ZH |

## 受控动作、智能体、工作流与权限

| 文档 | 说明 | 语言 |
| --- | --- | --- |
| [MCP 2.0 网关](MCP.md) | Streamable HTTP、profile、领域资源、治理 Prompts 与只读状态回查 | EN / ZH |
| [官方 Agent Skill 与插件包](AGENT_SKILL.zh.md) | 自包含 `skills/datakeel`（`npx skills add chaw1/datakeel`）、插件清单、CLI 对齐参考与触发/行为评测语料 | [ZH](AGENT_SKILL.zh.md) · [EN](AGENT_SKILL.md) |
| [MCP 证据索引与引用读取](MCP_EVIDENCE_REFS.md) | 紧凑 `find_evidence_refs` 卡片、`resource_link` 块与版本钉死权限资源读取 | EN / ZH |
| [MCP 受保护外部令牌授权](MCP_PROTECTED_EVIDENCE.md) | 逐请求 RS256 JWT 验签、RFC 9728 元数据与受保护只读证据 Streamable HTTP 网关 | EN / ZH |
| [评测闭环](EVALUATION.md) | eval-intents、会话转 Golden 草稿、多模型切片与历史对比 | EN / ZH |
| [OTLP 层级执行树导出](TRACE_EXPORT_TREE.md) | 脱敏 run → specialist → tool/model OTLP 执行树与 1:1 模型计费保真 | EN / ZH |
| [路由校准与 Conformal 级联](ROUTING_CALIBRATION.md) | 离线 PAVA 保序不确定性校准与有限样本单解 Conformal 级联弃权路由 | EN / ZH |
| [流安全与有限任务能力域](FLOW_SECURITY.md) | 有限任务能力代数、fail-closed 单调收紧拦截与工作流溯源绑定 | EN / ZH |
| [上下文约束保留与蜕变测试](CONTEXT_RETENTION.md) | 类型化约束保留投影与多轮压缩确定性蜕变防回归套件 | EN / ZH |
| [记忆冲突否决与分段衰减](MEMORY_RETENTION.md) | 确定性冲突否决合并守卫与 3/14/60 天分段留存衰减策略 | EN / ZH |
| [受控动作结果](ACTIONS.md) | 冻结计划摘要、有效期、可逆性标识、一次性审批以及恢复暂停的 Agent 断点 | EN / ZH |
| [确定性工作流](WORKFLOWS.md) | YAML 工作流合同、CLI/HTTP/SSE 执行、意图路由校验与审批暂停恢复 | EN / ZH |
| [委派与记忆](AGENT.md) | 嵌套只读子 Agent、不可信工具信封、canary 泄漏拦截、跨会话记忆与持久预算 | EN / ZH |
| [一句话做事（试用）](ONE_SENTENCE.zh.md) | 自然语言多步动作链规划、缺参追问与确认前零改动保证 | [ZH](ONE_SENTENCE.zh.md) · [EN](ONE_SENTENCE.md) |
| [身份与 HTTP 访问](IDENTITY_ACCESS.zh.md) | 操作人登记、角色绑定、动作权限解析与零用户本地模式 | [ZH](IDENTITY_ACCESS.zh.md) · [EN](IDENTITY_ACCESS.md) |
| [动作声明内核](ACTION_DECLARATIONS.md) | 封闭式动作声明模型、`action_store` 事务生命周期、`k1.v1` 内部 IR 与独立授权数据 | ZH |

## API、架构、部署与运维

| 文档 | 说明 | 语言 |
| --- | --- | --- |
| [HTTP API 与流水线参考](API_REFERENCE.zh.md) | 接口、任务分片、ObjectSet 1.1、质量权重、指标合同与 Trace 导出 | [ZH](API_REFERENCE.zh.md) · [EN](API_REFERENCE.md) |
| [架构决策](ARCHITECTURE.md) | 模块化单体、`api`/`worker` 双进程、SQLite/PostgreSQL 事实源、S3/本地存储与分层依赖 | ZH |
| [持久化 Schema 组合](PERSISTENCE_SCHEMA.md) | Schema 基线归属、SQLite 版本化升级与 PostgreSQL 迁移对齐 | EN |
| [小团队部署指南](DEPLOYMENT.zh.md) | 回环服务配合 Caddy / nginx + oauth2-proxy 认证代理、Compose 编排与六项安全验收清单 | [ZH](DEPLOYMENT.zh.md) · [EN](DEPLOYMENT.md) |
| [GHCR 容器分发与只读在线演示](LIVE_DEMO.zh.md) | `linux/amd64` + `linux/arm64` 多架构 GHCR 镜像发布工作流与零 API Key 只读演示部署模板（`compose.demo.yaml`） | [ZH](LIVE_DEMO.zh.md) · [EN](LIVE_DEMO.md) |
| [SQLite 数据库维护](DATABASE_MAINTENANCE.md) | `db status`/`db upgrade` 显式升级流程、维护锁与哈希校验本地恢复包 | EN |
| [容量与规模压测](CAPACITY.md) | 可复现 S/M/L 规模负载、双栈基准测量结果与团队档 B8 抢单复测证据 | EN / ZH |

## 工程规范、评测验证与社区协作

| 文档 | 说明 | 语言 |
| --- | --- | --- |
| [代码规范与工具门禁](CODE_STANDARDS.md) | 格式化、Ruff ALL、严格 Pyright、`import-linter`、文件与函数规模上限、覆盖率及许可策略 | ZH |
| [离线评测与完整门禁](VERIFICATION.zh.md) | 黄金用例、变异检查、`eval-evidence` 与 `eval-ask`、截图覆盖与 `make check` | [ZH](VERIFICATION.zh.md) · [EN](VERIFICATION.md) |
| [测试执行提速](TEST_SPEED.md) | worker 并行调度、PostgreSQL 模板克隆与 CI 分片汇总机制 | EN / ZH |
| [前端分包与加载性能](FRONTEND_PERF.md) | React 路由懒加载、Vite 分包瘦身与实测产物对比 | EN / ZH |
| [全站 Playwright E2E 自动化](E2E_TESTING.md) | 可一键复现的纯离线 10 旅程桌面/移动端真实浏览器回归套件（`scripts/run_e2e.py`） | EN / ZH |
| [离线算法 CLI 与 MCP 执行树回查](RESEARCH_CLI_MCP.md) | 零业务库 `audit-labels`/`audit-review-batches`/`chunk-document`/`calibrate-routing` 命令与 MCP 只读 `get_trace_tree` | EN / ZH |
| [公开仓库导出](PUBLIC_EXPORT.md) | 历史/快照清理导出流程、公开内容扫描规则与全新克隆校验 | EN / ZH |
| [界面设计「校样 · 出处档案」](design/UI-DIRECTION-B.md) | 校样工作台与三套验证对比度色板的设计规范 | ZH |
| [待办清单（Backlog）](BACKLOG.md) | 已完成里程碑记录与后续工程改进项 | ZH |
| [合同说明](../contracts/README.md) | 语义层与文件格式合同、算子清单生成及漂移检查 | EN |
| [贡献指南](../CONTRIBUTING.md) · [支持与提问](../SUPPORT.md) · [安全说明](../SECURITY.md) · [更新日志](../CHANGELOG.md) | 本地开发搭建、提问渠道、私密漏洞报告与版本更新记录 | EN / ZH |
