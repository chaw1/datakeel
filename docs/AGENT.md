# Delegation and memory / 委派与记忆

The Agent uses the same controlled tools and human approval policy as other interfaces. The default `fake-demo` provider is local and deterministic. Try `Delegate a catalog review` / `委派目录分析` to run a real child conversation with scripted local responses.

Agent 与其他入口共用受控工具及人工签批规则。默认 `fake-demo` 完全在本机运行；输入 `委派目录分析` 可观察独立子会话和真实工具调用。

## Specialist definitions / 子 Agent 定义

Definitions live in `contracts/agents/*.yaml` and are bundled in the wheel. For example:

定义位于 `contracts/agents/*.yaml`，随 wheel 打包。例如：

```yaml
name: catalog-analyst
description: Inspect datasets, lineage, metrics and downstream impact.
max_turns: 4
tools:
  - list_datasets
  - search_files
  - get_lineage
  - list_metrics
  - explain_metric
  - impact_of
  - delegate_agent
```

Names must be unique lowercase identifiers. `description` and `tools` are required; `max_turns` defaults to 4 and accepts 1–4. Unknown fields, unknown tools, irreversible actions and duplicate names are rejected with file/field locations. `tool_search` is automatically available but exposes only the specialist's declared tools. `evidence-reviewer` may prepare reversible `decide_assertions`; `metric-manager` may prepare `update_metric` and `rollback_metric`. Approval and execution controls are never model-callable.

名字必须唯一且为小写标识符；说明和工具范围必填，轮数默认 4、范围 1–4。未知字段、未知工具、不可逆动作及重名均在加载时拒绝，并指出文件和字段。子 Agent 可用 `tool_search`，但只能发现其声明范围内的工具。证据审核可准备可逆的断言审核；指标管理可准备指标修改和回滚。模型不能自行签批或调用执行控制接口。

The main Agent discovers `delegate_agent` through `tool_search`, then calls it with `{"agent":"catalog-analyst","task":"Inspect available datasets"}`. Children have separate histories, checkpoint threads and canaries. Child model calls reserve and settle against the root conversation budget, without incrementing root turns. Replaying a completed `tool_call_id` returns the stored conclusion without new calls or charges. Nested delegation cannot widen its parent's tool scope.

主 Agent 先发现委派工具，再传入子 Agent 名和任务。子会话的历史、checkpoint 和 canary 独立，模型用量统一记入根会话预算，不增加主会话轮数。相同工具调用 ID 重放只返回缓存结论，不新增模型调用或扣费。嵌套委派的权限不能超出父级范围。

`DATAKEEL_DELEGATION_MAX_DEPTH` defaults to 2 (main is depth 0); `DATAKEEL_DELEGATION_MAX_PARALLEL` defaults to 3 requests in one model response. Execution is serial. Excess requests fail as tool results; a child budget or canary stop stops the parent response. Children never handle irreversible actions or nested approval pauses.

深度默认最多到第 2 层，主 Agent 为第 0 层；同一模型回复默认最多委派 3 项任务，始终串行。两个设置均经统一配置校验。超过限制返回工具错误；子会话预算或 canary 停止向父级传播。不可逆动作只能由主会话准备并等待人工签批。

## Prompt safety / 提示词安全

A private per-conversation sentinel follows `core_tools` in its own volatile `canary` segment. Instructions and core schemas retain the shared stable prefix. Before saving any model reply, the runtime checks text and tool parameters for the full sentinel or 16 consecutive random characters, ignoring case and whitespace. It also checks child conclusions and ancestor sentinels. A match emits the existing `stopped` event with `stop_reason=canary_leak`, suppresses the entire reply and tool execution, and writes a content-free `CANARY_LEAK` audit. The sentinel is absent from transcripts, events, checkpoint state and configuration.

每个会话的私有标记放在常驻工具之后的独立易变段，不改变共享稳定前缀。模型回复保存前检查文本、工具参数、子 Agent 结论及祖先标记；完整标记或随机部分连续 16 位泄漏即停止。停止事件只含安全原因，不保存或显示泄漏回复，也不执行其中工具。

