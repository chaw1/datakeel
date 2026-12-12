# Which regions should reviewers inspect next?

[中文](HARD_EXAMPLES.zh.md) · [Label review scores](LABEL_QUALITY_RANKING.md) · [Training splits](TRAINING.md)

`datakeel hard-examples` compares four ways of choosing regions under the same review budget.
Supply existing crop vectors and at least one confirmed training error. The command freezes the
rankings before reading any review outcome. It runs offline, opens no application database,
calls no model and changes no labels.

## Reproduce the wheat example

Run from the repository root.

```sh
uv run datakeel hard-examples demo
```

The example uses twelve invented 2D vectors and simulated human decisions. It reads no images.
`demo --json` identifies the fixture as `synthetic-wheat-v1` and marks encoder quality
`not_tested`. The numbers below exercise the accounting rules only.

Five regions are excluded. Crop 00 is the confirmed error, 01 shares its source, 02 and 04
are held out, and 03 belongs to the same near-duplicate group as 02. Each strategy selects
three of the seven remaining regions.

| Strategy | Crop IDs in review order | Confirmed rows | Distinct errors |
| --- | --- | ---: | ---: |
| `random` | 10, 09, 08 | 2 | 2 |
| `risk` | 11, 09, 10 | 1 | 1 |
| `similarity` | 05, 06, 07 | 2 | 1 |
| `diverse` | 05, 08, 06 | 3 | 2 |

The two nearest regions, 05 and 06, both show `miss-01`. A reviewer counts this underlying
error once. Penalizing redundant candidates brings 08 into the queue. Random sampling finds
as many distinct errors in this example.

## Freeze, review and replay

The following commands reproduce the demo as separate files in a fresh directory.
For a real run, replace the example request with your own and fill out the empty form
instead of generating simulated reviews.

```sh
out=$(mktemp -d)
uv run datakeel hard-examples example request > "$out/request.json"
uv run datakeel hard-examples select "$out/request.json" --json > "$out/selection.json"
uv run datakeel hard-examples template "$out/request.json" "$out/selection.json" > "$out/form.json"
uv run datakeel hard-examples example reviews > "$out/reviews.json"
uv run datakeel hard-examples evaluate "$out/request.json" "$out/selection.json" "$out/reviews.json" --json
```

`select`, `evaluate` and `demo` print a readable summary by default. `example` and `template`
always emit JSON. Keep the request and selection unchanged. Both `template` and `evaluate`
repeat selection and compare the complete result with the supplied report. A changed score
with a recomputed checksum still fails. Reviewing a different revision requires a new run.
The digests support replay and comparison. Authenticating the sender requires separate controls.

## Check a tiled prediction before collecting more data

If the missing object already had a candidate box, compare the filters first. This experiment
uses the saved primary proposals from **one** tiled prediction. It is independent of the
vector experiment above.

```sh
trial=$(mktemp -d)
uv run datakeel hard-examples example snapshot > "$trial/snapshot.json"
uv run datakeel hard-examples replay "$trial/snapshot.json" > "$trial/baseline.json"
printf '%s\n' '{"min_confidence":0.4,"containment_threshold":null}' > "$trial/changes.json"
uv run datakeel hard-examples replay "$trial/snapshot.json" --policy "$trial/changes.json"
```

For your own run, replace the generated snapshot with a JSON export from the annotation
workbench or use `datakeel production candidates TASK_ID REVISION_ID [--actor ACTOR]`.
That export reads the application database and requires access to the specified model
revision with an available pool. Keep the snapshot private. It contains identifiers,
model provenance, coordinates and labels. Only the offline replay needs a copy.

Replay checks the pool digest, tile geometry, kept order and every suppression decision.
Omitting `--policy` verifies the original decisions with empty change lists. A policy JSON
object overrides only the provided fields. Supported fields are `min_confidence`,
`min_box_area`, `exclude_internal_edge`, `nms_iou_threshold`, `containment_threshold`
and `containment_max_area_ratio`. Explicit `null` disables containment suppression.
The recorded tile size, overlap and edge margin stay fixed.

The command emits the full JSON comparison. `source_digest` identifies the pool.
`original_policy` and `policy` show the resolved filters. `before` and `after` include
boxes, reasons for rejection and counts. Each entry in `restored` or `removed` pairs a
box with the decision that suppressed it. Here the policy restores `cand-00001` (low
confidence) and `cand-00004` (containment), raising the kept count from one to three.
Review the proposals against the source image before deciding whether either change
helps. Replay cannot recover detections the model never proposed or change the saved draft.

## Start with original production images

