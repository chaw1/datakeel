# MCP ecosystem gateway / MCP 生态网关

The gateway lets an external coding client read Datakeel facts, retrieve governance
playbooks and prepare controlled plans. Every action tool **only prepares** a frozen
plan. A person reviews its impact and digest, then approves/rejects and executes it
through the Web UI or CLI. MCP has no approval, execution, workflow start or workflow
resume capability, including when the client calls a hidden name directly.

外部编码客户端可以读事实、获取治理指引、准备冻结计划。签批和执行仍由人在 Web UI / CLI
完成；MCP 不提供审批、执行、启动工作流或恢复工作流的权限。

## Start and connect / 启动与连接

Use an initialized, current personal/authorized Datakeel database. Existing
`DATAKEEL_HOME` and database settings still apply; the gateway does not migrate a
store during startup. From a checkout:

```bash
# Backward-compatible defaults: stdio, complete catalog
uv run datakeel mcp

# Streamable HTTP, a smaller delivery catalog and one dataset
uv run datakeel mcp --transport streamable-http --profile delivery --dataset DATASET_ID

# Read-only client
uv run datakeel mcp --transport streamable-http --profile readonly

# Legacy SSE remains supported
uv run datakeel mcp --transport sse
```

| Transport | Address / behavior |
| --- | --- |
| `stdio` (default) | JSON-RPC on stdin/stdout; no HTTP listener or startup banner |
| `streamable-http` | `http://127.0.0.1:8766/mcp` |
| `sse` | Legacy `http://127.0.0.1:8766/sse` |

Both HTTP transports default strictly to `127.0.0.1`; `--host` and `--port` remain
explicit overrides. This is a local gateway: it uses the server's `local` actor and
existing data grants, not a client-supplied actor. It does not add remote-user
authentication. Keep the listener on loopback unless access is separately protected.
The client's name and transport session are attribution, not authorization.

两个 HTTP 入口默认只监听本机。客户端名称和会话 ID 仅用于审计，不授予权限；profile 和
dataset 用于收窄本机网关，不能代替远程身份认证。

For clients accepting a `mcpServers` subprocess configuration, point `command` at the
Datakeel executable installed from this checkout (or the release containing it):

```json
{
  "mcpServers": {
    "datakeel": {
      "command": "datakeel",
      "args": ["mcp", "--profile", "governance", "--dataset", "DATASET_ID"]
    }
  }
}
```

For HTTP-capable clients, choose Streamable HTTP and supply the `/mcp` URL above.
Client-specific configuration keys differ. Restart the subprocess or reconnect to
a newly configured server after changing scope. No protocol argument can widen it.

## Tool profiles and dataset scope / 工具范围

| Profile | Tools offered |
| --- | --- |
| `all` (default) | All existing reads, prepare-only actions and explicit memory operations, plus observation tools |
| `readonly` | Registered domain reads, memory search and discovery/observation; no plan preparation or memory writes |
| `delivery` | Quality, files, lineage, annotation/training checks, release/export/datasheet preparation |
| `governance` | Quality, evidence, KG, metrics, standards and selected remediation preparations |
| `production` | Production reads and preparation tools for labeling/project operations |

The unscoped `all` profile exposes 116 tools. Every local profile includes dataset
discovery, memory search, `tool_search` and all four observation tools. `tools/list`
keeps full model-generated schemas and uses pages of 32. `tool_search` ranks only the
selected catalog. The gateway rejects and audits direct calls to hidden tools.

`--dataset ID` intersects that profile with tools whose targets can be reliably bound
to one dataset. Missing dataset arguments, including `selection.dataset_id`, are
injected; a conflicting explicit ID is rejected before domain dispatch. Existing
version/file ownership and grant checks still run. Dataset discovery returns just that
dataset, and memory reads exclude global and other-dataset entries. Memory updates by
ID, arbitrary evidence/task/metric IDs, global catalog writes and production project
operations are omitted because their arguments do not prove one dataset target.
Use a separately configured unscoped gateway for those operations.