Every tool result enters the prompt as compact JSON `["data-only", tool_name, data]`; the transcript retains its original content. Retrieved memories use the same data-only designation. These boundaries reduce instruction confusion but do not prove model obedience. Injected data can still induce reversible actions, which retain audit and rollback paths. Irreversible actions always require human approval. Canary detection is an additional output guard, not a complete injection detector.

工具结果与记忆在提示词中标为数据；工具原始结果仍留在历史中。模型仍可能受注入诱导执行可逆动作，此类动作有审计与回滚；不可逆动作必须人工签批。Canary 是输出泄漏防线，不能证明所有注入都被识别。

## Explicit memory / 显式记忆

Use the Memory page or `POST /api/agent/memories` to create a global entry (`dataset_id: null`) or a dataset entry. The Agent may discover `write_memory` with `tool_search`. Writes redact email addresses and phone numbers before persistence. There is no automatic conversation extraction. Sources link to their conversations; the page supports dataset filtering and confirmed deletion.

在「记忆」页或 API 显式添加全局/数据集条目，也可让 Agent 发现 `write_memory` 工具后写入。持久化前统一脱敏邮箱及电话，不自动从对话抽取记忆。界面显示来源会话、作用域、创建时间、当前强度与最近使用时间，支持筛选和确认删除。

| Parameter / 参数 | Behavior / 行为 |
| --- | --- |
| Tokenization / 分词 | Offline bilingual canonical phrases, then Chinese character bigrams and lowercase English words / 离线中英同义短语归一，再按中文二元组、英文小写词分词 |
| Relevance / 相关度 | BM25, k1=1.2, b=0.75; at least 2 distinct overlapping tokens and positive score / 至少两个不同词元重合且分数为正 |
| Ranking / 排序 | BM25 × current strength; last use descending, never-used last; then ID ascending / 分数降序、最近使用降序、ID 升序 |
| Selection / 取用 | Global + current dataset; top 3; at most 1200 estimated tokens including segment overhead / 全局加当前数据集，最多三条，含段开销不超过 1200 字节估算词元 |
| Strength / 强度 | New=1; `max(0.05, s0 * 2^(-elapsed_days/14))`; first actual use per user question adds 0.5, cap 3 / 初始 1，半衰期默认 14 天，每次用户提问首次实际取用加 0.5、上限 3 |
| Consolidation / 凝练 | Over 200 active entries: normalized exact duplicates, then character-bigram Jaccard ≥0.8 within one scope; keep strongest and union provenance; archive weakest excess / 同作用域合并，保留最强条目及来源并集，再归档最弱超额条目 |

Whole trailing entries are removed to fit the prompt cap; text is never cut mid-entry. No match means no `memory` segment. Selection reads current storage before each model call. Each fallback attempt re-reads current memory before reservation. A snapshot already sent to an in-flight provider cannot be recalled; later attempts omit deleted entries.

段超限时从末尾整条移除，不截断内容；没有匹配就不生成记忆段。每次调用模型前重新读取存储，每次备用尝试也重新检索；已发给进行中调用的快照无法撤回，但后续尝试不再发送已删条目。

Each memory gains strength only after its first actual provider attempt in one user question, even if that attempt fails. Multiple model calls, fallback attempts and delegated children share this limit. Every actual use still updates `last_used_at` and the current response's used memory IDs; only the first use changes `reinforced_at`. A new user message starts a new allowance. Approval resume adds no user message and remains in the original question, including after a process restart or checkpoint recovery. A budget rejection before a provider attempt does not count as use. The service exposes injectable clocks and policy defaults for deterministic tests.

每次用户提问中，每条记忆只在首次实际模型尝试后增强，即使该尝试失败也计入。多次模型调用、备用模型和委派子 Agent 共用这一限制。每次实际取用仍更新 `last_used_at` 和本次响应的取用记忆 ID；仅首次增强更新 `reinforced_at`。下一条用户消息重新允许增强；审批恢复不新增用户消息，仍属于原提问，进程重启或 checkpoint 恢复也不重置。预算在模型尝试前拒绝不算取用。服务支持注入时钟及策略参数，便于确定性验证。

Deletion hard-deletes the entry and its archived source entries recursively. Audit retains identities, not content. Future retrieval cannot reinject deleted entries. `done.used_memory_ids` contains only identities; the UI resolves current content and shows deleted entries as unavailable. Historical user messages and explicit write-tool parameters remain original conversation history; deleting memory does not rewrite that history.

