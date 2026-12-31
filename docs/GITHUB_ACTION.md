# GitHub Action: Dataset Audit & Delivery Reconcile

[简体中文](GITHUB_ACTION.zh.md) · [5-minute delivery](DATASET_DELIVERY.md) · [LeRobot audit](EPISODE_AUDIT.md) · [Release attestation](RELEASE_EVIDENCE.md)

The repository root ships a composite GitHub Action (`action.yml`) that runs `datakeel audit` or
`datakeel reconcile` inside pull requests and release pipelines with zero external services,
writes structured Markdown reports to `GITHUB_STEP_SUMMARY`, and optionally maintains a single
sticky PR comment (`<!-- datakeel-ci-report -->`).

## Quick start: first run in your repository

Add `.github/workflows/dataset-gate.yml` to your repository:

```yaml
name: Dataset gate
on: [pull_request]

permissions:
  contents: read

jobs:
  audit:
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4
      - id: datakeel
        uses: chaw1/datakeel@v0.30.0 # or a commit SHA you have reviewed
        with:
          path: data/batch.jsonl # relative to your repository root
          version: '0.29.0' # the published PyPI release that runs
```

How to read it:

- **Paths.** `path`, `baseline`, `report-path` and `json-path` are relative to your repository
  root, as above. The Action starts its runner from its own checkout, so a `scripts/` folder in
  your repository does not get in the way.
- **Result.** The step fails unless the gate passes. `steps.datakeel.outputs.exit-code` is `0`
  (gate passed), `1` (the data failed a gate; the step summary says which) or `2` (nothing was
  audited: bad input, a version that cannot be installed, or an input that version lacks). With
  `baseline`, also read `steps.datakeel.outputs.recheck`: `not-comparable` is never a pass, even
  at exit `0`; `fail-on-new: 'true'` makes it fail the step.
- **Version.** The last line of the step summary names the Datakeel that ran: the pinned PyPI
  release, the newest one (`version` omitted), or with `source: local` the copy already installed
  in the job, which may be an unreleased build. Published 0.29.0 has no `baseline`, `fail-on-new`
  or `leakage-only`; with it, those inputs stop the step at exit `2` with that explanation.
- **Runner and comments.** The runner needs `python3` 3.9 or later, which GitHub-hosted runners
  have. No PR comment is posted unless you set `comment-on-pr: 'true'` and grant
  `pull-requests: write`.

The Action tag selects the runner. For rechecks, install the v0.30.0 release wheel in the job
and set `source: local` to run that CLI. Keep `report-path` and `json-path` in a separate output
directory outside the dataset. Use distinct regular files and never reuse the input, manifest,
baseline, attestation or trust file as an output.

### Rehearse offline before pushing

From a checkout of this repository after `uv sync`, this runs the Action step against a fictional
workspace that has its own `scripts/` package. Nothing leaves your machine:

```bash
DK="$PWD"; WS="$(mktemp -d)"; mkdir -p "$WS/data" "$WS/scripts"
cp docs/samples/recheck-batch-1.jsonl "$WS/data/batch.jsonl"
touch "$WS/scripts/__init__.py"; echo 'raise SystemExit(97)' > "$WS/scripts/ci_action_runner.py"
(cd "$WS" && PATH="$DK/.venv/bin:$PATH" GITHUB_ACTION_PATH="$DK" INPUT_SOURCE=local \
  INPUT_PATH=data/batch.jsonl GITHUB_OUTPUT=outputs.txt GITHUB_STEP_SUMMARY=summary.md \
  python3 "$DK/scripts/ci_action_runner.py" >/dev/null
  echo "exit $?"; cat outputs.txt; tail -n 1 summary.md)
```

Expect `exit 1` (the sample has two cross-split pairs), `passed=false`, `exit-code=1`,
`report-path=datakeel-report.md` inside the workspace, and a last line naming `source: local`.
`exit 97` would mean the workspace's own `scripts/` ran. Put your own file in `data/` to rehearse
with your data.

## CV & tabular datasets

Block PRs that introduce cross-split duplicates (exact SHA-256, perceptual dHash, text
normalization, or shared group keys) or drop image/label quality below your floor:

```yaml
      - uses: chaw1/datakeel@v0.30.0
        with:
          path: ./datasets/warehouse
          format: auto # auto | images | coco | yolo | jsonl | csv | parquet | fiftyone | hf-imagefolder
          fail-on-leakage: 'true'
          fail-under: '80'
```

To also keep one sticky PR comment, add `comment-on-pr: 'true'` and `pull-requests: write`.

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
      - uses: chaw1/datakeel@v0.30.0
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
      - uses: chaw1/datakeel@v0.30.0
        with:
          mode: reconcile
          path: ./releases/v1.0.0.tar.gz
          attestation: ./releases/v1.0.0.sidecar
          trust: ./policy/trust.json
          expect-release: rel_2026_01
```

## Recheck a resubmission against an earlier receipt

Keep the first run's `json-path` file as a confidential baseline (for example in a private
location your workflow can read), then compare the resubmitted batch by content. Findings are
keyed by content fingerprints, so renamed files or reordered rows do not hide a finding. See
[Resubmission recheck](RECHECK.md) for statuses and limits. This needs a Datakeel version with
`audit --baseline` (v0.30.0 or later). A
published release without it stops the step at exit `2` and says so.

```yaml
      - uses: chaw1/datakeel@v0.30.0
        with:
          source: local
          path: ./incoming/batch-2.jsonl
          baseline: ./private/receipt-1.json
          fail-on-leakage: 'true' # still blocks every cross-split finding
          fail-on-new: 'true' # also blocks new findings and receipts that cannot be compared
