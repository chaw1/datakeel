# GitHub Action：数据集审计与交付验包门禁

[English](GITHUB_ACTION.md) · [5 分钟交付案例](DATASET_DELIVERY.zh.md) · [LeRobot 审计](EPISODE_AUDIT.md) · [离线发布验签](RELEASE_EVIDENCE.md)

仓库根目录自带组合式 GitHub Action（`action.yml`），可在 PR 或发布流水线中零外部服务离线运行
`datakeel audit` 与 `datakeel reconcile`，将结构化 Markdown 报告写入 `GITHUB_STEP_SUMMARY`，
并可选维护一条固定锚点的 PR 评论（`<!-- datakeel-ci-report -->`）。

## 快速接入：在你的仓库里第一次运行

在你的仓库添加 `.github/workflows/dataset-gate.yml`：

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
        uses: chaw1/datakeel@v0.30.0 # 或换成你审阅过的提交 SHA
        with:
          path: data/batch.jsonl # 相对你的仓库根目录
          version: '0.29.0' # 实际运行的 PyPI 已发布版本
```

怎么看结果：

- **路径。** `path`、`baseline`、`report-path`、`json-path` 都相对你的仓库根目录，如上例。Action
  从它自己的检出目录启动运行器，你仓库里的 `scripts/` 目录不会干扰它。
- **结果。** 门禁不通过时步骤失败。`steps.datakeel.outputs.exit-code` 为 `0`（门禁通过）、`1`
  （数据未过门禁，步骤摘要写明原因）或 `2`（没有审计：输入有误、版本装不上，或该版本没有某个输入项）。
  设置了 `baseline` 时还要看 `steps.datakeel.outputs.recheck`：`not-comparable` 即使退出码为 `0`
  也不算通过；设 `fail-on-new: 'true'` 会让步骤失败。
- **版本。** 步骤摘要最后一行写明实际运行的 Datakeel：固定的 PyPI 版本、最新版（未设 `version`），
  或 `source: local` 时任务里已安装的副本（可能是未发布构建）。已发布的 0.29.0 没有 `baseline`、
  `fail-on-new`、`leakage-only`，用它时这些输入会让步骤以退出码 `2` 停止并说明原因。
- **运行环境与评论。** 运行器需要 `python3` 3.9 及以上，GitHub 托管运行器自带。除非设
  `comment-on-pr: 'true'` 并授予 `pull-requests: write`，否则不发 PR 评论。

Action 标签选择运行器版本。复验前请在任务中安装 v0.30.0 的发布 wheel，设置 `source: local` 使用该 CLI。
请将 `report-path` 和 `json-path` 放在数据集外的独立输出目录，分别指向不同的普通文件。
输入数据、清单、基线回执、证明和信任文件均不能用作输出。

### 推送前离线演练

在本仓库检出目录执行 `uv sync` 后，下面的命令在一个自带 `scripts/` 包的虚构工作区里运行 Action
步骤，不访问网络：

```bash
DK="$PWD"; WS="$(mktemp -d)"; mkdir -p "$WS/data" "$WS/scripts"
cp docs/samples/recheck-batch-1.jsonl "$WS/data/batch.jsonl"
touch "$WS/scripts/__init__.py"; echo 'raise SystemExit(97)' > "$WS/scripts/ci_action_runner.py"
(cd "$WS" && PATH="$DK/.venv/bin:$PATH" GITHUB_ACTION_PATH="$DK" INPUT_SOURCE=local \
  INPUT_PATH=data/batch.jsonl GITHUB_OUTPUT=outputs.txt GITHUB_STEP_SUMMARY=summary.md \
  python3 "$DK/scripts/ci_action_runner.py" >/dev/null
  echo "exit $?"; cat outputs.txt; tail -n 1 summary.md)
```

预期 `exit 1`（样例有两对跨划分重复）、`passed=false`、`exit-code=1`、工作区内的
`report-path=datakeel-report.md`，最后一行写明 `source: local`。若出现 `exit 97`，说明运行的是工作区
自己的 `scripts/`。把你自己的文件放进 `data/` 即可用自己的数据演练。

## CV 与表格数据集门禁

当 PR 引入跨划分重复（SHA-256 精确哈希、dHash 视觉近重复、归一化文本近重复或组键泄漏）或质量分
低于阈值时阻断合并：

```yaml
      - uses: chaw1/datakeel@v0.30.0
        with:
          path: ./datasets/warehouse
          format: auto # auto | images | coco | yolo | jsonl | csv | parquet | fiftyone | hf-imagefolder
          fail-on-leakage: 'true'
          fail-under: '80'