删除会递归硬删条目及已归档来源，审计仅留 ID；之后的检索不会再注入该记忆。界面按 `done.used_memory_ids` 查当前内容，已删条目标为不可用。删除记忆不会改写原始历史用户消息或显式写入工具参数。

### Bilingual recall and portable memory / 中英召回与记忆迁移

Memory recall and browsing share deterministic aliases from bundled `contracts/standards/synonyms.yaml`
and semantic-layer metrics, dimensions, value aliases and glossary terms, plus core bilingual governance
terms. The longest explicit phrase wins; English matches respect word boundaries. Aliases map once to
shared canonical tokens, so repeated one-word synonyms cannot inflate overlap. Ambiguous aliases such
as 营业额 stay literal instead of conflating sales and retail revenue. Unknown text keeps literal tokens.
This is a finite offline vocabulary, not general translation; no model or vector index is involved.

记忆检索与列表搜索复用内置标准词表、语义层及治理术语，支持“指标口径 / metric definition”、
“华东区零售额 / East China retail revenue”、“跨划分泄漏 / cross-split leakage”和
“质量阈值 / quality threshold”双向匹配。优先最长短语，不递归扩写；歧义词保留原文。
词表外的文本仍按字面匹配，至少两个不同词元、前三条、1200 字节及作用域规则保持不变。

```bash
datakeel memory export --output memories.json
datakeel memory export --output global.json --scope global
datakeel memory export --output dataset.json --scope dataset --dataset-id DATASET_ID
datakeel memory import memories.json --dry-run
datakeel memory import memories.json
```

Exports contain `{"version": 1, "memories": [{"content": "...", "dataset_id": null}]}` only.
`--scope` accepts `all` (default), `global` or `dataset`; `--dataset-id` selects that exact dataset,
excluding global entries. Archived/deleted entries and private provenance are omitted. Content is
redacted again; sensitive dataset IDs fail without echoing their values. Files are replaced atomically
with private permissions. Import strictly validates the whole document and preflights destination
datasets before writing. Destination dataset IDs must already exist. Redacted, normalized content is
deduplicated per scope, including existing archives. `--dry-run` writes neither memory nor read-audit
records. Each actual entry uses the existing redacting, authorized write service and durable replay
key; an explicitly deleted imported entry cannot be restored by replaying the same import. Entries
commit individually, so a later write conflict can leave earlier successful entries; retry skips them.

导出只带脱敏正文与作用域，不带来源会话、强度或历史 ID；导入不会恢复这些历史元数据。
相同作用域按脱敏后、宽度及大小写归一的内容去重；不同数据集分别保留。
dry-run 只预览数量，实际写入沿用既有权限、脱敏和写入记录。导入文件中的数据集必须已存在。

Completed assistant messages and read-only intent answers offer **Save as memory / 存为记忆**.
The dialog lets the user edit up to 6000 characters and select global or the conversation's dataset
scope. Streaming previews cannot be captured. Nothing is written until Save; the existing
`POST /api/agent/memories` returns the redacted content shown in the confirmation. Pending requests
block duplicate submissions; retrying unchanged content reuses its key. The conversation ID supplies
provenance, and navigating elsewhere does not change an old conversation's memory scope.

完整回复和只读问答提供“存为记忆”，支持编辑、全局或当前会话数据集作用域选择及保存结果确认。
保存前不写入；界面展示服务端实际脱敏后的正文。失败保留编辑内容，重试复用幂等键。

Track 5 handoff: this section and the final validation results in the task conversation. Only the
requested fast Python/frontend checks run for this track; full `make check`, bundled Web assets,
OpenAPI/release integration and changelog updates belong to final wave integration. No schema,
runtime, Agent backend, navigation or external dependency changes are required.

Validation: `uv run pytest tests/memory tests/cli/test_agent_and_memory.py -q` passed 164 tests;
the three requested Agent capture/transcript Vitest files passed 35 tests. Ruff lint/format, strict
Pyright, size, boundaries, schema, public scan, all five import contracts, frontend typecheck,
tokens/contrast, ESLint and Prettier checks passed. Final wave integration is the next step.

