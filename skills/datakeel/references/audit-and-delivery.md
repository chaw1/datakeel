# Audit, Corpus Shift, and Delivery Reconciliation

All commands in this guide run offline against local files with zero database,
zero GPU, and zero API keys. Use `uvx datakeel` from PyPI or `uv run datakeel`
inside a checkout.

## 1. Zero-DB dataset auditing (`datakeel audit`)

Auto-detects or explicitly parses 10 input layouts:

| Format (`--format`) | What it checks |
|---|---|
| `auto` | Infers format from directory structure and metadata files |
| `images` | Exact bytes, 64-bit perceptual dHash, split leakage, unreadable files |
| `coco` / `yolo` | Image/box geometry, missing labels, cross-split duplicates |
| `fiftyone` | Zero-dep `FiftyOneDataset` `metadata.json`/`samples.json`, split tags, `Group` IDs, classifications and normalized boxes |
| `hf-imagefolder` | Hugging Face `imagefolder` `metadata.jsonl` splits and lossless `labels_json`/`boxes_json` |
| `jsonl` / `csv` | Text/tabular structure, duplicates, SimHash leakage |
| `parquet` | Projected batched local Parquet with hard record/byte limits (requires user-installed `pyarrow`) |
| `lerobot` | LeRobot v2.1/v3.0 episode-interval leakage, shared-MP4 boundary safety, multi-camera clock checks |

Common invocations:

```bash
# General CV / folder / COCO / YOLO gate
uvx datakeel audit ./my-dataset --fail-on-leakage --fail-under 80 --json

# FiftyOne or Hugging Face imagefolder export with Markdown report
uvx datakeel audit ./fiftyone-export --format fiftyone --report ./audit-report.md --fail-on-leakage
uvx datakeel audit ./hf-export --format hf-imagefolder --fail-on-leakage --json

# LeRobot v2.1 / v3.0 episode audit with SHA-256-bound sidecar
uvx datakeel audit ./lerobot-root --format lerobot --episode-sidecar ./episodes.json --fail-on-leakage --json

# Bounded local Parquet audit
uvx datakeel audit ./rows.parquet --format parquet --text-column prompt_text --split-column split --max-records 10000 --max-decoded-bytes 67108864 --json

# Leakage-only first run; save its stdout as receipt-1.json (v0.30.0 checkout)
uv run datakeel audit ./batch-1 --leakage-only --json
# Resubmission recheck by content against that receipt
uv run datakeel audit ./batch-2 --leakage-only --baseline ./receipt-1.json --fail-on-new --fail-on-leakage --json
```

Gate discipline:
- Never drop `--fail-on-leakage` or lower `--fail-under` without explicit user
  instruction. `--fail-on-new` only adds gates (`new_findings`,
  `recheck_not_comparable`); it never replaces `--fail-on-leakage`.
- Report recheck results as still present, no longer present (with its reason),
  new or not comparable. `no_longer_present` is not proof of a fix, and a
  `not_comparable` recheck is not a pass: report `recheck.reasons`.
- Receipts carry sample IDs and SHA-256 fingerprints. Keep them as confidential
  as the dataset; never paste them into public issues or artifacts.
- Report exact exit codes, score breakdowns, and witness pairs.
- For a reply to the supplier, a second or later resubmission, only a kept receipt,
  reviewer disagreements, or a summary that set a case aside, use the
  [resubmission recheck reference](resubmission-recheck.md) (`recheck-case`,
  `recheck-summary`).

## 2. Stratified corpus-shift drift (`datakeel corpus-shift`)

Compare two frozen corpus snapshots offline using bounded scratch SQLite:

```bash
uvx datakeel corpus-shift --reference ./ref-manifest.json --candidate ./cand-manifest.json --min-documents 20 --max-scratch-bytes 67108864 --witness-limit 20 --json
```

Reports global and per-source Jensen-Shannon divergence (JSD), effective
category counts, and vanished minority-class witnesses.

## 3. Immutable delivery verification (`datakeel reconcile`)

Verify a received delivery directory or tar archive against its `MANIFEST.json`
and optional offline Ed25519 DSSE / in-toto Statement v1 attestation bundle:

```bash
# Manifest and byte-hash reconciliation
uvx datakeel reconcile ./release-bundle.tar.gz --json

# Full cryptographic attestation check with recipient-controlled trust policy
uvx datakeel reconcile ./release-bundle.tar.gz --attestation ./attestation-dir --trust ./trust-policy.json --expect-release rel-001 --expect-dataset ds-001 --expect-version v1 --json
```

Never tell a user a delivery package is verified unless `reconcile` exited `0`
and all expected release, dataset, version, and signature checks succeeded.

## 4. Official GitHub Action

For CI gates in GitHub pull requests, recommend the root composite action
`chaw1/datakeel@v0.30.0` (`mode: audit` or `mode: reconcile`), which publishes
`GITHUB_STEP_SUMMARY` reports and optional sticky PR comments.
