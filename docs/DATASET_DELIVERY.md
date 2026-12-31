# Detect train/test duplicate images and deliver an offline-verifiable dataset

[简体中文](DATASET_DELIVERY.zh.md)

Find duplicate images leaked between train and test folders locally, create a corrected version, and let recipients verify the approved archive offline.

This 5-minute walkthrough uses three image files. A photo of a forklift at Dover deliberately appears in both `train/` and `test/`. A second photo of a warehouse rack appears only in `test/`. Everything runs locally on SQLite with zero cloud API keys, no external database, and no uploads to third-party servers.

## Audit your own data in one command

```bash
uv run datakeel audit ./my-dataset --json --report audit.md --fail-under 80 --fail-on-leakage
# After installing a release with audit support: datakeel audit ./my-dataset ...
```

The command copies inputs into a temporary workspace, imports an isolated SQLite Datakeel
dataset/version, runs the native five-dimension quality scorer and image inspection operator,
and checks native SHA-256, image dHash, normalized-text SimHash and group leakage signals.
The workspace is removed after the report; your configured database, object store, model
credentials and routing configuration are not used. No model or network request is made.
JSON uses stable source-relative sample identities and sorted keys, without source text or
absolute paths. `--report` writes concise Markdown even when stdout is JSON. The Markdown
groups quality issues by code, with a count and three examples per code, and lists at most 20
leakage pairs; the JSON keeps every issue and pair. When the audit cannot run (exit `2`), no
report is written, so check the exit status before reading an existing report file.

Write `audit --report` to a regular file outside the input directory. The CLI rejects symbolic links, the input, the baseline receipt and existing files inside the dataset that it cannot recognize as previous reports.

Add `--leakage-only` to check cross-split leakage without running the image quality operator or
computing a score. Leakage pairs and gates match the full audit; `quality` is `null` in the JSON,
`--fail-under` is rejected, and an image that cannot be decoded stops the audit with its path
(exit `2`) instead of becoming a quality issue. LeRobot audits do not take this option.
Use the v0.30.0 checkout or GitHub release wheel for `--leakage-only`.

Supported inputs (`--format auto|images|coco|yolo|jsonl|csv`):

- **Images:** recursively inspect PNG/JPEG/WebP and other supported image extensions;
  `train/`, `val/`, `test/` directory components supply split membership.
- **COCO detection:** standard `images`, `categories`, `annotations` JSON; image paths resolve relative
  to the manifest, with dataset-root fallback for standard `annotations/*.json` layouts.
  Boxes and decoded image dimensions are validated. Keypoint import is not supported by this adapter.
- **YOLO detection:** dataset YAML with `names` and relative `train`/`val`/`test` image directories
  or image-list files. `images/` maps to `labels/`; otherwise labels are adjacent `.txt` files.
  A missing label file means unannotated; an empty label file means a reviewed negative image.
- **JSONL / CSV:** one record per sample, with exactly one of `path` (image reference) or `text`.
  Optional columns are `split` (`train|val|test`), `label`, and `group`. Unknown fields fail
  validation. CSV uses a header row; JSONL uses one object per nonblank line. For example:

  ```jsonl
  {"text":"First training example.","split":"train","label":"example"}
  {"text":"Independent evaluation example.","split":"test","label":"example"}
  ```

A directory audits all manifests of the selected format; mixed detected formats require an
explicit `--format`. Invalid annotations are all reported in one exit-`2` message, one line
each: COCO boxes and references with manifest, annotation ID and image; YOLO rows with label file
and line number; FiftyOne samples and Hugging Face `metadata.jsonl` rows with manifest and file.
A selected manifest scopes file references to its parent directory;
references cannot escape that root. Directory and file symlinks are rejected; file opens
recheck every path component before copying. Use a directory containing both annotations
and images when their relative paths need a common parent.

Exit codes: **0** = audit completed and requested gates passed; **1** = score below
`--fail-under`, measured cross-split leakage, or incomplete split coverage with
`--fail-on-leakage`; **2** = invalid options, malformed annotations or unreadable inputs.
The score comparison is strictly below the threshold. Without declared splits the report
says `incomplete_splits`/`insufficient_splits`; a leakage gate requires every sample to be
assigned and at least two nonempty partitions. Reports retain each measured signal, so
one image pair can produce both exact and perceptual matches. The annotation score measures
recorded annotation coverage, not human agreement or label correctness.

## What you will verify in 5 minutes