If you have no embeddings, start with the original images in the [workbench](ANNOTATION_WORKBENCH.md).
In this example a reviewer has drawn a missed object as `r01`. A tiled model draft offers
proposal `r02` on another image. Save the following as `plan.json`. Replace the project, task,
revision and candidate identifiers and supply your own groups, scores and coordinates.
Find candidate IDs in the JSON exported from revision history. Add more independent sources
and held-out records before comparing strategies.

```json
{
  "schema_version": "1",
  "project_id": "PROJECT_ID",
  "confirmed_seed_ids": ["r01"],
  "budget": 1,
  "sources": [
    {
      "task_id": "TASK_A", "split": "train",
      "source_group": "scene-1", "duplicate_group": "group-1",
      "regions": [{"region_id": "r01", "box": [12, 8, 44, 36], "risk_score": 0.8}]
    },
    {
      "task_id": "TASK_B", "revision_id": "REVISION_B", "split": "train",
      "source_group": "scene-2", "duplicate_group": "group-2",
      "regions": [{"region_id": "r02", "candidate_id": "cand-00001", "risk_score": 0.6}]
    }
  ]
}
```

- List each task once. Give each region either an EXIF-upright pixel `box` (left, top, right,
  bottom) or a `candidate_id` in that task's saved model draft. Include `revision_id` exactly
  when referencing candidates. Suppressed proposals are eligible. Out-of-bounds boxes fail.
- Provide neutral IDs and pre-review `risk_score` values. Splits, sources and near-duplicate
  groups are caller supplied. Only declared relationships can be checked. Plans are limited
  to 4 MiB, 1–128 tasks, 128 regions per task and 5,000 regions total. Each single-frame
  original is limited to 16 MiB and 16,777,216 pixels. Transparency is composited over white.
  Unsigned 16-bit grayscale maps linearly to 0–255. Integer and floating-point modes with
  no fixed intensity range are rejected.
- Both `production` commands use the configured database and object store. They check task and
  file permissions, version identity and source SHA-256 on each run. Use an authorized environment.
  The example uses the local actor.

```sh
uv run datakeel production regions plan.json --actor local > request.json
uv run datakeel hard-examples select request.json --json > selection.json
uv run datakeel production review-pack plan.json selection.json --actor local --output review.html
```

`regions` rounds each crop outward, resizes it to 32 × 32 and measures color and edge orientation
in a 4 × 4 grid. These 177 coordinates measure appearance on the original pixels. Similar textures
can match without sharing semantic meaning. Each `origin` records upright geometry. Model proposals
also carry the revision, candidate ID and pool digest. The encoder fingerprint includes preprocessing,
Pillow and NumPy versions. Repeat selection after changes.

For centered objects with some margin, try top-level `"align_edges": true` in `plan.json`
to reduce sensitivity to small crop offsets. This is off by default. On a 128 × 128 patch,
sum adjacent RGB differences along each axis. Center the interval containing the middle
96% of the edge weight. Each axis shifts by at most 16 pixels, replicating the crop border
as needed. Only the descriptor changes. The original coordinates and review JPEGs stay
fixed. The new fingerprint requires a fresh selection. Keep the default when position
itself signals an error, the object is cut off or there is nearby clutter. Validate both
modes on separate examples.

`review-pack` reproduces the selection from the plan before writing a standalone bilingual form.
Only the union of selected regions is included, once per region in blind order. JPEGs are limited
to 768 pixels on the long edge and 32 MiB in total. Existing output files are never replaced.
The form contains source crops, a selection digest and anonymous slots. It omits original
region IDs, image hashes, strategies and ranks. Protect it like the originals. Give an
authorized reviewer only the HTML file and keep the request and selection private.
Someone familiar with the images may still recognize them.

Agree on a question answerable from a crop alone, such as whether it shows a particular defect.
If the decision needs context, an existing annotation or exact pixels, use the JSON form with
controlled access to originals. Open `review.html` in a browser, enter verdicts, actual milliseconds
and costs, and assign a distinct ID to each underlying error. The page holds answers in memory.
Download `reviews.json` before reloading or closing the page. The browser uses the `blind-1`
format. Evaluation checks every slot against the frozen selection and rejects missing,
duplicate or foreign entries. Run the following from the directory containing all three inputs.

```sh
uv run datakeel hard-examples evaluate request.json selection.json reviews.json --json
```

## Prepare the selection request

Use the output of `example request` as the input shape. Requests and manually completed JSON templates are UTF-8 JSON objects with
`schema_version` set to the string `"1"`. Use stable, opaque, NFC-normalized identifiers of
1–200 characters without spaces or control characters. Digests are 64 lowercase hex digits.

