# 子文档重叠审计

`training-subdocument-audit` 用于回答“哪些局部文本在所选训练文件中重复出现，原文在哪里”。每个重复单元都有可核验的原始位置。审计独立输出报告和 JSONL 见证账本。重复段落可以出现在各自带有独特事实的两条记录中，保留策略需要独立判断。

## 从标注语料运行

在仓库根目录执行，下面的两个文件是随测试提供的原创小语料。

```sh
out=$(mktemp -d)
uv run datakeel training-subdocument-audit \
  --source north tests/llm_data/subdocument_corpus/north.jsonl \
  --source south tests/llm_data/subdocument_corpus/south.jsonl \
  --profile strict-v1 --min-unit-chars 12 \
  --ledger "$out/units.jsonl" > "$out/report.json"
```

命令在业务配置发现和数据库初始化之前分派。每个 `--source ID PATH` 精确选择一个本地常规文件。源 ID 会原样出现在账本中，应选用可公开的稳定标签。支持 1–1024 个输入，ID 上限 256 个可打印字符。相同 ID 或指向同一物理文件的重复选择会报错。两个独立文件即便字节完全相同，也可以声明为两个来源。

标准输出是一份 JSON 报告。退出码 0 表示对声明单元的扫描完整，包含重复项也会返回 0。扫描覆盖不足时返回 2，同时输出 `complete=false` 和已索引部分的账本。参数、选择器、文件修订或输出失败属于调用错误，诊断写入标准错误。账本父目录须已存在。成功返回报告时，同目录的临时文件会原子替换指定账本，包含报告标记为不完整的情况。输入文件、其硬链接和符号链接不能作为账本目标。

Python 调用使用相同的类型和语义。

```python
from pathlib import Path

from datakeel.core.llm_data_models import TrainingSource
from datakeel.core.subdocument_models import SubdocumentRequest
from datakeel.llm_data.subdocument import analyze_subdocuments

inputs = Path("tests/llm_data/subdocument_corpus")
sources = tuple(
    TrainingSource(file_id=name, path=str(inputs / f"{name}.jsonl"), filename=f"{name}.jsonl")
    for name in ("north", "south")
)
report = analyze_subdocuments(sources, SubdocumentRequest(min_unit_chars=12), Path("units.jsonl"))
```

## strict-v1 的匹配范围

输入为 UTF-8 JSONL。每个物理行独立解析，为一条记录。重名 JSON 键会使字段定位产生歧义，整行计入 `malformed_records`。结构化训练记录复用现有训练解析器的字段、角色、工具调用和偏好分支校验。解析失败或出现结构问题的记录整行跳过。

| 记录形式 | 纳入比较的原始字段 |
| --- | --- |
| 普通文本 | `/text` 字符串。仅在缺少结构化训练格式标志时选用 |
| 指令 | `/instruction`、可选 `/input`、`/output` |
| 消息 | 每条消息的 `/messages/N/content`，或各文本块的 `/messages/N/content/M/text` |
| 偏好 | 显式 `/prompt`，缺省时取 `/messages`，以及 `/chosen`、`/rejected`。字符串、消息和文本块各自保持物理位置 |

元数据及工具调用参数在选择范围外。每个字段、消息和文本块重新开始切分，跨字段拼接不会产生命中。自然段以空白行、字段边界或 fenced code block 为界。行分隔支持 LF、CRLF、CR。正文按 Unicode NFC 规范化，将连续 Unicode 空白折叠为一个空格并去除首尾空白。数字、正负号、否定词、大小写和标点均参与相等比较。

代码围栏以最多三个空格缩进、至少三个反引号或波浪号开始。闭合使用同一字符、至少相同长度，其后仅允许空格或制表符。反引号开栏后的语言标记中不能再含反引号。完整块保留围栏、缩进、内部空白和原始换行，并排除闭栏行的终止换行。未闭合块整段计为 `unclosed_fences`。缩进式代码、行内代码和任意子串没有专用匹配规则。本版本的匹配结论限于声明单元的规范化相等，未评估语义、翻译或改写。

## 请求预算与覆盖

| CLI 选项 | 默认值 | 计量方式 |
| --- | ---: | --- |
| `--min-unit-chars` | 32 | 规范化后所需的最少 Unicode 码点，最小可设为 1 |
| `--max-unit-chars` | 65,536 | 同时限制原始跨度和规范化长度，硬上限 1,048,576 |
| `--max-line-bytes` | 1,048,576 | 物理 JSONL 行含行尾字节，硬上限 16,777,216 |
| `--scratch-cache-kib` | 2,048 | SQLite 页缓存预算，范围 64–16,384 KiB |
| `--max-scratch-bytes` | 536,870,912 | 暂存数据库文件的字节上限，以 4,096 字节整页向下取整 |
| `--group-sample-limit` | 16 | 报告最多展示的重复组数，可设 0–100 |
| `--witness-limit` | 4 | 每个展示组最多返回的见证数，可设 0–32 |

每个源的 `coverage` 满足 `records = parsed_records + malformed_records + oversized_lines`。空白行按解析失败处理。短单元属于明确排除范围，记录在 `short_units`。样本限额和短单元均不影响 `complete`。超大行按块读完并参与文件哈希，超大单元和未闭围栏整块跳过。达到磁盘预算时回滚当前单元，继续读完并校验所有来源，同时逐个统计其余合格单元。全局 `indexed_units` 加上所有源的 `scratch_skipped_units` 等于所有 `eligible_units` 之和。存在解析错误、超大行、超大单元、未闭围栏或暂存遗漏时，`complete` 为 false，此时计数仅覆盖成功入索引的位置。