| Checkpoint | What Datakeel shows |
| --- | --- |
| 1. Where is the duplicate? | **Blocked by cross-split leakage** (`Train 1 · Validation 0 · Test 2`), flagging `train/loading-bay/image.jpg` and `test/loading-bay-copy/image.jpg` with `Identical content · Distance 0` and `Similar images · Distance 0`. |
| 2. How many images remain after fixing? | **2 files** (`Train 1 · Validation 0 · Test 1`) in a new immutable version after excluding `test/loading-bay-copy/image.jpg`. The original 3-file version stays intact as the baseline, and re-checking shows `0` leakage pairs. |
| 3. What does the recipient see offline? | `uvx datakeel reconcile v1.0.0.tar.gz` exits `0`, prints `PASS` across all 6 categories, and verifies `Delivery review: directory-leakage-v1 (train=1, test=1; signals=exact, image, text, group; leakage=0)` without a server or database. |

## 1. Download the 3-image sample and start Datakeel

[Download `warehouse-leakage-sample.zip` (506 KiB)](samples/warehouse-leakage-sample.zip)

Extract into an empty directory to keep any older samples out of this import.

```bash
unzip warehouse-leakage-sample.zip
```

The unzipped folder contains three annotated image files across `train/` and `test/`. The two copies of the forklift photo are byte-identical. The `test/entrance/` directory intentionally omits `caption.txt` so you can see a missing caption in the import preview.

```text
warehouse-leakage-sample/
  train/
    loading-bay/
      image.jpg
      caption.txt
      annotations.json
  test/
    loading-bay-copy/
      image.jpg
      caption.txt
      annotations.json
    entrance/
      image.jpg
      annotations.json
```

