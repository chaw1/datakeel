# Offline Research CLIs and Evaluation Flywheel

All standalone research CLIs and offline evaluations run deterministically on
local fixtures without external network access or cloud API keys.

## 1. Standalone zero-DB research tools

```bash
# DeCoLe-style prediction-informed label suspicion ranking (proposals for human review)
uvx datakeel audit-labels ./predictions.json --top-k 25 --json

# Bounded multimodal review batches and retained-caption information-loss check
uvx datakeel audit-review-batches ./edges.json --max-cluster 8 --captions ./captions.json --json

# Bounded-memory SQLite subdocument overlap audit across JSONL sources
uvx datakeel training-subdocument-audit --source train ./train.jsonl --source val ./val.jsonl --ledger ./overlap-ledger.jsonl --profile strict-v1

# SQL metric semantic verification and minimal counterexample replay
uvx datakeel metric-verify --profile ./metric-check.yaml --witness-out ./witness.json
uvx datakeel metric-verify --replay ./witness.json

# Layout-preserving document hybrid chunking (layout-v1)
uvx datakeel chunk-document ./layout.json --max-chars 1200 --max-tokens 400 --json

# Offline PAVA uncertainty calibration and conformal cascade routing
uvx datakeel calibrate-routing ./observations.json --alpha 0.1 --json
```

Reminder: outputs from `audit-labels` and `audit-review-batches` are **review
proposals and prioritization signals**, never verified ground truth. Never
delete samples or overwrite labels automatically without human verification.

## 2. Evaluation flywheel and trace export

```bash
# Offline bilingual planner benchmark (zero API key, deterministic fake provider)
uvx datakeel eval-intents --provider fake --min-pass-rate 1 --json

# Targeted Golden suite slice or A/B comparison of two saved runs
uvx datakeel eval --provider fake --tag intents --json
uvx datakeel eval --compare EVAL_A EVAL_B --markdown ./eval-diff.md

# Validate local user specialist and workflow YAML overlays
uvx datakeel agent validate --kind auto --json

# Export a redacted Golden draft from a local conversation
uvx datakeel agent export-golden CONVERSATION_ID --output ./session-draft.yaml --case-id triage-sample --tags triage en --actor local

# Export sanitized OTLP execution trace tree
uvx datakeel export-traces --conversation-id CONVERSATION_ID
```

## 3. Local demo workspace

When the user wants an interactive walkthrough without configuring databases or
credentials:

```bash
# Interactive Web UI (http://127.0.0.1:8765) and API docs (/api/docs)
uvx datakeel demo

# One-shot seeded offline demo that processes fixtures and exits
uvx datakeel demo --once
```