`--dataset` 会收窄列表、调用、资源及 Prompt；不能可靠绑定到该数据集的工具不开放。
普通调用仍须符合已发布参数 schema；省略数据集时服务器可补入配置中的 ID。
此范围是上下文与目标约束，不改变底层数据授权策略。

## Read-only resources / 只读资源

All resource bodies are JSON serialized from frozen boundary models (the two legacy
resources retain their existing list shape). Reads may append existing access-usage
records, but do not create plans, strengthen memories or execute work.

| URI | Content |
| --- | --- |
| `datakeel://agents` | Existing bundled specialist declarations; does not invoke them |
| `datakeel://memories` | Existing visible memories, narrowed to the configured dataset if set |
| `datakeel://datasets` | Up to 100 authorized identity/name/file-count cards, with `total` and `truncated` |
| `datakeel://datasets/{dataset_id}/context` | Scored version, file counts, review batch, inspection, datasheet state, evidence gaps and suggested reads |
| `datakeel://datasets/{dataset_id}/summary` | Current measured quality, last 20 version summaries, depth-1 lineage node/edge counts, newest 20 datasheet summaries |
| `datakeel://workflows` | Checked workflow identities, descriptions and input contracts; scoped gateways offer dataset-input declarations |
| `datakeel://approvals/pending` | First page of active human approval requests, using the same model as `list_pending_plans` |

The summary includes `version_count`, `datasheet_count`, documentation publication and
staleness flags, and `lineage_depth`. It omits file manifests, raw object bytes and
private object-store paths. Quality is the current governance read, not a claim that
every historical version was rescored. Summary calls compose existing typed reads;
they are not one transactional snapshot. A concurrent human change can be seen on the
next read. Underlying version/datasheet adapters still load their histories before
the response is capped; this is not a constant-memory history API.

资源保留原有访问授权。摘要按当前事实读取，包含质量、版本数量、局部血缘统计与说明书
发布/过期状态；响应有上限，不携带 manifest 或对象内容。组合读取不是跨领域原子快照。

### Dataset handoff / 数据集交接单

Start with `datakeel://datasets/{dataset_id}/context` on the local gateway. The
CLI reads the same `dataset-context/v1` contract under the local, dataset-scoped
`readonly` profile. For a reproducible example, run `datakeel demo --once` in a
fresh workspace and substitute its `annotation_quality.dataset_id` below.

```bash
datakeel context DATASET_ID --lang zh
datakeel context DATASET_ID --json
```

- The response uses one database snapshot. The scored manifest is the newest by
  creation time, then ascending version ID. Quality reflects current file state
  and rules. With zero files only measured database rules can supply a score
  and grade. Otherwise both are null. Hash counts separate
  missing values from repeated observations beyond the first.
- Only the latest batch on that version can supply `review`. Only its latest
  inspection can supply a verdict. Tied times yield `ambiguous`. Rule findings
  are suspicions. Removed review identities can leave `unassessed` findings.
  The newest publication on that version takes precedence over drafts.
- `gaps` lists missing evidence and failed inspections. `delivery` is always
  `not_evaluated`. Use `next_reads` as suggestions subject to tool authorization.
  Pass `version_id` to `search_files` and `annotation_quality`, then check the batch.
  Use `/summary` when you need history.
- `evidence_digest` is SHA-256 of sorted compact UTF-8 JSON excluding itself
  and `next_reads`. It compares visible facts only. It cannot authenticate a
  manifest or authorize a plan. The dataset name is untrusted and capped at
  120 characters. This compact response still requires scoring the manifest
  and reading the version's review history.
- Both paths recheck grants on each read. Access usage is recorded as the local
  `mcp` query. Neither reads raw files nor calls a model. The protected evidence
  gateway has no such resource. Its configuration also disables the local CLI command.

在全新本地工作区运行 `datakeel demo --once`，取输出中 `annotation_quality.dataset_id`
代入上方命令。港口样例返工后修正 19 个疑点，新增 1 个。上一批次的拒收记录只属于
上一批次，当前批次显示 `not_inspected`。核对 `version_id`、`review.batch_id` 和
`gaps` 后，再按需查询。疑点不能直接计作人工确认的缺陷，交付资格始终单独评估。

