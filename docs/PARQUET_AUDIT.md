# 用 `datakeel audit` 审计本地 Parquet

用 `--format parquet` 选择一个本地 `.parquet` 文件或分片目录。文本记录和图片引用都进入与 JSONL 相同的质量评分、跨 split 泄漏检查和 CI 门禁。审计使用临时 SQLite 数据库，结束后自动清理。

```bash
datakeel audit samples.parquet --format parquet --json
datakeel audit ./shards --format parquet --text-column body --split-column fold \
  --label-column category --group-column subject --fail-on-leakage --json
datakeel audit ./images.parquet --format parquet --path-column image_file \
  --max-records 5000 --max-decoded-bytes 33554432 --report audit.md
```

PyArrow 是用户可选安装的本地读取器。只有选择 Parquet 后才会加载。在运行 Datakeel 的 Python 环境中可用 `python -m pip install pyarrow` 安装，或用 `uv pip install pyarrow` 安装到项目虚拟环境。已有本地 wheel 也可离线安装。审计本身只打开本地文件，无需 Hub 账号或云存储凭证。

## 列和样本身份

| 审计字段 | 默认列 | 改名选项 | 取值 |
| --- | --- | --- | --- |
| 内联文本 | `text` | `--text-column NAME` | UTF-8 字符串，允许空字符串，拒绝 null |
| 图片引用 | `path` | `--path-column NAME` | 相对于该分片所在目录的本地图片路径 |
| 数据划分 | `split` | `--split-column NAME` | `train`、`val`、`test` 或 null |
| 标注 | `label` | `--label-column NAME` | 字符串或 null |
| 分组 | `group` | `--group-column NAME` | 字符串或 null |

每个分片选择一个内容列。默认要求 schema 中恰好存在 `text`、`path` 之一；两者共存时，用一个内容列选项明确选择。可选列按规范名自动选取，显式指定的列必须存在，每个源列只能承担一个角色。只接受顶层 `string` 或 `large_string` 列，可选列也可声明为 `null` 类型。未选列可以存储嵌套对象或二进制媒体；读取器只检查其 schema。嵌套字段选择器不受支持。

目录会递归查找 `.parquet` 文件，按相对于审计根目录的路径排序，再按文件原有行序读取。所有分片的完整 Arrow schema 必须一致，包括列名、顺序、类型和可空性；自定义元数据不参与比较。读取带有页面校验和的列时会验证校验和。

文本样本标识为 `分片相对路径#行号`，行号从 1 开始。Parquet、JSONL 和 CSV 的内联文本统一按 `text` 参与格式一致性评分，重新分片不会让行号影响该项分数。图片样本标识为规范化后的根目录相对路径。重复引用同一逻辑路径会报错，不同路径中的相同内容会进入原生重复检测。

单文件审计以文件所在目录为根，目录审计以所给目录为根。图片引用可以指向根内的子目录，不得逃出根目录。拒绝 URL、网络共享路径、外置 Parquet 列块和符号链接，包括目标路径的父级链接。若系统临时目录通过链接访问，请使用实际目录路径。

## 容量与退出码

| 选项 | 默认总上限 | 统计范围 |
| --- | ---: | --- |
| `--max-records` | 10,000 行 | 所有分片的总行数，包括未分配 split 的行 |
| `--max-decoded-bytes` | 67,108,864 字节（64 MiB） | 所有映射列的 UTF-8 值之和，包括路径和元数据字符串。null 计 0 字节 |

两个参数都接受正整数，恰好达到上限可以继续。读取器先检查分片声明的行数，再按最多 256 行投影读取。每批在转换为 Python 字符串之前检查剩余字节预算。超过任一上限即退出 2；`--json` 只返回错误，`--report` 文件也只在审计完成后写入。

| 退出码 | 含义 |
| --- | --- |
| 0 | 完成审计，指定的门禁通过 |
| 1 | 完成审计，质量低于 `--fail-under`，或触发 `--fail-on-leakage` |
| 2 | 输入、schema、路径、依赖或容量错误，无法给出完整评分 |

`split` 缺失或为 null 时，沿用现有审计的目录名推断。仍有未分配样本，或已分配样本覆盖的 split 少于两个时，`--fail-on-leakage` 返回 1，并在 `gate_failures` 中列出 `leakage_check_incomplete`。

字节预算约束映射列的值。Arrow 可能先解压一页或分配整批缓冲区；文件元数据、Python 对象、引用的图片字节和原生 QA 结果另占内存或临时磁盘。通过输入校验后，原生引擎保留样本清单和直接泄漏对，因而进程峰值内存可能高于载荷上限。

`table.profile` 使用独立的表格读取器，它仍会先把 Parquet 整表读入内存，再做画像。这里的行数和字节上限仅适用于 `datakeel audit --format parquet`。

## 本地实测

在 macOS arm64、Python 3.12.13、PyArrow 26.0.0 上，使用两个新进程分别运行 `datakeel audit PATH --format parquet --json --report report.md`。用系统 `time -l` 记录整个 CLI 的峰值 RSS，生成样本的进程未计入。

| Zstd 压缩的本地输入 | 结果 | 峰值 RSS |
| --- | --- | ---: |
| 两个分片，各 768 行。每行 28 字节文本和 8 KiB 未选二进制列，合计选中 43,008 字节 | 退出 0，报告包含全部 1,536 条样本 | 243.06 MiB |
| 单个分片，单行文本 67,108,865 字节，压缩文件 2,448 字节 | 超出默认载荷上限 1 字节，退出 2，仅返回错误，未生成报告 | 358.33 MiB |