The sample uses the 960-pixel-wide Wikimedia Commons previews of [AlfvanBeem’s forklift at Dover](https://commons.wikimedia.org/wiki/File:BOSS_SISU_forklift_at_Dover_pic4.JPG) and [ProjectManhattan’s warehouse racks](https://commons.wikimedia.org/wiki/File:Warehouse_goods.jpg), both dedicated to the public domain under [CC0 1.0](https://creativecommons.org/publicdomain/zero/1.0/). Each `annotations.json` records the photographer, source, license, photo SHA-256 and one example box. The rack photo marks a single loaded pallet.

Start Datakeel locally in one command (install [uv](https://docs.astral.sh/uv/getting-started/installation/) first if needed):

```bash
uvx datakeel demo
# Web UI: http://127.0.0.1:8765
```

If you are running from a source checkout, use `uv sync --locked && uv run datakeel demo`.

## 2. Import the folder and find cross-split duplicates

Open `http://127.0.0.1:8765`, go to **Data library → Import images**, click **Choose image folder**, and select the unzipped `warehouse-leakage-sample` folder.

- Supported formats: PNG, JPEG, and WebP (up to 2,000 images and sidecar files per batch, 256 MiB total).
- Relative paths supply sample names and partition names (`train/`, `val/`, `test/`). Caption and annotation files are optional; unreadable images are skipped by default when detected.
- In **Folder preview**, confirm you see **3 images**, **2 with captions**, and **3 with annotations** (`test/entrance/image.jpg` shows `Caption · missing`).

![Folder preview with three image files, their matched annotations, and a missing caption](images/dataset-import-en.png)

Enter a dataset name such as `Warehouse images` and click **Import dataset**. Datakeel imports the files into an immutable version and opens the **Versions** tab.

In **Dataset delivery review**, click **Check imported splits**.

### Result 1: Where is the duplicate?

Datakeel marks the 3-file candidate **Blocked by cross-split leakage** (`Train 1  Validation 0  Test 2`) and displays **2 measured signals across partitions** side by side:

- **Matched pair**: `train/loading-bay/image.jpg` (`Train`, `forklift`) and `test/loading-bay-copy/image.jpg` (`Test`, `forklift`).
- **Signals**: `Identical content · Distance 0` (exact SHA-256) and `Similar images · Distance 0` (64-bit perceptual dHash).

![Dataset delivery review comparing train/loading-bay/image.jpg and test/loading-bay-copy/image.jpg side by side with cross-split leakage blocked](images/dataset-delivery-en.png)

## 3. Exclude the leaked copy and verify the corrected version

Check **Exclude `test/loading-bay-copy/image.jpg` from the corrected version**, then click **Review corrected version** and **Execute action**.

### Result 2: How many images remain after fixing?

- Datakeel creates a new immutable version containing **2 files** (`train/loading-bay/image.jpg` and `test/entrance/image.jpg`).
- The original **3-file** version remains unchanged and selectable as the **Baseline version** for audit comparison.
- With the new 2-file version selected as **Candidate version**, click **Check imported splits** again. The status switches to **Ready for release review** with `Train 1  Validation 0  Test 1` and **0 leakage pairs**.

Checks are bound to each candidate version; confirm the 2-file corrected version is selected before preparing a release.

## 4. Sign, export, and verify offline on the recipient's machine

Expand **Sign and deliver this candidate**, enter semantic version tag `v1.0.0`, click **Review release plan**, and confirm **Approve and publish release**.

During publication, the server re-verifies that the checked directory split matches the exact candidate version and freezes the proof—rule, checked signals, split ID, counts, zero-leakage status, and baseline version ID—into the release's `delivery_review` metadata.

Open the published release `v1.0.0`, click **Export delivery package**, and send the resulting archive (for example `v1.0.0.tar.gz`) to the recipient.

### Result 3: What the recipient sees when verifying offline

With Datakeel installed or cached by `uvx`, the recipient can verify the package offline without a server, database or object store.

```bash
uvx datakeel reconcile v1.0.0.tar.gz
```

Verified terminal output for the 2-file release (exit status `0`):

```text
文件数 / File count: 通过 / PASS
字节数 / Bytes: 通过 / PASS
内容哈希 / Content hashes: 通过 / PASS
标注与标签 / Annotations and labels: 通过 / PASS
元数据 / Metadata: 通过 / PASS
血缘引用 / Lineage: 通过 / PASS
交付审查证明 / Delivery review: directory-leakage-v1 (train=1, test=1; signals=exact, image, text, group; leakage=0)
  发送方发布时冻结的声明；本机核对了版本与划分计数，未重算泄漏 / Declared by the sender at publication; version and split counts checked here, leakage not recomputed
对账结果 / Result: 通过 / PASS
```

For CI pipelines or automated acceptance gates, pass `--json`:

```bash
uvx datakeel reconcile v1.0.0.tar.gz --manifest MANIFEST.json --json
```

Selected fields from the verified `--json` output. Version identifiers and `split_id` vary by run.

```json
{
  "categories": [
    { "differences": [], "name": "file_count", "passed": true },
    { "differences": [], "name": "bytes", "passed": true },
    { "differences": [], "name": "hashes", "passed": true },
    { "differences": [], "name": "annotations", "passed": true },
    { "differences": [], "name": "metadata", "passed": true },
    { "differences": [], "name": "lineage", "passed": true }
  ],
  "delivery_review": {
    "baseline_version_id": "<original-3-file-version-id>",
    "checked_signals": ["exact", "image", "text", "group"],
    "distributions": [
      {"count": 1, "labels": [{"count": 1, "label": "forklift"}, {"count": 0, "label": "pallet"}], "split": "train"},
      {"count": 0, "labels": [{"count": 0, "label": "forklift"}, {"count": 0, "label": "pallet"}], "split": "val"},
      {"count": 1, "labels": [{"count": 0, "label": "forklift"}, {"count": 1, "label": "pallet"}], "split": "test"}
    ],
    "image_threshold": 8,
    "leakage_pairs": 0,
    "rule": "directory-leakage-v1",
    "sample_count": 2,
    "split_algorithm_version": "1.3-iterative-text",
    "split_id": "<checked-split-id>",
    "version_id": "<corrected-2-file-version-id>"
  },
  "passed": true
}
```

### How the recipient knows the archive was not tampered with

- Exit status is `0` only when all six categories pass, `1` on any mismatch or tampered manifest/payload, and `2` when the archive or manifest cannot be parsed.
- `datakeel reconcile` hashes every payload file against `MANIFEST.json`, checks the canonical `manifest_sha256` checksum, and independently verifies that `delivery_review.version_id` matches `MANIFEST.json`'s `source_version` and total partitioned file count.
- Flipping even one byte of an image or editing a field inside `MANIFEST.json` or `RECORDS.json` causes `reconcile` to exit `1` and fail `hashes` or `metadata`. `delivery_review` appears only when all six categories pass, so a failed receipt never carries it in the terminal, JSON or GitHub Action report.
- `delivery_review` is the sender's declaration, frozen at publication. The recipient checks its version and split totals but cannot recompute leakage from the package. `manifest_sha256` detects accidental or partial changes; it is not a signature, so someone who can rewrite the package can also rewrite the checksum. To authenticate the sender, add an [Ed25519 release attestation](RELEASE_EVIDENCE.md).

## Using your own annotated image folder

- Put samples under at least two populated partition folders such as `train/` and `test/` (or `train/`, `val/`, `test/`). Unsplit folders can still be imported, but delivery review requires at least two populated partitions.
- Datakeel checks **exact SHA-256**, **64-bit perceptual dHash** (default Hamming distance threshold `8`, catching re-encoded or resized near-duplicates across splits), **SimHash text fingerprints**, and **group keys**.
- See [delivery verification](RELEASES.md#export-and-verify-independently) for archive structure and tamper exercises, and [training datasets](TRAINING.md#leakage-evidence) for leakage signal details.
