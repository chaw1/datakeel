# Reproducible Public Dataset Audit Report (CV & LeRobot)

[简体中文](PUBLIC_AUDIT_BENCHMARK.zh.md) · [GitHub Action](GITHUB_ACTION.md) · [LeRobot audit](EPISODE_AUDIT.md) · [5-minute delivery](DATASET_DELIVERY.md)

This report records real, independently reproducible `datakeel audit` runs on two MIT-licensed
public Hugging Face datasets—one robotics LeRobot v3.0 dataset (`lerobot/pusht`) and one real-world
computer vision dataset (`AI-Lab-Makerere/beans`)—without committing any third-party data into this
repository.

**Measurement environment:** macOS arm64, Python 3.12, SQLite in-process isolated workspace, zero
external database, zero model API keys, `datakeel-accel` active. Wall-clock numbers are observed
operating points on this machine, not cross-hardware guarantees.

## Summary of verified runs

| Dataset (pinned HF commit) | Format | Samples / Episodes | Measured runtime | Gate result | Key observed evidence |
| --- | --- | ---: | ---: | --- | --- |
| `lerobot/pusht` (`7628202a2180`) upstream | `lerobot` (`v3.0`) | 206 episodes / 25,650 frames | warm `1.8s` | `exit 1` (`leakage_check_incomplete`) | Single `train` split (`0:206`); 0 missing actions; refuses false green pass |
| `lerobot/pusht` 80/20 shared-MP4 split | `lerobot` (`v3.0`) | 165 train / 41 test | `1.78s` | `exit 0` (`PASS`) | `overlap_count: 0`, `adjacent_count: 1` at exact rational tick; zero shared-MP4 false positives |
| `lerobot/pusht` `+0.5s` overlap injection | `lerobot` (`v3.0`) | 165 train / 41 test | `~1.8s` | `exit 1` (`cross_split_leakage`) | `overlap_count: 1` witness `[8877456882663421, 8879655905918973) / 4398046511104` s |
| `AI-Lab-Makerere/beans` (`27aa014ce09b`) | `hf-imagefolder` (auto) | 1,295 photos (`500×500`) | `79.98s` | `exit 0` (`--fail-under 80`) | `quality: 85.11` (`good`), 802 `image_noise` warnings, 0 cross-split leakage |
| `AI-Lab-Makerere/beans` (`27aa014ce09b`) | `fiftyone` (auto) | 1,295 photos (`500×500`) | `85.21s` | `exit 0` (`--fail-under 80`) | **100% score & issue parity** with `hf-imagefolder` (`85.11`, 802 warnings, 0 leakage) |
| `beans` 262-photo JPEG re-encode (`q=80`) | `hf-imagefolder` (auto) | 133 train / 129 test | `17.72s` | `exit 1` (`cross_split_leakage`) | Distinct SHA-256 (`0ed3b178...` vs `cc321246...`), caught by 64-bit dHash (`distance: 0`) |

---

## Case 1: Robotics — `lerobot/pusht` (LeRobot v3.0, MIT)

- **Source:** `https://huggingface.co/datasets/lerobot/pusht` at commit
  `7628202a2180972f291ba1bc6723834921e72c19` (7.31 MB total, 206 episodes, 25,650 frames, all
  episodes packed into one shared `videos/observation.image/chunk-000/file-000.mp4`).
- **Source digest recorded by Datakeel:**
  `sha256:a122cac07396053205075f7d79e67a6ca42af934bbf89d2121ead4d3792896a3`.

### Findings

1. **Fail-closed single-split coverage (`exit 1`):** Upstream `meta/info.json` declares only
   `"splits": {"train": "0:206"}`. Datakeel verifies all `25,650/25,650` action rows (`0` missing
   actions) and exits `1` with `leakage_check_incomplete` (`insufficient_splits: 1`) so an
   unchecked split cannot masquerade as a passing CI leakage gate.
2. **Zero false positives on a shared MP4 container (`exit 0`, `1.78s`):** Splitting the same
   dataset into `"splits": {"train": "0:165", "test": "165:206"}` places both splits inside the
   exact same MP4 file. Datakeel converts binary container seconds to exact rational ticks without
   rounding and classifies the boundary between `episode-164` (`train`) and `episode-165` (`test`)
   at `8877456882663421 / 4398046511104` s (`2018.5s`) as **`adjacent`** (`overlap_count: 0`,
   `adjacent_count: 1`).
