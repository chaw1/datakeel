# GitHub Action: Dataset Audit & Delivery Reconcile

[简体中文](GITHUB_ACTION.zh.md) · [5-minute delivery](DATASET_DELIVERY.md) · [LeRobot audit](EPISODE_AUDIT.md) · [Release attestation](RELEASE_EVIDENCE.md)

The repository root ships a composite GitHub Action (`action.yml`) that runs `datakeel audit` or
`datakeel reconcile` inside pull requests and release pipelines with zero external services,
writes structured Markdown reports to `GITHUB_STEP_SUMMARY`, and optionally maintains a single
sticky PR comment (`<!-- datakeel-ci-report -->`).

## Quick start: CV & tabular datasets

Add `.github/workflows/dataset-gate.yml` to block PRs that introduce cross-split duplicates
(exact SHA-256, perceptual dHash, text normalization, or shared group keys) or drop image/label
quality below your floor:

```yaml
name: Dataset quality gate
on: [pull_request]

permissions:
  contents: read
  pull-requests: write # only needed when comment-on-pr is true

jobs:
  audit:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - uses: chaw1/datakeel@main
        with:
          path: ./datasets/warehouse
          format: auto # auto | images | coco | yolo | jsonl | csv | parquet | fiftyone | hf-imagefolder
          fail-on-leakage: 'true'
          fail-under: '80'
          comment-on-pr: 'true'
```

## Ecosystem interop: FiftyOne & Hugging Face `imagefolder`

`datakeel audit` reads both ecosystems offline with **zero** extra runtime dependencies:

- **`--format fiftyone`** (or `format: auto`): reads standard `FiftyOneDataset` export directories
  (`metadata.json` + `samples.json` + relative media). Extracts split tags (`train`, `val` /
  `validation`, `test`), `Group` IDs, `Classification` / `Classifications`, and normalized
  `Detections` boxes converted against decoded image dimensions, then runs Datakeel's native
  quality and cross-split leakage engine.
- **`--format hf-imagefolder`** (or `format: auto`): reads Hugging Face `imagefolder` layouts
  (`train/metadata.jsonl`, `validation/metadata.jsonl`, `val/metadata.jsonl`, `test/metadata.jsonl`),
  supporting both generic `file_name` + `label`/`labels` rows and Datakeel's lossless
  `labels_json` / `boxes_json` export format.

## Embodied AI / LeRobot v2.1 & v3.0 episode gate

Check multi-camera LeRobot episodes for cross-split timestamp overlap, shared-MP4 boundary safety,
and camera clock drift (`episode-witness-v1`):

```yaml
      - uses: chaw1/datakeel@main
        with:
          path: ./episodes
          format: lerobot
          episode-sidecar: sidecar.json # optional SHA-256-bound sidecar
          install-pyarrow: 'true' # required for Parquet-backed LeRobot / Parquet shards
          fail-on-leakage: 'true'
```

## Offline delivery & Ed25519 DSSE attestation gate

Verify delivered archives (`v1.0.0.tar.gz` or unpacked directories) before ingestion or training:

```yaml
      - uses: chaw1/datakeel@main
        with:
          mode: reconcile
          path: ./releases/v1.0.0.tar.gz
          attestation: ./releases/v1.0.0.sidecar
          trust: ./policy/trust.json
          expect-release: rel_2026_01
```

## Inputs and outputs

| Input | Default | Purpose |
| --- | --- | --- |
| `mode` | `audit` | `audit` or `reconcile` |
| `path` | *(required)* | Local dataset folder, manifest file, or delivery archive/directory |
| `format` | `auto` | `auto`, `images`, `coco`, `yolo`, `jsonl`, `csv`, `parquet`, `lerobot`, `fiftyone`, `hf-imagefolder` |
| `fail-on-leakage` | `'true'` | Exit `1` on cross-split leakage or incomplete split coverage (`audit`) |
| `fail-under` | `''` | Minimum 0–100 quality score floor (`audit`; unsupported for `lerobot`) |
| `episode-sidecar` | `''` | Root-relative SHA-256-bound episode index (`lerobot`) |
| `install-pyarrow` | `'false'` | Install optional `pyarrow` with `uvx` for Parquet / Parquet-backed LeRobot |
| `manifest` | `MANIFEST.json` | Manifest path (`reconcile`) |
| `attestation`, `trust`, `expect-release` | `''` | Offline Ed25519 DSSE sidecar verification (`reconcile`) |
| `version` / `source` | `latest` / `pypi` | Pin a PyPI release (e.g. `0.28.0`) or set `source: local` for pre-installed `datakeel` |
| `write-summary` / `comment-on-pr` | `'true'` / `'false'` | Append report to `GITHUB_STEP_SUMMARY` and/or maintain one sticky PR comment |
| `report-path` / `json-path` | `datakeel-report.md` / `.json` | Saved Markdown and JSON report file paths |

**Outputs:** `passed` (`true` / `false`), `exit-code` (`0` pass, `1` gate violation, `2` invalid input),
`report-path`, and `json-path`.

## Security model

- Every action input is passed via `env:` to `scripts/ci_action_runner.py` with zero shell
  interpolation of `${{ inputs.* }}`.
- File reads stay confined inside `path` with descriptor-relative `O_NOFOLLOW` opens; symlinks,
  parent traversal (`..`), and remote URIs fail closed with exit `2`.