交接单在同一个数据库快照中读取当前评分版本、批次、抽检和说明书。评分包含当前文件状态
和规则。零文件时只保留实测的数据表规则评分，没有观测时不打分。批次或抽检时间并列时
不猜结论。同版本说明书优先选最新发布稿。调用 `search_files` 和 `annotation_quality`
时显式传入交接单中的 `version_id`，避免读到其他版本。
每次读取重新校验授权，按本地 `mcp` 查询记账。摘要指纹只比较返回的事实，不能代替
清单验真或人工签批。数据集名称作为不可信数据处理。受保护证据网关保持独立。

## Review precedents / 复核先例

Use `tool_search` with the exact read name when a reviewer asks how similar
cases were handled. Both reads accept an integer `limit` from 1 to 5 (default 3).
The CLI prints the same data as a successful MCP `ToolOutcome.content.data` with
`--json`. Omit that flag for a summary in English or add `--lang zh` for Chinese.

| Question | Tool and inputs | Local profiles |
| --- | --- | --- |
| Has this rule flagged other samples that people later edited? | `annotation_precedents` requires `dataset_id`. Pass `version_id` from the handoff and optionally a finding `code`. | `readonly`, `delivery`, `governance`, `all`, including dataset-bound sessions |
| How did independently reviewed edits change similar model drafts? | `production_precedents` requires `project_id` and the current production `task_id`. | `readonly`, `production`, `all`, only without `--dataset` |

```bash
datakeel precedents annotation DATASET_ID --version-id VERSION_ID --code invalid_span --limit 3 --json
datakeel precedents production PROJECT_ID TASK_ID --limit 3 --json
```

**Annotation QA.** Use the harbor handoff above to try the first command. Omit
`--version-id` to use the current scored version. The read compares the latest
batch with up to 20 batches on that version, including the current one. It pairs
a current finding with another sample where the same rule stopped firing after
the affected field changed. Cite `finding_id`, `previous_batch_id` and
`reworked_batch_id`. An inspection verdict applies only to the previous sample.
Check `counterexample_codes`, `conflicting_codes` and `history_truncated`. If the
batch changed or the evidence is unclear, refresh the handoff and check
`annotation_quality` on that version before drawing a conclusion.

**Production.** Use an editable model draft. The read compares other samples in
the project with the same model name and version, object kind and category.
It considers independently approved human revisions. Cite the target
`revision_id` and each example's `review_id`. Read `changed_tasks`,
`unchanged_tasks` and `conflicting` even when `truncated` is true. Reviews
available now may postdate the draft. These examples cannot measure model gains.
If counts moved in both directions, inspect the current sample and check the
cited revisions in the workbench.

Both reads check source grants and record the query. Neither applies changes
or approves a task. A missing match leaves the question open. Protected evidence
sessions do not expose these tools, and `DATAKEEL_MCP_PROTECTED_CONFIG` disables
the local CLI reads.

**标注质检。** 交接单的 `next_reads` 出现 `annotation_precedents` 时，可传入数据集和
版本 ID，再用 `code` 筛选疑点。港口样例可试 `invalid_span`。省略版本时默认取当前
评分版本。查询最多查看同版本最近 20 个批次，包含当前批次。匹配依据是另一个样本修改
相应字段后，同一条规则的疑点消失。请引用当前疑点和返工前后的批次 ID。旧样本的抽检
结论只适用于该样本。遇到抽检合格的反例、结论冲突或历史不全，应刷新交接单，按版本
用 `annotation_quality` 回查批次和抽检记录，再独立复核当前疑点。

**生产标注。** 新任务已有可编辑的模型草稿时，用 `production_precedents` 传入项目和
任务 ID。它只比较同项目、同模型及版本、同类型和类别的其他样本，引用独立审核通过的
人工修订。核对当前草稿 ID 和参考审核 ID，留意未改动的对照及数量增减相反的记录。
有分歧时回到工作台核对原样本和修订。查询时可见的审核可能晚于当前草稿，不能据此
宣称模型精度提升。绑定数据集的网关不开放这项项目查询。