```

如需同时维护一条固定 PR 评论，加上 `comment-on-pr: 'true'` 并授予 `pull-requests: write`。

## 生态零依赖互通：FiftyOne 与 Hugging Face `imagefolder`

`datakeel audit` 无需安装 `fiftyone`、`datasets` 或 `pyarrow`，纯标准库离线直读两类主流生态目录：

- **`--format fiftyone`**（或 `format: auto`）：直接读取标准 `FiftyOneDataset` 导出目录
  （`metadata.json` + `samples.json` + 相对路径图片），解析划分标签（`train`、`val` /
  `validation`、`test`）、`Group` 分组键、`Classification` / `Classifications` 分类标签以及
  归一化 `Detections` 框（按实测图片尺寸换算并校验越界），送入 Datakeel 原生质检与防泄漏引擎。
- **`--format hf-imagefolder`**（或 `format: auto`）：直接读取 Hugging Face `imagefolder`
  目录结构（`train/metadata.jsonl`、`validation/metadata.jsonl`、`val/metadata.jsonl`、
  `test/metadata.jsonl`），同时兼容通用 `file_name` + `label`/`labels` 与 Datakeel 自身无损导出的
  `labels_json` / `boxes_json` 格式。

## 具身智能 / LeRobot v2.1 与 v3.0 多相机分集门禁

对多相机 LeRobot 数据集执行跨划分时间戳重叠检查、共享 MP4 相邻防误报与相机时钟漂移审计：

```yaml
      - uses: chaw1/datakeel@v0.30.0
        with:
          path: ./episodes
          format: lerobot
          episode-sidecar: sidecar.json # 可选 SHA-256 绑定 sidecar 索引
          install-pyarrow: 'true' # 读取 Parquet 分片或 Parquet 版 LeRobot 时开启
          fail-on-leakage: 'true'
```

## 离线交付包与 Ed25519 DSSE 验签门禁

在下游拉取或启动训练前，离线验证交付归档（`v1.0.0.tar.gz` 或解压目录）的六类一致性与签名证明：

```yaml
      - uses: chaw1/datakeel@v0.30.0
        with:
          mode: reconcile
          path: ./releases/v1.0.0.tar.gz
          attestation: ./releases/v1.0.0.sidecar
          trust: ./policy/trust.json
          expect-release: rel_2026_01
```

## 用上一份回执复验重交批次

把第一次运行的 `json-path` 文件当作保密基线保存（例如放在工作流可读的私有位置），再按内容比对重交批次。问题按内容指纹定身份，改文件名或调整行序都不会让问题消失。状态与限制见[重交复验](RECHECK.zh.md)。需要带 `audit --baseline` 的 Datakeel 版本（v0.30.0 或更高版本）。没有该参数的已发布版本会让步骤以退出码 `2` 停止并说明原因。

```yaml
      - uses: chaw1/datakeel@v0.30.0
        with:
          source: local
          path: ./incoming/batch-2.jsonl
          baseline: ./private/receipt-1.json
          fail-on-leakage: 'true' # 仍拦截所有跨划分问题
          fail-on-new: 'true' # 另外拦截新增问题和无法比较的回执