3. **Controlled `+0.5s` boundary overlap catch (`exit 1`):** Extending `episode-164`
   `videos/observation.image/to_timestamp` by `+0.5s` flips the gate to `exit 1`
   (`cross_split_leakage`, `overlap_count: 1`), emitting an exact `[start_tick, end_tick)` witness
   spanning the overlapping `0.5s` window.

### Reproduce locally (~10 seconds)

```bash
python3 - <<'PY'
import pathlib, urllib.request
sha = "7628202a2180972f291ba1bc6723834921e72c19"
root = pathlib.Path("/tmp/datakeel-pusht")
for rel in [
    "meta/info.json", "meta/stats.json", "meta/tasks.parquet",
    "meta/episodes/chunk-000/file-000.parquet",
    "data/chunk-000/file-000.parquet",
    "videos/observation.image/chunk-000/file-000.mp4",
]:
    dest = root / rel
    dest.parent.mkdir(parents=True, exist_ok=True)
    urllib.request.urlretrieve(f"https://huggingface.co/datasets/lerobot/pusht/resolve/{sha}/{rel}", dest)
PY

# 1. Upstream single-split check -> exit 1 (leakage_check_incomplete)
uvx --with pyarrow datakeel audit /tmp/datakeel-pusht --format lerobot --fail-on-leakage --json

# 2. Switch meta/info.json splits to {"train": "0:165", "test": "165:206"} -> exit 0 (adjacent=1, overlap=0)
python3 -c 'import json, pathlib; p = pathlib.Path("/tmp/datakeel-pusht/meta/info.json"); d = json.loads(p.read_text()); d["splits"] = {"train": "0:165", "test": "165:206"}; p.write_text(json.dumps(d, indent=2))'
uvx --with pyarrow datakeel audit /tmp/datakeel-pusht --format lerobot --fail-on-leakage --json
```

---

## Case 2: Computer Vision — `AI-Lab-Makerere/beans` (HF `imagefolder` vs FiftyOne parity, MIT)

- **Source:** `https://huggingface.co/datasets/AI-Lab-Makerere/beans` at commit
  `27aa014ce09b193e1a6f58112d4a66e0eddb69c5` (1,295 real 500×500 smartphone leaf photos across
  `train: 1034`, `validation: 133`, `test: 128`, 3 balanced disease classes).

### Findings

1. **Exact adapter parity (`hf-imagefolder` vs `fiftyone`):** Converting the exact same 1,295 photos
   into a standard Hugging Face `imagefolder` tree (`{split}/metadata.jsonl`) and a standard
   `FiftyOneDataset` export (`metadata.json` + `samples.json`) produces **identical** auto-detected
   quality scores (`85.11/100`, grade `good`), **identical** five-dimension scores
   (`annotation: 100.0`, `consistency: 100.0`, `distribution: 100.0`, `uniqueness: 100.0`,
   `completeness: 40.44`), **identical** `803` issues (`802` `image_noise` warnings from high-frequency
   outdoor foliage / JPEG impulse artifacts exceeding `0.003` + `1` `completeness_below_target`),
   and **0** cross-split leakage pairs—with zero `datasets`, `pyarrow`, or `fiftyone` dependency.
2. **Perceptual dHash catches re-encoded JPEG leakage (`exit 1`):** Saving one real training image
   (`angular_leaf_spot_val.0.jpg`, SHA-256 `0ed3b17803cc701f...`) into `test/` at JPEG quality 80
   yields a completely different SHA-256 (`cc3212469dace95b...`). Exact-hash scripts miss it;
   Datakeel flags `cross_split_leakage` (`exit 1`) in `17.72s` across 262 real photos via
   `kind: "image"` (`64-bit dHash Hamming distance <= 8`, measured `distance: 0`).

### Reproduce the re-encoded JPEG leakage test locally

```bash
# After extracting data/validation.zip -> /tmp/beans/train and data/test.zip -> /tmp/beans/test
# with standard metadata.jsonl files, re-encode one training image into test/ at JPEG quality 80:
uvx datakeel audit /tmp/beans --fail-on-leakage --fail-under 80 --json
```

Pair this CLI command directly with [`action.yml`](../action.yml) (see
[GitHub Action guide](GITHUB_ACTION.md)) to enforce the same checks automatically on every PR.