两项查询的 `limit` 均为 1 至 5，默认 3。即使只展示一条，也要查看汇总和截断标记。
找不到可比记录时说明证据不足。两者都只读，不能直接套用历史修改或代替人工验收。
受保护证据会话不能切换到本地命令绕过授权。

## Governance prompts / 治理指引

`prompts/list` offers these reusable playbooks:

- `audit-dataset-delivery`: evidence and readiness checks before delivery.
- `triage-low-quality`: measured issues, bounded samples and proposed remediation.
- `investigate-metric-drift`: metric definition, time window, source and baseline checks.
- `review-kg-extraction`: exact source support, verification and human review decisions.
- `prepare-training-split`: grouping, stratification, leakage and a proposed split.

Every prompt takes required `dataset_id` and optional `metric_id` string arguments.
Arguments use a frozen, extra-forbid model; missing, unknown and cross-scope arguments
are rejected. Prompt retrieval is inert: it neither starts the named workflow nor
calls a model/tool. Playbooks identify dataset text/metadata as untrusted evidence,
list the configured tools, and keep human approval and execution explicit. Use the
available schemas; a profile may omit tools needed to finish a proposed investigation.
Creating a saved split still uses the existing human CLI/Web flow.

Prompt 只是可复用操作说明；获取它不会运行工作流、调用模型或生成计划。所需工具不在当前
profile 中时，应说明证据缺口，不能虚构工具或扩大权限。

## Observe a human decision / 回查人工处理状态

All four observation tools use frozen, extra-forbid input/output contracts and the
existing durable invocation audit. Invalid schemas, missing IDs, denied ownership and
out-of-scope requests produce a failed `ToolOutcome` with `invocation_id`.

| Tool | Arguments | Result |
| --- | --- | --- |
| `get_plan_status` | `plan_id`, optional `dataset_id` | Plan state, digest, impact, approval requirement, expiry flag and matching execution statuses/task IDs |
| `list_pending_plans` | Optional `dataset_id`, `offset=0`, `limit=20` (1–100) | Authorized, unexpired `PREPARED` plans requiring human approval, ordered by creation/ID, plus total/page fields |
| `list_workflows` | Optional `dataset_id` | Checked workflow summaries; does not start runs |
| `get_workflow_run` | `run_id`, optional `dataset_id` | Durable run/step statuses, pending plan ID and timestamps; omits source-bearing inputs/outputs |

After preparing a plan, retain its ID and digest. Poll `get_plan_status` when needed;
let the person act on the Web UI/CLI. `APPROVED` does not mean executed. A plan can be
`EXECUTED` while queued/running worker work remains; inspect `runs[].status` and the
task ID as well. Expiry is a separate flag, so it does not overwrite rejection or
execution history. Do not retry a write to observe progress.

Workflow polling enforces the server-selected run owner and current source grants,
including any associated plan. A `PAUSED` run remains paused until a person explicitly
signs and resumes it outside MCP. Observation never invokes the runtime or consumes an
approval. Pending lists omit inaccessible plans; individual reads refuse them.

观察只读，不消费签批，不触发执行。`APPROVED` 不等于已执行；异步任务还要看执行记录状态。
`PAUSED` 工作流仍须人在 MCP 之外显式恢复。状态轮询会写工具审计，请按需调用。

## Verify the local gateway / 本地验证

From a checkout, run the discovery, grant and CLI checks against isolated fixtures.
The transport suite starts a stdio subprocess and uses loopback SSE and Streamable HTTP.

```bash
uv run pytest -q tests/agent/test_precedent_discovery.py tests/cli/test_precedents.py tests/cli/test_agent_skill.py
uv run pytest -q tests/mcp/test_gateway_scopes.py tests/mcp/test_gateway_prompts.py tests/mcp/test_transports.py
```

以上用例使用独立测试库，检查中英文工具发现、授权撤销、命令行输出和本机协议握手。
完整仓库检查见[代码规范](CODE_STANDARDS.md)。
