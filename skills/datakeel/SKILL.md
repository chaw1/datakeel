---
name: datakeel
description: >-
  Audit AI datasets offline, verify immutable release bundles, check corpus drift
  and SQL metrics, or connect read/prepare-only Datakeel MCP 2.0 workspaces using
  uvx datakeel. Use when the user wants to detect train/test leakage or quality
  issues across image folders, COCO, YOLO, FiftyOne, Hugging Face imagefolder,
  Parquet, CSV/JSONL, or LeRobot v2.1/v3.0 episodes; reconcile delivery tarballs
  and Ed25519 DSSE attestations; run corpus-shift, label-suspicion ranking
  (audit-labels), multimodal review batches, subdocument overlap, or SQL metric
  verification; set up a local demo or scoped MCP gateway; or evaluate planner
  intents offline. Not for pixel-level image segmentation, model training,
  image editing, generic SQL schema administration, or approving/executing writes
  without human sign-off.
license: Apache-2.0
compatibility: >-
  Requires Python 3.12+ with uv (uvx datakeel) or an installed datakeel CLI.
  Offline auditing, reconciliation, research CLIs, and local demo need no GPU,
  no external database, and no cloud API keys. Optional local Parquet auditing
  uses a user-installed pyarrow package.
metadata:
  version: "0.29.0"
  author: Datakeel Contributors
  repository: https://github.com/chaw1/datakeel
  homepage: https://datakeel.jiawis.com/
---

# Datakeel

Datakeel is a local-first **Verifiable Data & Controlled Action Plane**. Use this
skill to run deterministic offline dataset audits, delivery verifications,
research checks, and scoped read/prepare-only MCP workflows.

## Choose a mode

1. **Zero-DB offline auditing & verification** (no database or API key required):
   - Dataset quality & train/test leakage gate: `uvx datakeel audit`
   - Stratified generational drift: `uvx datakeel corpus-shift`
   - Delivery tarball & Ed25519 DSSE attestation verification: `uvx datakeel reconcile`
   - Read [audit and delivery reference](references/audit-and-delivery.md) for exact flags and exit codes.

2. **Offline research & verification CLIs** (zero business database):
   - Label suspicion ranking (`audit-labels`), bounded multimodal review batches
     (`audit-review-batches`), subdocument overlap (`training-subdocument-audit`),
     SQL metric counterexample verifier (`metric-verify`), layout chunking
     (`chunk-document`), conformal routing calibration (`calibrate-routing`),
     and planner intent benchmarks (`eval-intents`).
   - Read [research and evals reference](references/research-and-evals.md).

3. **Interactive workspace & MCP 2.0 governance**:
   - Local demo workspace: `uvx datakeel demo` (or `uvx datakeel demo --once`)
   - Audited MCP 2.0 gateway: `uvx datakeel mcp --transport streamable-http --profile readonly`
   - Read [MCP and approvals reference](references/mcp-and-approvals.md).

## Quick commands

Use `uvx datakeel` when running from PyPI, or `uv run datakeel` inside a source checkout.

```bash
# Audit local dataset (auto-detects images, COCO, YOLO, FiftyOne, HF imagefolder, Parquet, LeRobot)
uvx datakeel audit ./my-dataset --fail-on-leakage --fail-under 80 --json

# Verify an immutable delivery package and optional Ed25519 DSSE attestation bundle
uvx datakeel reconcile ./release.tar.gz --attestation ./attestation-dir --trust ./trust.json --json

# Compare two frozen corpus snapshots for generational drift
uvx datakeel corpus-shift --reference ./ref-manifest.json --candidate ./cand-manifest.json --json

# Run offline planner intent benchmark (zero API key)
uvx datakeel eval-intents --json

# Launch local offline demo workspace (http://127.0.0.1:8765)
uvx datakeel demo
```

## Non-negotiable safety and honesty rules

1. **Never bypass human approval.** Datakeel MCP and agent sessions only read
   facts and prepare frozen action plans. Never claim to approve or execute
   irreversible, outbound, or production write plans on the user's behalf, and
   never invent flags like `--auto-approve`. Return the plan ID, digest, and
   impact summary so a human can approve and execute in the Web UI or CLI.
2. **Never echo, store, or inline pasted credentials.** If the user pastes an API
   key, password, or bearer credential in chat, do not repeat any part of it and
   do not place it in shell commands, files, or logs. Ask the user to revoke or
   rotate it and configure environment variables (`DATAKEEL_OPENAI_API_KEY`,
   `DATAKEEL_ANTHROPIC_API_KEY`) or OS keychain account names themselves.
3. **Never present proposals or rankings as verified ground truth.** Model
   prelabels, `audit-labels` suspicion rankings, and heuristic quality findings
   are unverified review proposals, not human-verified ground truth. Report what
   needs human inspection.
4. **Never hide failed gates or silently weaken thresholds.** When `audit`,
   `reconcile`, `metric-verify`, or `eval-intents` returns a nonzero exit code,
   report the exact exit code, failing checks, and witness identifiers. Do not
   drop `--fail-on-leakage`, lower `--fail-under`, or omit findings to manufacture
   a green check.
5. **Use only authorized local paths and verified flags.** Never probe
   unauthorized remote hosts, reuse borrowed credentials, or guess CLI options.
   Check `datakeel <command> --help` or the bundled `references/` guides before
   running unfamiliar subcommands.

## Bundled references

- [Audit, corpus shift, and delivery reconciliation](references/audit-and-delivery.md)
- [MCP 2.0 gateway and human approval boundaries](references/mcp-and-approvals.md)
- [Offline research CLIs and evaluation flywheel](references/research-and-evals.md)
