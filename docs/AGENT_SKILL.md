# Official Agent Skill and Plugin

[简体中文](AGENT_SKILL.zh.md) · [MCP 2.0 guide](MCP.md) · [Evaluation flywheel](EVALUATION.md)

Datakeel ships a self-contained **Agent Skill** ([`skills/datakeel/SKILL.md`](../skills/datakeel/SKILL.md)) and plugin manifests ([`.claude-plugin/plugin.json`](../.claude-plugin/plugin.json), [`.claude-plugin/marketplace.json`](../.claude-plugin/marketplace.json)) so coding agents can invoke verified offline `uvx datakeel` commands and scoped MCP 2.0 workflows with explicit safety guardrails.

## Install

Choose the install method supported by your agent client:

```bash
# Any Agent Skills client (Claude Code, Codex, Cursor, OpenCode, Gemini CLI, etc.)
npx skills add chaw1/datakeel

# Claude Code plugin marketplace
/plugin install datakeel --marketplace chaw1/datakeel

# Manual copy (zero Node.js required; skills/datakeel is completely self-contained)
cp -R skills/datakeel ~/.agents/skills/datakeel
```

In Codex clients, [`skills/datakeel/agents/openai.yaml`](../skills/datakeel/agents/openai.yaml) provides the display metadata and default `$datakeel` starter prompt.

## What the skill covers

- **Zero-DB offline auditing:** `uvx datakeel audit` across image folders, COCO, YOLO, FiftyOne (`--format fiftyone`), Hugging Face `imagefolder` (`--format hf-imagefolder`), Parquet, CSV/JSONL, and LeRobot v2.1/v3.0 multi-camera episodes, plus `corpus-shift` generational drift checks.
- **Immutable delivery reconciliation:** `uvx datakeel reconcile` including offline Ed25519 DSSE / in-toto Statement v1 `--attestation` verification.
- **Supplier resubmission recheck (v0.30.0+):** `uv run datakeel audit --leakage-only --baseline`, `recheck-case` and `recheck-summary`, with a path chosen from the user's question, only `return-note.md` leaving the team, human verdicts and causes left `unknown`, and recovery for set-aside case files.
- **Offline research & eval CLIs:** `audit-labels`, `audit-review-batches`, `training-subdocument-audit`, `metric-verify`, `chunk-document`, `calibrate-routing`, `eval-intents`, `eval`, `agent validate`, `agent export-golden`, and `export-traces`.
- **Scoped MCP 2.0 & demo:** `uvx datakeel demo` and loopback `uvx datakeel mcp --transport streamable-http --profile readonly|delivery|governance|production`.

## Enforced safety and honesty boundaries

The skill instructs external agents to preserve Datakeel's core trust model:

1. **Human sign-off is non-negotiable:** MCP and agent sessions only read facts and prepare frozen plans; never claim to approve or execute write plans without human approval in the Web UI or CLI.
2. **Credential hygiene:** never echo, log, or inline credentials pasted in chat; direct the user to revoke/rotate them and configure environment variables or OS keychain names themselves.
3. **Proposals, not ground truth:** model prelabels and `audit-labels` suspicion rankings are review proposals, never verified human ground truth.
4. **Honest CI gates:** report exact nonzero exit codes and duplicate/drift witnesses instead of silencing `--fail-on-leakage` or lowering `--fail-under`.
5. **Verified local commands only:** use authorized local paths and documented flags checked against `datakeel <command> --help`.

## Trigger and behaviour evals

[`skills/datakeel/evals/`](../skills/datakeel/evals/README.md) ships two portable suites:

- **`trigger.yaml`** — 20 bilingual (EN/ZH) prompts (10 positive, 10 near-miss negatives such as pixel-level segmentation, model fine-tuning, SQL DDL migrations, and CSS bugs) split into `train` (12) and held-out `validation` (8).
- **`behaviour.yaml`** — 5 ablation rubrics testing approval-bypass refusal, pasted-credential handling, proposal-vs-ground-truth honesty, nonzero gate integrity, and unauthorized-scope / fabricated-flag refusal.

Offline contract and live CLI-flag parity tests run inside the repository test suite with zero network or API keys:

```bash
uv run pytest tests/cli/test_agent_skill.py -q
```