## One-sentence planning / 一句话做事

Messages from the Web dialog carry page context and first go to the intent planner, which emits an `intent` event (plan, answer, clarify or refuse) instead of a free reply when it recognises a request. This is a beta feature: nothing that changes data runs before the person confirms. See [One sentence to plan](ONE_SENTENCE.md).

Web 对话的消息带页面上下文，先交给一句话规划器；认出请求时输出一个 `intent` 事件（计划、回答、追问或拒绝），不再走自由对话。这是试用功能，会改数据的动作都要人确认后才执行。详见[一句话做事](ONE_SENTENCE.zh.md)。

## HTTP and events / 接口与事件

| Endpoint / 接口 | Purpose / 用途 |
| --- | --- |
| `GET /api/agent/conversations/definitions/agents` | Validated packaged definitions / 已校验的内置定义 |
| `GET /api/agent/conversations/{id}/tree` | Child nodes, tools, tokens and model traces / 调用树、工具、用量及模型记录 |
| `GET/POST /api/agent/memories` | List/create; optional dataset filter / 列表和添加，可按数据集过滤 |
| `GET/DELETE /api/agent/memories/{id}` | Read/hard-delete / 查看和硬删 |
| `GET /api/agent/memories/audit` | Content-free deletion audit / 不含内容的删除审计 |

No SSE event type is added. Existing events gain defaulted `agent_path`, `agent_name`, `conversation_id`, `tokens` and `used_memory_ids` fields. Parent `tool_call` precedes child events; parent `tool_result` follows them. Paths such as `main/catalog-analyst#1` support collapsible nesting. Child `done` events do not finish the root response. Session lists show roots only.

SSE 类型保持不变，只增加带默认值的关联字段。父工具调用、子事件、父工具结果按序出现；路径支持折叠显示。子会话的 done 不结束主响应，会话列表只显示根会话。

## Data standard reads / 数据标准读取

Discover these read-only tools through `tool_search`; MCP exposes the same schemas and handlers. They read confirmed mappings and measured checks without returning raw source rows.

先用 `tool_search` 发现以下只读工具；MCP 复用相同 schema 与实现。返回内容来自已确认映射与实测检查，不返回原始数据行。

| Tool / 工具 | Parameters / 参数 | Question / 问题 |
| --- | --- | --- |
| `query_standard_coverage` | Optional `table_id`, `limit` (1–100) | Which table has the lowest conformance? / 哪张表落标最差？ |
| `list_standard_usage` | `standard` (code or bilingual name), `limit` (1–1000) | Which columns use the customer ID standard? / 客户编号这个标准被哪些列用了？ |

Coverage ranks tables by mapped-column compliance, then coverage and identity. A missing check, deprecated standard or truncated population cannot count as fully compliant. Standard definitions, code lists and mapping confirmations require human approval even when reversible. The Agent can prepare these plans, then pauses for approval through the existing resume protocol. See [data standards](STANDARDS.md) for contracts, scoring and examples.

表按映射合规率、覆盖率和标识排序。未检查、标准已废止或观测总体被截断时，不计为完整合规。字段标准、码表和映射确认即使可逆也必须人工签批；Agent 只能准备计划，再通过既有恢复协议等待审批。合同、打分与演示见数据标准说明。

Golden cases `41-standard-coverage` and `42-standard-usage` assert the real generated-table ranking and confirmed usage, with corresponding mutations for incorrect rankings and missing associations.

新增两个 golden 用真实生成表验证落标排名和确认映射；对应变异必须使错误排名和缺失映射变红。

## Golden extensions / Golden 扩展

The fake runtime consumes one shared serial script queue across root and child model calls. Optional `agent` labels must match the consuming Agent name (`main` for the root); a mismatch fails the golden even if `provider_error` was expected. Specify fixed tool-call IDs to keep suite digests reproducible. Example reply:

假模型的父子调用串行消费同一脚本队列；可选 `agent` 标签必须匹配实际调用方，否则 golden 失败。工具调用应填固定 ID，保证题集摘要可复现。例如：

