# LeRobot 分集区间与多相机时钟审计

`datakeel audit ROOT --format lerobot` 检查两个 split 是否用到同一来源、同一轨道、同一时钟上的同一段时间。例如 train 使用 `[0,11)`、test 使用 `[10,20)`，两者共享 `[10,11)`。两个 episode 也可以共用一个 MP4，在 16.1 秒首尾相接，重叠数为零。

```sh
datakeel audit ./robot-dataset --format lerobot --json
datakeel audit ./robot-dataset --format lerobot --fail-on-leakage --report audit.md
datakeel audit ./episode-demo --format lerobot --episode-sidecar index.json --json
```

输出默认是 Markdown。`--json` 将明细写到标准输出，`--report PATH` 另存 Markdown。读取和计算全部在本地进行。CLI 将 delivery 的受限读取器返回的冻结模型交给 training 的纯规则，无需配置数据库、Hub、GPU 或解码器。

## 选择原生目录

版本取自 `meta/info.json` 的 `codebase_version`。本地数据集身份取根目录名，`source_version` 是带路径和长度的原生元数据 SHA-256。它覆盖 info 和 episode 索引，v2.1 还覆盖 task 字典。数据分片中的动作值和视频字节不在这个摘要的覆盖范围内。

| 版本 | 读取与核验 | 可以解释的时间 |
| --- | --- | --- |
| `v2.1` | 从 `meta/episodes.jsonl` 和 `meta/tasks.jsonl` 读取身份、任务、长度。按固定模板检查每个 episode 的 `data/chunk-NNN/episode_NNNNNN.parquet` 和每路 `videos/chunk-NNN/KEY/episode_NNNNNN.mp4`。有 PyArrow 时再核对数值行 | 帧序号按声明 FPS 换算的 episode 局部时间，`clock_kind=logical` |
| `v3.0` | 只从 `meta/episodes/chunk-NNN/file-NNN.parquet` 投影索引。核对 data chunk/file、全局 `dataset_from_index/to_index`、长度、连续覆盖和引用分片的行数。相机各自连接 `videos/KEY/chunk-NNN/file-NNN.mp4` 和自己的 from/to 时间 | 同一 MP4 上的容器坐标，`clock_kind=container`。两个相机各有自己的范围 |

两版均读取 info 中的 split 半开 episode 编号范围。重叠分配、越界范围、重复身份、无效区间、文件缺失都会终止。未分配的 episode 计入覆盖缺口。原生数值读取投影 `index/episode_index/frame_index/task_index` 和已声明的 `action`，逐行核对身份、顺序和任务范围。动作向量为空、含 null 或非有限值时，该帧计一次缺失。

v3 浮点秒用存储值的精确二进制分数表示，同一端点不经过毫秒或纳秒取整。相隔一个可表示浮点值的两端仍会区分，接近编码精度的交叠应结合原始记录复核。报告中的 FPS 来自声明。相机曝光时刻、实际媒体时长和标定有效性需要源方证据。