```

`fail-on-new` 只增加门禁，不放宽 `fail-on-leakage`；Action 中 `fail-on-leakage` 默认为 `'true'`。如果在处理已知问题期间只想拦新增问题，需要显式设置 `fail-on-leakage: 'false'`，并在评审记录中写明。

## 输入与输出参数

| 输入项 | 默认值 | 说明 |
| --- | --- | --- |
| `mode` | `audit` | `audit`（数据质检与防泄漏）或 `reconcile`（交付包与签名核验） |
| `path` | *（必填）* | 本地数据集目录、清单文件或交付包路径 |
| `format` | `auto` | `auto`、`images`、`coco`、`yolo`、`jsonl`、`csv`、`parquet`、`lerobot`、`fiftyone`、`hf-imagefolder` |
| `fail-on-leakage` | `'true'` | 存在跨划分泄漏或划分覆盖不全时返回退出码 `1`（`audit` 模式） |
| `fail-under` | `''` | 0–100 质量分底线（`audit` 模式；`lerobot` 不支持） |
| `leakage-only` | `'false'` | 只查跨划分泄漏，跳过图片质量评分（`audit` 模式；不能与 `fail-under` 或 `lerobot` 同用；需要带 `--leakage-only` 的 Datakeel 版本） |
| `episode-sidecar` | `''` | 相对根目录的 SHA-256 绑定分集索引（`lerobot`） |
| `baseline` | `''` | 上一次 `audit --json` 回执，按内容比对（`audit` 模式；不支持 `lerobot`）。回执须与数据同等保密 |
| `fail-on-new` | `'false'` | 配合 `baseline`：出现新增问题（`new_findings`）或回执无法比较（`recheck_not_comparable`）时返回 `1`。不放宽 `fail-on-leakage` |
| `install-pyarrow` | `'false'` | 通过 `uvx --with pyarrow` 按需安装 `pyarrow` |
| `manifest` | `MANIFEST.json` | 交付清单路径（`reconcile` 模式） |
| `attestation`、`trust`、`expect-release` | `''` | 离线 Ed25519 DSSE sidecar 验签参数（`reconcile` 模式） |
| `version` / `source` | `latest` / `pypi` | `version` 固定实际运行的 PyPI 已发布版本（如 `0.29.0`；`latest` 为运行时的最新版）。`source: local` 改用任务里已安装的 `datakeel`，忽略 `version` |
| `write-summary` / `comment-on-pr` | `'true'` / `'false'` | 写入 `GITHUB_STEP_SUMMARY` 以及/或维护单条固定锚点 PR 评论 |
| `report-path` / `json-path` | `datakeel-report.md` / `.json` | 输出 Markdown 与 JSON 报告路径 |

**输出项：** `passed`（仅当门禁退出码为 `0` 时为 `true`）、`exit-code`（`0` 门禁通过、`1` 门禁拦截、
`2` 没有审计：输入有误、版本装不上或该版本没有某个输入项）、`recheck`（设置 `baseline` 时为
`comparable` 或 `not-comparable`，否则为空）、`report-path` 与 `json-path`。Action 输入项本身非法
（如 `mode: bogus`）时，步骤在运行 Datakeel 前以退出码 `2` 停止，不设置任何输出。

## 报告

- 每次运行只报告本次结果。CLI 先把 Markdown 写到私有临时文件，审计跑完（退出码 `0` 或 `1`）时 Action 才把它复制到 `report-path`；否则步骤摘要、`report-path` 和 PR 评论显示本次的错误。运行前不删除任何已有文件，`report-path` 与 `json-path` 在运行后被覆盖。
- 两个输出不会覆盖输入。`report-path` 与 `json-path` 指向同一文件，或任一指向 `path` 本身、`baseline`/`attestation`/`trust` 文件、`path` 文件夹内并非 Datakeel 上次写出的已有文件时，步骤以退出码 `2` 停止，不写任何报告或输出。Action 在运行 Datakeel 前检查一次，写回前再检查一次。上次运行留在该文件夹内的报告与回执照常替换，其他位置照旧覆盖。
- 审计报告按问题代码分组（数量加 3 个例子），泄漏对最多列 20 条，`json-path` 保留全部明细。坏标注逐行列出，带清单或标签文件、标注 ID 或行号。
- 验包报告只在六类全部通过时显示 `delivery_review`，并注明它是发送方的声明：核对了版本与划分计数，未重算泄漏。
- PR 评论请求失败只记一条警告，不改变 `passed` 与 `exit-code`。
- 每份报告最后一行写明 Action 请求的 Datakeel CLI：固定的 PyPI 版本、PyPI 最新版，或任务里已安装的 `source: local` 副本。
- 设置 `baseline` 后，报告增加“Compared with baseline”一节，分仍在、这次不再出现、新出现、无法比较列出问题，带样本 ID、划分和下一步。只显示样本 ID 与 12 位指纹前缀，从不显示内容。“这次不再出现”不等于已修复；无法比较时绝不显示为通过。短文本或可猜测的文本能用指纹验证，所以不要把 `json-path` 回执放进公开产物，公开仓库建议设 `comment-on-pr: 'false'`。

## 安全边界

- 所有输入参数均通过 `env:` 传递给 `scripts/ci_action_runner.py`，`run:` 脚本中不直接拼接任何 `${{ inputs.* }}`。
- 运行器按文件路径从 Action 自己的检出目录启动，不设置 `PYTHONPATH`：它不会导入你工作区里的任何代码，Datakeel 按你请求的发布版本（或你的 `source: local` 安装）运行。
- 数据集读取全程通过 `O_NOFOLLOW` 描述符限定在 `path` 根目录内，遇到软链接、父目录穿越（`..`）或远程 URI 立即以退出码 `2` 拒绝。