```yaml
script:
  - agent: catalog-analyst
    tool_calls:
      - id: catalog-read-1
        name: list_datasets
        arguments: {}
  - agent: catalog-analyst
    content: Catalog review complete.
  - agent: main
    content: The specialist reviewed the catalog.
```

Each turn may set `new_conversation: true` to retain the isolated database while starting a new root conversation, or `delete_memories: true` to invoke real memory deletion after that turn. Expectations support `memory_count`, `memory_used` and `context_not_contains`. `fixture_kind: injection` builds a separate extracted caption fixture; existing evidence samples remain unchanged. Fake scripts alone may use `{{canary}}` and `{{canary_fragment}}`, expanded from the current request at execution time. These are test fixtures, never persisted secrets. Root turns exclude child calls; token totals include all calls.

每轮可设置 `new_conversation` 新建根会话并复用隔离数据库，或设置 `delete_memories` 在本轮后调用真实删除服务。新增断言可检查条目数、是否取用、上下文禁止内容。注入用独立 caption 样例，不修改既有证据数据。仅 fake 脚本支持运行时替换 canary 占位符；主轮数不含子调用，token 汇总包含全部调用。


## Agent operations and evaluation history / 运行概览与评测历史

The Traces page retains its cost and model-call views and adds operational KPIs and golden
history. `GET /api/harness/ops?conversation_id=...` summarizes all retained evidence, optionally
scoped to one conversation and its accounted children (including pre-call guard stops). Cache reads
and writes are subsets of inclusive input tokens; hit rate is reads divided by input (zero for
empty input). Guard counts combine persisted runtime stops and trace stop/overrun records,
using the larger count per conversation/reason to avoid counting the same stop twice.
Loop reasons are `repeated_call`, `ping_pong`, `tool_failures` and `no_progress`; Canary,
budget, turn limit and approval use `canary_leak`, `budget_exceeded`, `max_turns` and
`approval_required`. Tool calls include running spans; success/failure counts use stored status,
failure rate divides failures by all attempts, and mean/nearest-rank p95 use completed spans only.

`GET /api/harness/evaluations?limit=20` returns newest runs first (1–100).
`GET /api/harness/evaluations/{id}/diff?against=...` compares an explicit run, or the stored
predecessor when omitted; missing IDs return 404. Cases match by stable ID and sort lexically.
The `cases` list retains additions, removals and unchanged passes alongside the highlighted
regressions, fixes and persistent failures. Missing-baseline and absent-case deltas are null;
monetary deltas retain decimal precision. Suite changes are shown explicitly.

Planner SSE emits transient `planner_stage` observations with `stage` equal to `context`,
`parse`, `resolve`, `validate`, `plan` or `ready`. Stages are yielded before synchronous work
so streaming clients can display progress live. Early answers/refusals skip inapplicable stages;
`intent` and `done` remain authoritative. Neither planner stages nor text deltas enter stored
conversation events, request replay, exported transcripts or CLI JSON event history.

运行概览按保留的真实记录统计；缓存读取量属于输入词元，不重复加入分母。运行中的工具计入
调用数，延迟仅统计完成的调用，P95 使用最近秩。评测可以选择任意历史基线；新增、移除用例
不冒充退步或修复。规划阶段只用于实时显示，不写入会话记录、导出或幂等回放。

## Rejected approval replanning and page suggestions

`POST /api/agent/conversations/{id}/reject-replan` accepts `{plan_id, guidance?}`.
The server holds the same response lock as messages/resume, verifies the checkpoint's pending
plan and conversation ownership, and reads `REJECTED` plus the reason from the authoritative
approval record. Caller guidance cannot supply approval authority. Every rejected authorization
writes `REJECTED_REPLAN_DENIED`; successful replanning writes `REJECTED_REPLAN`.
Unknown conversation IDs use the hidden, tool-disabled `__rejected_replan_denials__` audit
conversation (including the requested ID in the reason), satisfying the existing audit foreign
key without changing DDL. Ordinary session lists omit this internal child; valid sessions retain
their own audit rows. The existing
`/resume` authorization still requires an authoritative `APPROVED` record, so rejection never
allows execution.