v3 需在运行 Datakeel 的 Python 环境安装可选读取器，可用 `uv pip install pyarrow` 或 `python -m pip install pyarrow`。v2.1 缺少该包时仍检查 JSON 元数据、数据与媒体文件存在性，在 `precision` 标明帧序、行边界、动作未核验。v2.0、其它版本、其它路径模板和远程地址均不支持。格式依据为固定版本的 [v2.1 元数据](https://huggingface.co/datasets/lerobot/pusht/blob/6e1d9c95aaf8abb19342e723935b6af7c54b5903/meta/info.json)与 [v3.0 元数据](https://huggingface.co/datasets/lerobot/pusht/blob/b1c3ecbae7f244acc039a3dbc255a00dad1372b9/meta/info.json)。

## 生成一个有 1 tick 交叠的中立清单

以下示例从空目录生成两个 JSON 文件。仅选中 `--episode-sidecar` 时才使用这个入口。入口和分片路径都相对于 ROOT，可以独立于原生目录使用。

```sh
python - <<'PY'
import hashlib
import json
from pathlib import Path

root = Path("episode-demo")
root.mkdir()
identity = {"dataset_id": "demo", "source_version": "r1"}
episodes = []
for name, split, lo, hi in [("e0", "train", "0", "11"), ("e1", "test", "10", "20")]:
    track = {
        "source_id": "recording-A", "track_id": "front", "clock_domain": "device-epoch-1",
        "clock_kind": "capture", "start_tick": lo, "end_tick": hi, "ticks_per_second": "1",
    }
    episodes.append({"episode_id": name, "split": split, "tracks": [track]})
shard = {"schema_version": "episode-shard-v1", **identity, "episodes": episodes}
raw = json.dumps(shard).encode("utf-8")
(root / "part.json").write_bytes(raw)
index = {
    "schema_version": "episode-index-v1", **identity,
    "shards": [{"path": "part.json", "sha256": hashlib.sha256(raw).hexdigest()}],
}
(root / "index.json").write_text(json.dumps(index), encoding="utf-8")
PY
datakeel audit ./episode-demo --format lerobot --episode-sidecar index.json --json > audit.json
jq '.witness_document' audit.json > witness.json
```

入口可选 `fps`。每个分片显式重复 dataset_id 和 source_version，按原始 UTF-8 字节核对 SHA-256。空分片、重复键、同名 episode、同段同名轨道、跨版本拼接及额外字段都会被拒绝。源方负责提供已核对的原录制身份、轨道、时钟域和版本。哈希能检测入口与分片间的内容变化，不能鉴定发布者，也不能从相似图像推导这些身份。中立模式完全使用 JSON，不导入 PyArrow，不打开媒体。资产和源 ID 是标签，只有分片引用会作为文件路径打开。

## 读懂见证和门禁

上述示例的 `overlap_count=1`。独立交换对象的完整形状如下，详细报告另用 `references[].witness_id` 连接双方原来的 episode、split 和时钟域。

```json
{
  "schema_version": "episode-witness-v1",
  "dataset_id": "demo",
  "source_version": "r1",
  "complete": true,
  "witnesses": [
    {"id":"w1","pair_id":"p1","asset_id":"e0","source_id":"recording-A","track_id":"front","clock_kind":"capture","start_tick":"10","end_tick":"11","ticks_per_second":"1","status":"overlap"},
    {"id":"w2","pair_id":"p1","asset_id":"e1","source_id":"recording-A","track_id":"front","clock_kind":"capture","start_tick":"10","end_tick":"11","ticks_per_second":"1","status":"overlap"}
  ]
}
```

- 三项时间均为十进制整数字符串。分母严格为正。不同 tick 率按精确有理数比较，见证以双方分母的最小公倍数表达。计算持续秒数用 `(end_tick - start_tick) / ticks_per_second`。
- `overlap` 的结束大于开始。`adjacent` 的两端都等于公共边界，持续时间为零。两种状态均输出同一 `pair_id` 的两行。不同源、不同轨道、相同 split 互不产生跨集交叠证据。
- `clock_kind` 可取 `capture/container/logical/unknown`。缺少可比时钟、来源、时间或 split 时，未知见证保留原时钟种类，`status=unknown`，三项时间及 `pair_id` 都是 JSON null。相同设备的不同时间域单独统计为不可比较。同源同轨声明复位或锚点倒退后，该时钟域不能用于跨段判定。
- `coverage_complete` 表示泄漏规则有足够的 split 和可核对坐标。`witnesses_truncated` 表示展示达到上限。`witness_document.complete` 同时要求覆盖充分、见证未裁剪。`overlap_count` 和 `adjacent_count` 始终是全量跨 split **轨道对**计数。一对 episode 若在两路均交叠，会贡献两对。
- 每行 ID 唯一，成对测量必须一致。交换模型拒绝多余字段、非法范围和超过上限的见证。`EpisodeWitnessDocument.read_bound` 读取外来文档时校验数据集及所选版本。传入按见证行 ID 解析好的授权轨道映射 `resolved_tracks`，还会逐行核验精确时间范围和双方时钟域。未给 `asset_id` 时用本地 episode ID。跨产品链接需要接收方已有的授权资产映射。

| 退出码 | 含义 |
| --- | --- |
| 0 | 生成报告。带 `--fail-on-leakage` 时，另要求跨集检查覆盖充分、重叠数为零 |
| 1 | 指定了泄漏门禁，发现交叠或覆盖不完整。结果在 `gate_failures` 分别列出 `cross_split_leakage`、`leakage_check_incomplete` |
| 2 | 输入、依赖、预算或参数错误。`--json` 仅输出 `error`，不发布新报告。`--fail-under`、通用 Parquet 列名与容量选项不能用于此 profile |

## 多相机脉冲、动作和标定

中立 episode 的 `camera_pairs` 可记录两台相机已确认一一对应的脉冲。轨道须在同一个 episode 的 `tracks` 中声明。脉冲以采集顺序给出，两套时钟须先换算到配对声明的 tick 单位。例如以下是 `camera_pairs` 中的一项。

```json
{"reference_track":"front","target_track":"wrist","ticks_per_second":"1000",
 "pulses":[{"reference_tick":"10","target_tick":"14"},
           {"reference_tick":"20","target_tick":"24"},
           {"reference_tick":"30","target_tick":"33"},
           {"reference_tick":"40","target_tick":"48"}]}
```

两路均为 capture 时，上例的 `matched_count=4`，target 减 reference 的中位偏移为 `"4"` ticks。去掉中位偏移后的绝对残差 P95、P99 均为 `"4"`，采用最近秩。负号表示 target 时钟读数更小。报告保留两路采集跨度和半 tick 中位数。两路均须严格递增且至少有两对脉冲。重复值、倒退、显式 `clock_reset`、时钟种类不符或锚点不足都会报告具体原因。脉冲偏移不用于自动搬移 episode 区间。未提供独立锚点、未配对帧总数或漂移模型时，无法据此给出曝光同步保证、丢帧率或漂移误差。

`quality` 列出声明 FPS、已检查动作行和缺失动作行数、标定未知轨道数及标定版本计数。中立清单可给每段提供 `length` 与 `missing_actions`，缺项保留为未检查。每条轨道可给 `calibration` 版本标识。RLDS 转换方可用 `termination` 显式区分 `terminal/truncated/invalid/unknown`。截断与缺标定分别进入各自的计数。实际内外参求解、末步动作掩码换算和 RLDS/TFDS 原生加载不在此读取器内。

## 资源边界与实测

| 对象 | 硬上限 |
| --- | --- |
| episode / 每段轨道 / 单份元数据文档 | 100,000 / 16 / 16 MiB |
| 中立入口与分片 | 最多 256 片，包含入口的原始 JSON 合计 128 MiB |
| 每段相机配对 / 每对脉冲 | 120 / 4,096 |
| 原生索引合计 / 数据帧 | 256 MiB / 5,000,000 帧 |
| Parquet footer / 单 row group / 单组所投影的列块 | 1 MiB / 128 MiB / 16 MiB |
| Parquet 单批 / 跨文件投影 | 每批至多 256 行及 1 MiB。声明与实际解码各累计至多 256 MiB |
| 交换见证 / 相机统计明细 | 各 256 行，计数继续累计 |

只打开根目录内的普通输入文件，拒绝远程地址、符号链接、路径逃逸和外置 Parquet 列块。读 footer 后先检查行数、列块大小、叶子值数量、数值宽度及列表偏移的物化预算。变长动作列表按一行可能容纳整组子值保守估算，预算不足时提前终止。各批限制在已检查的 row group 内，并核对实际解码字节数。底层 Arrow 解压、Python 对象、排序和 CLI 启动均占用额外内存。输入超限整次失败。输出裁剪优先保留交叠双方，再保留相邻双方及未知行。

扫描按来源、轨道、时钟域和种类分组，对起止端点排序，同一端点先移除结束段。每个新起点只需以活动总数减去本 split 的活动数，就能计入全部交叠。只有保留见证样例时才取出双方。10,000 段同区间、train/test 各一半，实得 **25,000,000** 对交叠。若每段各属一个 split，实得 **49,995,000** 对。两组均仅输出 256 行见证。

本机为 Apple M5 Pro、48 GiB、macOS 26.3.2 arm64、CPython 3.12.13。原生夹具用 PyArrow 26.0.1 生成并读取。以下规模基准均用本地生成的单轨相邻区间、交替 split，全量得到零重叠和 N−1 对相邻。每个规模启动独立进程，RSS 是进程峰值。

| 范围 | 50,000 段 | 100,000 段 | 两倍输入耗时比 |
| --- | --- | --- | ---: |
| 纯训练规则，三轮中位数 | 0.566 s / 148.97 MiB | 1.218 s / 262.75 MiB | 2.15× |
| 完整 CLI，第一轮 | 14.072 s / 344.14 MiB | 12.163 s / 452.05 MiB | 0.86× |
| 完整 CLI，第二轮 | 4.079 s / 325.95 MiB | 5.482 s / 450.70 MiB | 1.34× |

纯规则计时从冻结模型生成完毕开始，RSS 包含模型。完整 CLI 计时包括启动、每片 10,000 段的 JSON 读取和哈希核对、扫描、门禁和 JSON 输出，排除造数。第一轮同机并发负载有波动。三组实测均在 3.5× 的目标内。

```sh
uv run python -m tests.training.test_episode_scale 50000
uv run python -m tests.training.test_episode_scale 100000
uv run pytest tests/cli/test_episode_audit_scale.py -q -s
```

原生布局、字段投影、输入预算、见证契约、时钟正反例与 CLI 退出码的回归可用以下命令复核。测试使用临时目录中的生成数据。视频仅校验本地引用与存在性。

```sh
uv run pytest tests/delivery/test_episode_*.py tests/training/test_episode_*.py \
  tests/cli/test_episode_audit*.py tests/cli/test_audit_cli.py -q
```

本次交付的快速门禁通过 161 项测试，包括已有 audit CLI 回归。Ruff 检查和格式、Pyright、源码规模、存储行边界、公开工作树扫描及五项 import 合同均通过。上面的可运行示例已与文档中的完整交换 JSON 逐字段比对。全仓门禁留在 Wave 7 主干集成时执行。