| Field | Meaning |
| --- | --- |
| `dataset_id`, `version_id` | One frozen dataset snapshot. |
| `encoder_digest` | Fingerprint the encoder weights, crop preprocessing and coordinate policy. Use the same value in every row. |
| `confirmed_seed_ids` | One to 32 distinct training region IDs with confirmed errors. For a missed object use a human-confirmed crop. |
| `budget` | 1–200 picks **per strategy**. The union can need up to four times this many reviews. |
| `random_seed`, `diversity_weight` | Unsigned 32-bit draw seed, default 0. Redundancy penalty in [0, 1], default 0.4. |
| `rows` | The complete region pool, including seeds and records needed to detect overlap with validation and test data. |

Each row supplies a globally unique `region_id`, a `sample_id` for the source image,
`content_revision` for the exact image bytes, `split` (`train`, `val`, `test`), `source_group`,
`duplicate_group`, `encoder_digest`, a nonzero `vector` and a pre-review `risk_score` in [0, 1].
For example, use a recording ID as the source group and a near-duplicate cluster ID as the
duplicate group. Give unrelated singleton groups distinct IDs. A shared placeholder such as
`none` would join them. Keep a region-to-crop lookup outside the ranking report.

Group membership propagates transitively through shared sample IDs, content revisions, source
groups or duplicate groups. A seed connected to a held-out region invalidates the run.
The selector excludes every region connected to a seed or held-out region and records why.
All four queues take at most one region per remaining group. `shortfall` reports unfilled slots.
These checks rely on the supplied groups and metadata. Offline selection cannot discover missing records,
verify the original crop bytes or detect undeclared relatives.

When combining rows with an `origin`, keep one source image per task, one task and pool
per revision, and one box per candidate ID within a revision. Conflicting links fail before
selection. Different revisions can reuse candidate IDs and different images can yield the
same pool digest.

## Read the ranking evidence

- `random` uses seeded hash draws per group and then per region within the group.
- `risk` ranks by the supplied risk score. Derive this score without using the evaluation reviews.
- `similarity` uses the highest exact cosine similarity to any seed.
- `diverse` starts with the nearest region. Subsequent scores use
  `(1 − weight) × similarity − weight × redundancy`. Redundancy is the largest positive cosine
  similarity to an existing pick in the same queue, or zero when all similarities are negative.

Vectors are rounded to finite float32 coordinates before hashing and comparison. Exactly
proportional vectors receive a cosine of 1 or −1 according to direction. Tied scores use
region ID order. Each pick records rank, revision, nearest seed, similarity, risk, policy score
and applicable redundancy. `request_digest` covers the entire normalized input including excluded
regions. `selection_digest` covers the frozen report. Reordering request rows does not change them.

## Collect the decisions

The general `hard-examples template` JSON form retains original region IDs for manual image lookup.

Give the reviewer the form and access to the corresponding crops. The form contains one row per
selected region across all strategies, in digest order. Keep IDs neutral so they reveal no
strategy or prior verdict. Preserve `selection_digest`, `region_id` and `content_revision`.

- Replace the blank `error_id` with a stable ID for one confirmed error, or explicit JSON
  `null` for a checked region without an error. Reuse an ID only for the same underlying error.
  Blank and missing verdicts fail validation.
- Enter `review_ms` as an integer from 1 to 86,400,000. Enter `cost_nanos` as an integer from
  0 to 10,000,000,000,000 in billionths of one CNY. Use consistent cost accounting.
- Review the full union exactly once. Missing, extra, duplicate and stale rows fail evaluation.

Each strategy counts its own selected observations. Avoid summing the four costs because
overlapping regions are reused. `independent_errors` counts distinct non-null IDs.
`errors_per_hour` and `cost_per_error_nanos` use that count. A zero denominator yields `null`.
To measure model gains separately, keep a test set isolated by source, fix the training recipe
and compare recall and false positives on that set after retraining.

## Limits and failures

The CLI accepts request, selection and review files up to 128, 16 and 4 MiB respectively.
For replay, the snapshot limit is 8 MiB and the policy limit is 16 KiB.
Include 1–5,000 regions with equal width from 1 to 2,048 coordinates and at most 4,194,304
coordinates total. The selector rejects work above the conservative bound of 250,000 pair
comparisons or 134,217,728 coordinate products. Reduce the pool or budget for larger runs.
Exit code 0 means computation completed, including a possible shortfall. Inputs that exceed
limits, contain duplicate keys, unknown fields or invalid numbers, or fail replay produce
exit code 2 with a diagnostic on stderr and no partial report on stdout.