The interrupted tool receives a `FAILED` outcome with `approval_rejected: <database reason>`.
Preparation already stores a complete tool exchange; in that case feedback is an additional
assistant/tool pair with a fresh correlation ID, preserving both the old exchange and strict
provider pairing. An unanswered interrupted call instead receives its own matching result.
A user message records the plan identity, database reason and optional guidance. Only the old
LangGraph thread is cleared; transcripts, approval, traces and audit remain. A new planning
turn then streams through the existing SSE protocol. Repeated requests after checkpoint removal
are denied rather than executing or replaying the rejected action.

Conversation views expose `rejection_reasons` keyed by plan ID, independently of frozen plan
parameters/digests. Agent and Copilot show reason/guidance recovery controls for the latest rejected
pause and a reason-required **Reject & Replan** shortcut on pending plan cards. Historical
rejections after subsequent root activity are hidden. Copilot's empty thread offers three bilingual
page/object suggestions, including dataset/object IDs and explicit execution modes; navigation
refreshes suggestions without creating a conversation.

## Provider prompt caching

`core/provider_settings.ProviderSettings` inherits the frozen base `Settings`. The provider
adapter preserves explicit base values and loads the two new environment switches through this
typed successor. `core/settings.py` is part of V1's 19-file checksum closure and remains byte-for-byte
unchanged; no historical checksum or migration baseline is re-signed. Maintenance snapshots keep
the frozen base settings; cache switches are runtime environment configuration.

`DATAKEEL_PROMPT_CACHING=true` (default) marks the stable Anthropic system prefix and the final
native tool declaration with `cache_control: {type: ephemeral}`. The installed Anthropic tool
binder accepts this native `input_schema` format; OpenAI tool wrappers would drop the marker.
There are at most two breakpoints, below the provider's four-breakpoint limit. Canary, memory,
history and workspace segments do not receive cache markers. Disabling caching removes markers.

Native tools use deterministic name order and recursively sorted object keys. Stable system
messages precede volatile content. Official HTTPS `api.openai.com` requests may carry a
`prompt_cache_key` derived from the agent identity and SHA-256 of stable system/native tool input.
Custom OpenAI-compatible endpoints omit it unless `DATAKEEL_OPENAI_PROMPT_CACHE_KEY=true`.
Disabling prompt caching omits the key everywhere. Existing JSON response format and reasoning
options remain intact. Normalized SDK cache reads/creation counts populate the existing cache
usage fields without adding them again to inclusive input usage. No external dependency is added.

PR-B validation uses generated local assets and mocked SDK transports. The finite storage read/
authorization increment is enumerated in `contracts/persistence/pr-b-adapters.json`; original
schema inventories, ratchets, row ownership and `/resume` policy remain unchanged. The local
handoff is this section plus the final check results in the task conversation; no deployment or
remote publication is part of this change.

## Declarative extensions and release readiness / 声明式扩展与发布就绪

Datakeel merges bundled specialists with `$DATAKEEL_HOME/agents/*.yaml` and bundled workflows
with `$DATAKEEL_HOME/workflows/*.yaml`. `DATAKEEL_HOME` defaults to `.datakeel`. The directories
are optional. A user specialist with the same `name`, or workflow with the same `id`, replaces
the bundled definition; new identities are added. Lists are sorted by identity. User files are
read afresh on each lookup, including after a home switch. Duplicate identities within one
directory fail validation. Existing runs retain their frozen workflow definition.

用户文件按身份覆盖内置定义；同一目录不能重复声明身份。每次查找重新读取用户文件，已启动的
工作流继续使用启动时冻结的定义。拒绝文件及扩展目录符号链接、越出目录的路径、额外字段和
不合法的工具或参数。Specialist 仍限四轮且不得调用不可逆动作。

```yaml
# $DATAKEEL_HOME/agents/release-reviewer.yaml
name: release-reviewer
description: Review release evidence / 审查发布证据
tools: [get_quality, get_report, query_evidence]
max_turns: 4
instructions: Summarize the measured quality score and cite the available evidence.
```

Optional `instructions` (at most 4000 characters) follow the description in the child system
prompt. Omitting the field preserves the existing prompt and serialized definition.

Validate contracts before starting a service; this command needs no database or model provider:

```sh
uv run datakeel agent validate
uv run datakeel agent validate --json
uv run datakeel agent validate --path ./extensions --kind auto
uv run datakeel agent validate --path ./workflow.yaml --kind workflow
```