```

`fail-on-new` adds gates; it never relaxes `fail-on-leakage`, which defaults to `'true'` in the
Action. To block only new findings while known ones are being resolved, set
`fail-on-leakage: 'false'` explicitly and say so in your review record.

## Inputs and outputs

| Input | Default | Purpose |
| --- | --- | --- |
| `mode` | `audit` | `audit` or `reconcile` |
| `path` | *(required)* | Local dataset folder, manifest file, or delivery archive/directory |
| `format` | `auto` | `auto`, `images`, `coco`, `yolo`, `jsonl`, `csv`, `parquet`, `lerobot`, `fiftyone`, `hf-imagefolder` |
| `fail-on-leakage` | `'true'` | Exit `1` on cross-split leakage or incomplete split coverage (`audit`) |
| `fail-under` | `''` | Minimum 0–100 quality score floor (`audit`; unsupported for `lerobot`) |
| `leakage-only` | `'false'` | Check cross-split leakage only and skip image quality scoring (`audit`; not with `fail-under` or `lerobot`; needs a Datakeel release that has `--leakage-only`) |
| `episode-sidecar` | `''` | Root-relative SHA-256-bound episode index (`lerobot`) |
| `baseline` | `''` | Earlier `audit --json` receipt to compare with by content (`audit`; not `lerobot`). Keep it as confidential as the dataset |
| `fail-on-new` | `'false'` | With `baseline`, exit `1` on new findings (`new_findings`) or receipts that cannot be compared (`recheck_not_comparable`). Does not relax `fail-on-leakage` |
| `install-pyarrow` | `'false'` | Install optional `pyarrow` with `uvx` for Parquet / Parquet-backed LeRobot |
| `manifest` | `MANIFEST.json` | Manifest path (`reconcile`) |
| `attestation`, `trust`, `expect-release` | `''` | Offline Ed25519 DSSE sidecar verification (`reconcile`) |
| `version` / `source` | `latest` / `pypi` | `version` pins the published PyPI release that runs (e.g. `0.29.0`; `latest` is the newest at run time). `source: local` runs the `datakeel` already installed in the job and ignores `version` |
| `write-summary` / `comment-on-pr` | `'true'` / `'false'` | Append report to `GITHUB_STEP_SUMMARY` and/or maintain one sticky PR comment |
| `report-path` / `json-path` | `datakeel-report.md` / `.json` | Saved Markdown and JSON report file paths |

**Outputs:** `passed` (`true` only when the gate exited `0`), `exit-code` (`0` gate passed, `1`
gate violation, `2` nothing audited: invalid input, a version that cannot be installed, or an
input that version lacks), `recheck` (`comparable` or `not-comparable` with `baseline`, otherwise
empty), `report-path`, and `json-path`. An invalid Action input such as `mode: bogus` stops the
step with exit `2` before Datakeel runs and sets no outputs.

## Reports

- Every run describes only itself. The CLI writes its Markdown to a private temporary file; the
  Action copies it to `report-path` only when the audit finished (exit `0` or `1`). Otherwise the
  step summary, `report-path` and PR comment show this run's error. Existing files are not deleted
  beforehand; `report-path` and `json-path` are overwritten after the run.
- The two outputs never replace an input. When `report-path` and `json-path` name the same file,
  or either names `path` itself, the `baseline`, `attestation` or `trust` file, or an existing
  file inside the `path` folder that an earlier Datakeel run did not write, the step stops with
  exit `2` and writes no report or outputs. The Action checks before Datakeel runs and again just
  before writing. Reports and receipts a previous run left inside that folder are still replaced;
  other locations are overwritten as before.
- Audit reports group quality issues by code (count plus three examples) and list at most 20
  leakage pairs. `json-path` keeps every entry. Invalid annotations are listed one per line with
  their manifest or label file, annotation ID or line number.
- Reconcile reports show `delivery_review` only when all six categories pass, and label it as the
  sender's declaration: its version and split counts are checked, leakage is not recomputed.
- A failed PR comment request is logged as a warning and does not change `passed` or `exit-code`.
- Every report ends with a line naming the Datakeel CLI the Action requested: a pinned PyPI
  release, the newest PyPI release, or the `source: local` copy installed in the job.
- With `baseline`, the report adds "Compared with baseline": still present, no longer present,
  new and not comparable findings with sample IDs, splits and a next step. It shows sample IDs and
  12-character fingerprint prefixes but never content. "No longer present" is not proof of a fix,
  and a not-comparable recheck is never shown as a pass. Short or guessable text can be confirmed
  from its fingerprint, so keep `json-path` receipts out of public artifacts and consider
  `comment-on-pr: 'false'` in public repositories.

## Security model

- Every action input is passed via `env:` to `scripts/ci_action_runner.py` with zero shell
  interpolation of `${{ inputs.* }}`.
- The runner is started by file path from the Action's own checkout and sets no `PYTHONPATH`, so
  nothing in your workspace is imported by it and Datakeel runs as the release you requested (or
  your `source: local` install).
- File reads stay confined inside `path` with descriptor-relative `O_NOFOLLOW` opens; symlinks,
  parent traversal (`..`), and remote URIs fail closed with exit `2`.
