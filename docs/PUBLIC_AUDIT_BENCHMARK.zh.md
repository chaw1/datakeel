# 公开数据集可复现审计实测报告（CV 与 LeRobot）

[English](PUBLIC_AUDIT_BENCHMARK.md) · [GitHub Action](GITHUB_ACTION.zh.md) · [LeRobot 审计](EPISODE_AUDIT.md) · [5 分钟交付案例](DATASET_DELIVERY.zh.md)

本报告记录 `datakeel audit` 在两份 MIT 协议公开 Hugging Face 数据集上的真实运行实测——一份具身智能
LeRobot v3.0 数据集（`lerobot/pusht`）与一份真实场景计算机视觉数据集（`AI-Lab-Makerere/beans`）。
本仓库不提交任何第三方样本数据，所有数字均可通过下方固定 commit SHA 的命令独立复现。

**实测环境：** macOS arm64、Python 3.12、进程内隔离 SQLite 工作区、零外部数据库、零模型 API Key、
已启用 `datakeel-accel`。耗时数据为该硬件上的实测工作点，不代表跨硬件 SLA 保证。

## 实测总览

| 公开数据集（固定 HF commit） | 识别格式 | 规模 | 实测耗时 | 门禁退出码 | 核心实测证据 |
| --- | --- | ---: | ---: | --- | --- |
| `lerobot/pusht`（`7628202a2180`）上游原样 | `lerobot`（`v3.0`） | 206 分集 / 25,650 帧 | 热运行 `1.8s` | `exit 1`（`leakage_check_incomplete`） | 上游仅含 `train`（`0:206`）；0 缺失动作；拒绝把未覆盖划分伪装成通过 |
| `lerobot/pusht` 80/20 共享 MP4 切分 | `lerobot`（`v3.0`） | 165 train / 41 test | `1.78s` | `exit 0`（`PASS`） | `overlap_count: 0`、`adjacent_count: 1`，精确有理数边界无共享 MP4 误报 |
| `lerobot/pusht` 注入 `+0.5s` 重叠 | `lerobot`（`v3.0`） | 165 train / 41 test | `~1.8s` | `exit 1`（`cross_split_leakage`） | 精确捕获 `overlap_count: 1`，见证区间 `[8877456882663421, 8879655905918973) / 4398046511104` s |
| `AI-Lab-Makerere/beans`（`27aa014ce09b`） | `hf-imagefolder`（自动） | 1,295 张实拍图（`500×500`） | `79.98s` | `exit 0`（`--fail-under 80`） | 质量总分 `85.11`（`good`），检出 802 条 `image_noise` 告警，0 跨划分泄漏 |
| `AI-Lab-Makerere/beans`（`27aa014ce09b`） | `fiftyone`（自动） | 1,295 张实拍图（`500×500`） | `85.21s` | `exit 0`（`--fail-under 80`） | 与 `hf-imagefolder` **分数与告警 100% 一致**（`85.11`、802 条告警、0 泄漏） |
| `beans` 262 张图重编码 JPEG（`q=80`） | `hf-imagefolder`（自动） | 133 train / 129 test | `17.72s` | `exit 1`（`cross_split_leakage`） | SHA-256 完全不同（`0ed3b178...` vs `cc321246...`），64 位 dHash 精准拦截（`distance: 0`） |

---

## 案例一：具身智能 — `lerobot/pusht`（LeRobot v3.0，MIT）

- **数据来源：** `https://huggingface.co/datasets/lerobot/pusht`，固定提交
  `7628202a2180972f291ba1bc6723834921e72c19`（全量仅 7.31 MB，206 个分集、25,650 帧，
  全部分集打包在同一个共享视频 `videos/observation.image/chunk-000/file-000.mp4` 中）。
- **Datakeel 记录的索引摘要：**
  `sha256:a122cac07396053205075f7d79e67a6ca42af934bbf89d2121ead4d3792896a3`。

### 实测结论

1. **单划分防静默放过（`exit 1`）：** 上游 `meta/info.json` 仅声明 `"splits": {"train": "0:206"}`。
   Datakeel 校验全部 `25,650/25,650` 条动作行（0 缺失）后，仍以 `exit 1` 报
   `leakage_check_incomplete`（`insufficient_splits: 1`），防止 CI 对未划分数据误亮绿灯。