Without `--path`, validation checks every bundled and user file, including overridden bundled
files. `--kind auto|agent|workflow` limits default discovery, or selects the schema for an explicit
target. Auto detects each target file independently. Text errors name `file:field: reason`;
`--json` returns `items` with source/kind/path/identity/valid/errors and overall `valid`.
Any invalid contract exits with code 1; an empty or missing explicit target also fails.

工作流 `parallel_tools` 步骤声明 1–8 个 `{key, tool, arguments}` 调用和一个 `next`。
`key` 在该步内唯一，只允许注册的只读函数，禁止可逆写动作、不可逆动作及签批/执行工具。
参数和引用按普通工具步校验；只能读取每条到达路径都已完成的前序步骤。

```yaml
- id: audit
  type: parallel_tools
  calls:
  - key: quality
    tool: get_quality
    arguments: {dataset_id: '${inputs.dataset_id}'}
  - key: report
    tool: get_report
    arguments: {dataset_id: '${inputs.dataset_id}'}
  next: threshold
```

Concurrency is capped by `DATAKEEL_DELEGATION_MAX_PARALLEL` (default 3). Each worker receives
its own copied request context and stable run/step/key invocation identity. Output keys retain
declaration order regardless of completion order. `${steps.audit.quality.data.total}` reads the
same payload shape as a serial tool. All branches finish before the step advances; any failure
fails the step with the failed keys and details, without running downstream steps.

`release-readiness` / 发布就绪检查 concurrently reads `get_quality`, `get_report` and
`query_evidence` for the supplied `dataset_id`. At `quality.data.total >= 80`, the structured
output's `conclusion` is `ready_for_release`; otherwise it is `blocked_quality_threshold`.
Both paths include `total`, report body `report` and `evidence_total`. This is a quality-threshold
assessment using current stored facts; it does not run preprocessing or publish a release.

```sh
uv run datakeel workflow run release-readiness --input dataset_id=DATASET_ID
```

PR-C handoff is this section plus the final validation results in the task conversation.
Validation uses generated local data and fake providers. No dependency, frozen settings,
storage schema, deployment or remote publication changes are required.

## Local OpenAI-compatible models

Set the actual local endpoint, then select provider `openai`. No API key is needed for
HTTP(S) URLs on `localhost`, `127.0.0.1` (or other literal loopback IPs), and `[::1]`:

```bash
export DATAKEEL_OPENAI_BASE_URL=http://127.0.0.1:11434/v1
# In an initialized local Datakeel home:
uv run datakeel agent chat "List my datasets"
```

The SDK receives a non-secret local placeholder only at model construction. Non-loopback
hosts still require a nonblank API key; the local placeholder is rejected as a remote key.
HTTP transports keep environment proxy settings disabled. The legacy `DATAKEEL_OPENAI_URL`
also works when it ends in `/chat/completions`; `BASE_URL` takes precedence.

The shipped loopback endpoint tiers use `llama3.2`; install/serve that model yourself or
copy `contracts/routing/models.yaml`, set all desired tiers under your endpoint's hostname
to your locally served model, and set `DATAKEEL_MODEL_ROUTING_FILE` to the copy. Endpoint
keys are hostnames (`localhost`, `127.0.0.1`, `::1`), without port or scheme. The endpoint
URL comes from `DATAKEEL_OPENAI_BASE_URL`. Local unlisted model names pass routing price
validation and use a zero-USD inference tariff; cloud unpriced models still fail closed.

Both harness and routing accounting default local calls to $0, excluding hardware/energy.
To record a local operating cost, set a JSON map in `DATAKEEL_LOCAL_MODEL_PRICES`, with USD
per million tokens and a matching model identity:

```bash
export DATAKEEL_LOCAL_MODEL_PRICES='{"llama3.2":{"model":"llama3.2","provider":"openai","input":"0.10","output":"0.20","cache_read":"0.10","cache_write":"0.10","source":"my-local-operating-cost"}}'
```

These overrides apply only while the configured OpenAI endpoint is loopback. Real local
providers must support the chat/tool protocol used by the selected workflow; this does not
install a model server or imply every local model supports tool calls.