页缓存预算单独约束 SQLite 页缓存。Python 解析当前有上限的记录，数据库使用单条出现位置事务和内存回滚日志。暂存目录仅在本次运行期间保存规范化内容，退出后清理。报告的 `scratch_bytes` 是实际分配的 SQLite 文件长度。输出账本及原子发布期间的临时账本占用独立的输出目录空间。

## 如何复核见证与计数

1. 报告 `sources` 按调用者给出的顺序冻结 ID、文件字节数和整文件 SHA-256。扫描按稳定源 ID 顺序进行，校验实际读取字节的哈希，保证置换输入后规范分组、见证和账本字节一致，包括达到暂存预算时的结果。
2. 每个 ledger 行均为 `{group_id, witness}`。校验 `witness.revision` 后按 **从 1 开始的物理行号**读取该行，包含实际行尾在内的 SHA-256 应等于 `line_sha256`。解析 JSON 后按 `field` 的 JSON Pointer 取字符串，按 **从 0 开始的 Unicode 码点半开区间** `[start, end)` 切出原文。JSON 转义和 UTF-8 多字节字符均在解码后定位。
3. 分组先定位摘要候选，再逐字节比较单元种类及规范化 UTF-8 内容。组 ID 包含 profile、种类、内容摘要和发生碰撞时的规范序号。每个重复组在账本中连续排列，组内按源 ID、行号、字段、起止位置排序。报告样本优先显示不同来源的首个见证。预览最多显示规范化开头 48 个字符的掩码形状，保留空白和缩进，十进制数字替换为 `#`，其余内容替换为 `•`，截断处附 `…`。完整账本的字节摘要见 `counts.ledger_sha256`。
4. `indexed_units` 统计出现次数，`distinct_units` 统计不同单元。出现至少两次即计入 `duplicate_groups`，该组的**所有出现**计入 `duplicate_occurrences`，等于账本行数。至少两个来源共享的组另计入 `cross_source_groups` 和 `cross_source_occurrences`。每组每个来源的次数为 *nᵢ*，其跨源位置对数为各 *i < j* 的 *nᵢ × nⱼ* 之和。程序滚动累加次数，无需生成成对记录。一个来源的同一记录内出现多次也保留各自位置。

## 验证与规模记录

独立标注的小语料含 5 条不同记录。两处短模板被排除，14 个合格位置分成 11 个不同单元。手工标注的同一段正文出现在北侧文件两处、南侧文件一处，另有一个完整代码块各出现一次。两组共 5 条见证、3 个跨源位置对。阈值及源 ID 使用上述 CLI 示例时，账本 SHA-256 为 `ecd89477185053ded960e1e5ba480d76feb7bd94cc907d7a45aab7dd00686e28`。原始坐标和来源修订均由测试独立核验。

规模语料每个文件占一半记录，每条包含同一段正文和带独特编号的事实。基准使用独立 Python 进程，在同一台 macOS 26.3.2 arm64、Python 3.12.13、SQLite 3.53.1 上运行，页缓存设为 512 KiB，报告最多展示 1 组、每组 2 个见证。下表为一次实测。RSS 增量取分析前后进程最高 RSS 的差值，门限为 256 MiB。耗时仅供复核，未设跨机器耗时门限。

| 记录 | 已索引位置 | 跨源位置对 | 账本行数 | SQLite 字节 | 账本字节 | 峰值 RSS / 增量 MiB | 用时 |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 10,000 | 20,000 | 25,000,000 | 10,000 | 4,734,976 | 3,327,786 | 69.12 / 2.02 | 0.311 s |
| 100,000 | 200,000 | 2,500,000,000 | 100,000 | 46,473,216 | 33,377,788 | 69.11 / 1.78 | 5.206 s |

两组生成输入的四个源摘要固定在规模测试中。对应账本 SHA-256 为 `d8291bc8cdb9af449d60d960d483c52acc4a1b6215311111b254704ece789f29`（1 万）和 `c1371114c30b7f09e06f1eceebcc81beea5fe72c9490042939c32b4f479b1ac7`（10 万）。运行 `uv run pytest tests/llm_data/test_subdocument_scale.py -q -s` 可重新生成语料、核对每个位置，并取得本机资源读数。

| 注入的错误行为 | 拦截它的独立断言 |
| --- | --- |
| 仅保留 64 个相同位置 | 84 次出现必须完整计数并写入，跨源见证仍在 |
| 默认掩盖数字 | 正文数字、正负号、否定词及代码常量变体各自保留 |
| 相同摘要直接并组 | 强制不同内容使用同一摘要后，组数、成员和账本仍须匹配各自原文 |
| 共用段落导致整条训练记录被删 | 同图两段互补说明的独特事实均须保留，原文件、决策账本、训练报告和五维评分与基线一致 |
| 遇到跳过项仍报告扫描完整 | 混合异常语料必须返回不完整状态，并逐项说明遗漏计数 |
| 给排除组件强行设置容量上限 | A–B、B–C 只产生两条直接关系，切分须让三者同组。单条桥接边连接两个 40 成员组时，80 成员仍在同一切分 |

原有训练质量 golden 的逐字节决策账本和序列化训练报告均通过前后比对。三条记录的决策仍为 keep、drop、drop，格式错误与整条重复各 1 项。完整性、一致性、唯一性、标注、分布五个分数分别为 66.67、66.67、66.67、100、100。

本次实现采用 P01 的全局单元计数思路及 P03 的桥接、保留事实验证。现有训练报告、清洗决策、切分和评分继续使用原有契约。后续若需要依据取证结果执行删除，应独立设计和审核保留策略。[P01](https://arxiv.org/abs/2608.03089) · [P03](https://arxiv.org/abs/2611.03080)
