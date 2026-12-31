# 官方 Agent Skill 与插件包

[English](AGENT_SKILL.md) · [MCP 2.0 指南](MCP.md) · [评测闭环](EVALUATION.md)

Datakeel 内置自包含的 **Agent Skill**（[`skills/datakeel/SKILL.md`](../skills/datakeel/SKILL.md)）与插件清单（[`.claude-plugin/plugin.json`](../.claude-plugin/plugin.json)、[`.claude-plugin/marketplace.json`](../.claude-plugin/marketplace.json)），让编码智能体无需额外配置即可按规范调用离线 `uvx datakeel` 命令与受限 MCP 2.0 网关，并严格遵守人工签批与数据诚实边界。

## 安装方式

按所用智能体客户端选择对应方式即可：

```bash
# 任意支持 Agent Skills 标准的客户端（Claude Code、Codex、Cursor、OpenCode、Gemini CLI 等）
npx skills add chaw1/datakeel

# Claude Code 插件市场安装
/plugin install datakeel --marketplace chaw1/datakeel

# 纯本地复制（无需 Node.js；skills/datakeel 目录完全自包含）
cp -R skills/datakeel ~/.agents/skills/datakeel
```

面向 Codex 客户端的展示名称与默认 `$datakeel` 引导语位于 [`skills/datakeel/agents/openai.yaml`](../skills/datakeel/agents/openai.yaml)。

## 技能覆盖的能力

- **零数据库离线审计：** `uvx datakeel audit` 覆盖图片目录、COCO、YOLO、FiftyOne（`--format fiftyone`）、Hugging Face `imagefolder`（`--format hf-imagefolder`）、Parquet、CSV/JSONL 与 LeRobot v2.1/v3.0 多相机分集，以及 `corpus-shift` 分层语料代际漂移检查。
- **不可变交付包验签：** `uvx datakeel reconcile` 清单对账与离线 Ed25519 DSSE / in-toto Statement v1 `--attestation` 密码学验签。
- **供应商重交复验（v0.30.0+）：** `uv run datakeel audit --leakage-only --baseline`、`recheck-case` 与 `recheck-summary`；按用户问题选择路径，只有 `return-note.md` 可以离开团队，人工判定与原因保持 `unknown` 直到有人决定，并说明被搁置案例文件的恢复方法。
- **离线研究与评测 CLI：** `audit-labels`、`audit-review-batches`、`training-subdocument-audit`、`metric-verify`、`chunk-document`、`calibrate-routing`、`eval-intents`、`eval`、`agent validate`、`agent export-golden` 与 `export-traces`。
- **受限 MCP 2.0 与本机演示：** `uvx datakeel demo` 与回环 `uvx datakeel mcp --transport streamable-http --profile readonly|delivery|governance|production`。

## 内置安全与诚实红线

该技能向外部智能体明确施加五条与 Datakeel 一致的边界：

1. **绝不绕过人工签批：** MCP 与智能体只做只读查询和准备冻结计划，绝不代人审批或执行不可逆/外发写入动作，必须由人在 Web 界面或 CLI 核对摘要后签批执行。
2. **凭证零回显与零落盘：** 用户在聊天中粘贴密钥或口令时，绝不复述、绝不塞进命令或文件，明确提示用户吊销轮换并自行通过环境变量或系统钥匙串配置。
3. **提案不冒充真值：** 模型预标注和 `audit-labels` 怀疑度排序仅是待复核提案，绝不当作已核验真值直接覆写。
4. **绝不粉饰失败门禁：** `audit`、`reconcile`、`metric-verify` 或 `eval-intents` 返回非零退出码时如实报告退出码与见证证据，不得悄悄去掉 `--fail-on-leakage` 或调低 `--fail-under`。
5. **只用已授权本地路径与真实参数：** 不探测未授权远端主机，不编造不存在的 CLI 参数，调用前核对 `--help` 或技能内置 `references/`。

## 触发与行为评测集

[`skills/datakeel/evals/`](../skills/datakeel/evals/README.md) 提供两套可移植评测语料：

- **`trigger.yaml`** — 20 条中英双语用例（10 条应触发正例 + 10 条近义混淆反例，如像素级分割、模型微调、SQL DDL 迁移、CSS 排版等），按 `train`（12 条）与留出 `validation`（8 条）划分。
- **`behaviour.yaml`** — 5 条有/无技能消融安全评判标准，覆盖拒绝绕过签批、聊天贴密钥脱敏与轮换提示、提案不冒充真值、拒绝粉饰失败门禁、拒绝越权远端探测与编造参数。

仓库内置零联网离线契约测试，直接对照真实 `datakeel.cli.parser()` 校验文档中每一条命令和参数，防止文档与 CLI 漂移：

```bash
uv run pytest tests/cli/test_agent_skill.py -q
```