2. **共享 MP4 零误报（`exit 0`，`1.78s`）：** 将同一数据集按 `"train": "0:165", "test": "165:206"`
   划分后，训练集与测试集指向同一个 MP4 文件。普通文件哈希会直接误报整包泄漏；Datakeel 将容器时间戳
   无损转换为精确有理数 tick，判定 `episode-164`（`train`）与 `episode-165`（`test`）在
   `8877456882663421 / 4398046511104` s（`2018.5s`）处仅为**紧邻边界（`adjacent`）**，
   输出 `overlap_count: 0`、`adjacent_count: 1` 并通过门禁。
3. **注入 `+0.5s` 边界重叠即时拦截（`exit 1`）：** 将 `episode-164` 的
   `videos/observation.image/to_timestamp` 延长 `+0.5s` 后，门禁立即以 `exit 1` 拦截
   （`cross_split_leakage`、`overlap_count: 1`），并给出精确的 `0.5s` 重叠 tick 见证。

### 本地复现命令（约 10 秒）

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

# 1. 原样单划分检查 -> exit 1 (leakage_check_incomplete)
uvx --with pyarrow datakeel audit /tmp/datakeel-pusht --format lerobot --fail-on-leakage --json

# 2. 将 meta/info.json 设为 80/20 切分 -> exit 0 (adjacent=1, overlap=0)
python3 -c 'import json, pathlib; p = pathlib.Path("/tmp/datakeel-pusht/meta/info.json"); d = json.loads(p.read_text()); d["splits"] = {"train": "0:165", "test": "165:206"}; p.write_text(json.dumps(d, indent=2))'
uvx --with pyarrow datakeel audit /tmp/datakeel-pusht --format lerobot --fail-on-leakage --json
```

---

## 案例二：计算机视觉 — `AI-Lab-Makerere/beans`（HF `imagefolder` 与 FiftyOne 一致性实测，MIT）

- **数据来源：** `https://huggingface.co/datasets/AI-Lab-Makerere/beans`，固定提交
  `27aa014ce09b193e1a6f58112d4a66e0eddb69c5`（1,295 张真实手机拍摄 500×500 叶片病害照片，
  `train: 1034`、`validation: 133`、`test: 128`，3 类均衡）。

### 实测结论

1. **零依赖双生态格式 100% 对齐：** 将同一批 1,295 张图片分别组织为标准 Hugging Face
   `imagefolder`（`{split}/metadata.jsonl`）与标准 `FiftyOneDataset` 导出目录
   （`metadata.json` + `samples.json`），在不安装 `datasets`、`pyarrow` 或 `fiftyone` 的前提下，
   `datakeel audit` 自动识别两种格式并给出**完全一致**的结果：质量总分 `85.11/100`（`good`），
   五维得分（`annotation: 100.0`、`consistency: 100.0`、`distribution: 100.0`、
   `uniqueness: 100.0`、`completeness: 40.44`），共 `803` 条告警（802 条户外高频叶片纹理与
   JPEG 脉冲噪点 `image_noise` 告警 + 1 条 `completeness_below_target`），跨划分泄漏为 `0`。
2. **重编码 JPEG 视觉近重复捕获（`exit 1`）：** 取一张真实训练图（`angular_leaf_spot_val.0.jpg`，
   SHA-256 `0ed3b17803cc701f...`）按 JPEG `quality=80` 重编码放入 `test/`，其字节 SHA-256 变为
   `cc3212469dace95b...`（纯哈希脚本完全漏检）。Datakeel 在 262 张真实照片上耗时 `17.72s`
   以 `exit 1` 拦截（`cross_split_leakage`），通过 64 位 dHash（`kind: "image"`，`distance: 0`）
   精确定位该泄漏对。

### 本地复现命令

```bash
# 将 data/validation.zip 解压至 /tmp/beans/train、data/test.zip 解压至 /tmp/beans/test
# 生成标准 metadata.jsonl 并注入 1 张 quality=80 重编码 JPEG 后运行：
uvx datakeel audit /tmp/beans --fail-on-leakage --fail-under 80 --json
```

配合仓库根目录的 [`action.yml`](../action.yml)（见 [GitHub Action 指南](GITHUB_ACTION.zh.md)），
即可在每次 PR 自动执行同款离线质量与防泄漏门禁。
