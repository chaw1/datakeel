# GitHub Action：数据集审计与交付验包门禁

[English](GITHUB_ACTION.md) · [5 分钟交付案例](DATASET_DELIVERY.zh.md) · [LeRobot 审计](EPISODE_AUDIT.md) · [离线发布验签](RELEASE_EVIDENCE.md)

仓库根目录自带组合式 GitHub Action（`action.yml`），可在 PR 或发布流水线中零外部服务离线运行
`datakeel audit` 与 `datakeel reconcile`，将结构化 Markdown 报告写入 `GITHUB_STEP_SUMMARY`，
并可选维护一条固定锚点的 PR 评论（`<!-- datakeel-ci-report -->`）。

## 快速接入：CV 与表格数据集门禁

在目标仓库添加 `.github/workflows/dataset-gate.yml`，当 PR 引入跨划分重复（SHA-256 精确哈希、
dHash 视觉近重复、归一化文本近重复或组键泄漏）或质量分低于阈值时自动阻断合并：

```yaml
name: Dataset quality gate
on: [pull_request]

permissions:
  contents: read
  pull-requests: write # 仅在开启 comment-on-pr 时需要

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
      - uses: chaw1/datakeel@main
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
      - uses: chaw1/datakeel@main
        with:
          mode: reconcile
          path: ./releases/v1.0.0.tar.gz
          attestation: ./releases/v1.0.0.sidecar
          trust: ./policy/trust.json
          expect-release: rel_2026_01
```

## 输入与输出参数

| 输入项 | 默认值 | 说明 |
| --- | --- | --- |
| `mode` | `audit` | `audit`（数据质检与防泄漏）或 `reconcile`（交付包与签名核验） |
| `path` | *（必填）* | 本地数据集目录、清单文件或交付包路径 |
| `format` | `auto` | `auto`、`images`、`coco`、`yolo`、`jsonl`、`csv`、`parquet`、`lerobot`、`fiftyone`、`hf-imagefolder` |
| `fail-on-leakage` | `'true'` | 存在跨划分泄漏或划分覆盖不全时返回退出码 `1`（`audit` 模式） |
| `fail-under` | `''` | 0–100 质量分底线（`audit` 模式；`lerobot` 不支持） |
| `episode-sidecar` | `''` | 相对根目录的 SHA-256 绑定分集索引（`lerobot`） |
| `install-pyarrow` | `'false'` | 通过 `uvx --with pyarrow` 按需安装 `pyarrow` |
| `manifest` | `MANIFEST.json` | 交付清单路径（`reconcile` 模式） |
| `attestation`、`trust`、`expect-release` | `''` | 离线 Ed25519 DSSE sidecar 验签参数（`reconcile` 模式） |
| `version` / `source` | `latest` / `pypi` | 固定 PyPI 版本（如 `0.28.0`），或设为 `source: local` 使用当前环境已安装的 `datakeel` |
| `write-summary` / `comment-on-pr` | `'true'` / `'false'` | 写入 `GITHUB_STEP_SUMMARY` 以及/或维护单条固定锚点 PR 评论 |
| `report-path` / `json-path` | `datakeel-report.md` / `.json` | 输出 Markdown 与 JSON 报告路径 |

**输出项：** `passed`（`true` / `false`）、`exit-code`（`0` 通过、`1` 门禁拦截、`2` 输入非法）、
`report-path` 与 `json-path`。

## 安全边界

- 所有输入参数均通过 `env:` 传递给 `scripts/ci_action_runner.py`，`run:` 脚本中不直接拼接任何 `${{ inputs.* }}`。
- 数据集读取全程通过 `O_NOFOLLOW` 描述符限定在 `path` 根目录内，遇到软链接、父目录穿越（`..`）或远程 URI 立即以退出码 `2` 拒绝。
