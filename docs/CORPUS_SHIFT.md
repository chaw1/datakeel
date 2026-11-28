# 两版训练语料的分层与代际漂移审阅

`datakeel corpus-shift` 回答三个问题：公开类别的占比变了多少，哪些来源内部也发生了变化，参考版里的哪些小类在候选版已经找不到。它逐行核对两个明确指定的本地快照，输出可保存的 JSON。命令从离线入口分派，运行只需要本地输入和临时 SQLite 空间。

## 运行一个可以手算的例子

在仓库根目录运行下列命令。生成的两个版本各有 100 个文档，候选版用较常见的类别替换了全部 5 个少数类样本。示例给其中一条参考记录分配了公开复核号，便于在原快照中定位。

```sh
out=$(mktemp -d)
uv run python - "$out" <<'PY'
import hashlib
import json
import sys
from pathlib import Path

directory = Path(sys.argv[1])
def digest(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()

for name, counts in [("ref", (80, 15, 5)), ("new", (95, 5, 0))]:
    shard = directory / f"{name}.jsonl"
    labels = [label for label, count in zip(("a", "b", "c"), counts) for _ in range(count)]
    with shard.open("w", encoding="utf-8", newline="\n") as stream:
        for i, label in enumerate(labels):
            row = {"id": f"d{i}", "category": label, "instruction": f"Read {i}", "output": "OK"}
            if name == "ref" and i == 99:
                row["review_ref"] = "fb1ed216-f9b4-4554-a2aa-8a4c95cefeae"
            stream.write(json.dumps(row) + "\n")
    manifest = {
        "version": name, "generation": "g0" if name == "ref" else "g1",
        "categories": ["a", "b", "c"], "policy": "sample-v1",
        "files": [{"path": shard.name, "sha256": digest(shard), "format": "instruction",
                   "source": "example", "revision": name, "language": "en", "task": "reading"}],
    }
    if name == "new":
        manifest["parent_sha256"] = digest(directory / "ref.json")
    (directory / f"{name}.json").write_text(json.dumps(manifest) + "\n", encoding="utf-8")
PY
uv run datakeel corpus-shift --reference "$out/ref.json" --candidate "$out/new.json" --json > "$out/report.json"
```

报告的 `global_comparison.by_document` 如下，数值展示到小数点后六位。完整结果保存在上面的 `report.json`。

```json
{
  "jsd": 0.048515,
  "reference_effective_categories": 1.845720,
  "candidate_effective_categories": 1.219591,
  "reference_retained_mass": 0.95,
  "disappeared_categories": ["c"],
  "disappeared_minority_categories": ["c"]
}
```

这里，覆盖到的类别占参考版文档的 95%，第三类已经全部消失。`witnesses` 给出参考侧类别 `c` 的公开复核号，`lineage.parent_status` 是 `matches_reference`。该示例省略了作者角色和生成器，所以两个快照各有 100 个文档的相应证据状态为 `unknown`。

## Manifest、身份与来源

| 字段 | 输入与用途 |
| --- | --- |
| `version`、`files` | 必填。版本为可公开的标识。文件列表决定扫描范围，允许空快照。单份 manifest 最多 1 MiB、1,024 个分片。 |
| `generation`、`parent_sha256`、`policy` | 该版所有分片共同的代际标识、直接父 manifest 原始字节的 SHA-256、发布者的筛选或保留政策标识。代际、政策缺省为 `unknown`。 |
| `categories` | 允许从行级 `category` 输出的公开类别名，两版名单须相同，顺序任意。省略等价于空名单。 |
| `files[].path`、`sha256`、`format` | 必填。相对本 manifest 目录的常规文件、实际 JSONL 字节的 64 位小写十六进制 SHA-256、`sft` / `instruction` / `preference`。换行也参与校验。拒绝绝对路径、父目录跳转、越界链接和同一版内重复的物理文件。 |
| `files[].source`、`revision`、`language`、`task`、`category` | 分片级公开来源、来源修订、语言、任务及默认类别。缺省各自记为 `unknown`。 |
| `files[].origin`、`generator` | 分片的作者角色可声明为 `human`、`synthetic`、`mixed` 或 `unknown`。生成器为独立的公开标识，两个字段均可缺省。 |

公开标识最长 64 字符，以 ASCII 字母或数字开头，后续还可用 `_`、`-`、`.`。使用允许对外展示的别名，manifest 的私有路径和行内任意字符串不会复制进收据。行内缺少 `category` 或值为 `null` 时继承分片默认值。显式 `unknown` 进入未知桶，其他未列入白名单的字符串统一计入 `overflow`。两版联合最多 256 个类别，含这两个保留桶。每个文档在每个统计层只投一票。

每行要有非空的稳定字符串 `id`，最多 256 个字符，作用域为整份快照。同版内相同 ID、相同计数内容和归属只计一次；同一 ID 的投影内容、来源属性或复核号冲突会终止扫描。`statistics.rows` 是物理行数，`statistics.documents` 是去重 ID 数。不同版本可以复用同一 ID。

`receipt.manifest_sha256` 指向**原始 manifest 字节**，`receipt.files` 给出已核对的各分片摘要与公开声明。扫描时在已打开的文件上再次核对物理身份，并校验同一读取流的摘要。候选的父摘要指向本次参考时记为 `matches_reference`，省略时为 `missing_parent`，指向其他摘要时为 `different_parent`。政策另分 `unchanged`、`changed`、`unknown`。缺少父收据仍可比较这两份分布。重新分片或调换文件顺序后，统计与复核号选择可复现，收据会如实反映新的文件字节。

`source_evidence`、`origin_evidence`、`generator_evidence` 分别统计有公开自报的 `declared`、已验签的 `verified` 和未声明的 `unknown` 文档数。这个离线版本没有签名验证器，`verified` 固定为 0。父摘要匹配只核对字节，不能证明生成过程。manifest 不接受额外的“已验签”字段。每个字段的缺失数、分母和缺失率见 `missing_rates`，整列缺失见 `all_unknown_flags`。

## 计数和复核口径

`rule_version=corpus-shift-v1`、`sampling=full_census`。JSONL 按 UTF-8 解析，复用训练记录的字段、角色和偏好配对校验。字符长度以解码后的 Unicode 码点计，同一解析文本内部连接字段或轮次的换行占一个码点。

| 文档格式 | `statistics.domains` 的计数域 | 复核重复模板时比较的内容 |
| --- | --- | --- |
| `sft` | 一段 `messages` 对话计一份文档，另报消息数、所有轮次正文总字符数 | 有序角色、各轮正文和逻辑工具调用关系；额外元数据不参与 |
| `instruction` | 每份文档计一个输入、一个输出。输入为 `instruction` 与可选的非空 `input`，另报输入和输出字符数 | 分开编码指令、上下文和输出 |
| `preference` | 每个配对计一个共享 prompt、一个 chosen、一个 rejected，三个域各报字符数。若两条消息分支都带 prompt，校验前缀一致后只计一次 | 分开编码共享 prompt 和两侧解析后的回答，保留分支顺序 |

不同稳定 ID 即使共用 prompt，仍各自贡献一份文档及其对应字段。全量 ID 口径见 `by_document`。敏感性分析 `by_cluster` 对同格式、同投影内容的文档按 SHA-256 聚类，各簇只投一票；同簇出现多种标签时，取该层内字典序最小的稳定 ID 所属类别。全局和每个来源各自去重，再细分到来源 × 语言 × 任务。因此，若同一模板横跨两个来源，来源簇数之和可能大于全局簇数。此处的簇是精确投影重复，语义改写仍会形成不同的簇。

每个 `global_comparison` 和 `groups[].comparison` 都给出两侧文档数、簇数和两种权重的指标。仅比较来源时，语言、任务均为 JSON `null`；细分层则返回实际别名，包含未声明值 `"unknown"`。合并两份 manifest 最多允许 64 个来源 × 语言 × 任务组合，另有不超过 64 个来源总层。来源构成可用快照中各来源文档数除以全局文档数复算。

| 指标 | 如何读 |
| --- | --- |
| `jsd` | 给定两版相同类别支持上的频率 P、Q，令 M=(P+Q)/2。报告 ½KL₂(P‖M)+½KL₂(Q‖M)，范围 [0,1]，零质量项贡献 0。 |
| `*_effective_categories` | 单侧频率的 exp(−Σ p ln p)。类越均匀，此值越接近观察到的类别数。 |
| `reference_retained_mass` | 把候选侧仍存在的类别在**参考侧**的频率相加。它度量类别覆盖，不能解释为相同 ID 或原文的保留比例。 |
| `disappeared_categories`、`disappeared_minority_categories` | 前者列出参考中存在而候选中计数为零的所有类别，后者列出其中参考占比 ≤5% 的类别。桶名采用公开别名。 |

空侧标记 `empty_reference` 或 `empty_candidate`，JSD 和保留率为 `null`。非空侧仍可独立计算有效类别数。少于 `--min-documents`（默认 30）的文档或簇分别标记 `insufficient_*_documents`、`insufficient_*_clusters`。单侧类别全未知或全落入溢出桶也有独立标志。保留的数字用于描述已见样本，门限仅提示复核时的支持程度。

还有两个便于核对的对照：相同比例得到 JSD 0、保留率 1；完全不相交的两类得到 JSD 1、保留率 0。如果两个来源各自只有一个固定类别，来源配比从 90:10 变成 10:90，全局 JSD 为 **0.531004**，两个来源内的 JSD 同时为 **0**。先看组成和簇权重，可以把“换了一批来源”和“同一来源丢失一个类”区分开。两版经验分布本身无法证明模型崩溃或投毒。

若同一来源内两种语言的类别占比恰好向相反方向改变，来源 JSD 也可能为 0。此时可在语言与任务的细分层看到变化，复核号的 `scope` 会指向 `source_language_task`。

可选行字段 `review_ref` 应由发布者为允许复核的文档分配随机 UUIDv4，并保留私有映射。命令只接受规范小写拼写，要求该号在同版内只指向一个 ID。逐个来源 × 语言 × 任务 × 类别保留最小公开号，仅在两侧均非空的层内比较占比，对每个号选择优先级最高的变化。优先给消失少数类、其他消失类、新增类，随后才是一般的占比变化；同档按占比变化幅度排序。最终至多给 `--witness-limit` 条（默认 8，范围 0–32）。用 `side` 和该侧 manifest 摘要定位快照，再在私有映射中查号。缺少公开号时结果可为空，原始 ID、正文、路径、词片段哈希和聚类指纹均不进入复核包。

## 资源预算和失败语义

默认每次最多使用 512 MiB SQLite 临时盘（`--max-scratch-bytes`）。两个快照串行扫描，前一个索引关闭并清理后再创建下一个。硬预算向下取整到 4,096 字节页，`max_page_count` 约束文件大小；页缓存为 16 MiB，禁用 mmap 和磁盘事务日志。聚类按包含来源、语言、任务和类别的覆盖索引顺序读，内存仅保留当前记录、有界分层计数和复核候选。每侧 `scratch_bytes` 给出实际分配的临时文件字节数。

每个 JSONL 物理行最多 **1 MiB，含行尾**。超长、坏行、重名 JSON 键、结构不完整、摘要不符、选择歧义或临时盘耗尽都会返回 **2**，标准输出为空，诊断写到标准错误，临时库清理。两侧全部完成且校验通过才返回 0；即便存在分布变化或基线为空，仍可得到一份有明确标志的完整报告。JSON 重定向请使用独立输出路径。

## 可复现验证

```sh
uv run pytest tests/llm_data/test_shift_*.py -q
uv run python -m tests.llm_data.test_shift_scale
```

规模基准使用两个等大的来源、三个公开类别和不同内容的 instruction 文档。候选把第三类全部替换为第一类。每档用新 Python 进程运行两版扫描，共重复三次。wall 与 CPU 报中位数；峰值 RSS 和扫描增量各报三次最大值，增量在同一进程内以导入完成后的最高 RSS 为基线。计时含 manifest 解析、文件校验、索引、比较和清理，计时区间为分析函数的调用至返回。

| 每版文档数 | 两版 JSONL 总字节 | 每侧扫描覆盖 | 参考质量保留率 | wall / CPU 秒 | 峰值 RSS / 增量 MiB | 临时盘峰值 MiB |
| ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| 100,000 | 24,066,680 | 100,000 / 100,000 | 0.66668 | 3.019 / 2.890 | 85.63 / 21.25 | 18.11 |
| 200,000 | 48,266,684 | 200,000 / 200,000 | 0.66667 | 5.985 / 5.717 | 85.77 / 21.22 | 36.35 |

实测环境为 macOS 26.3.2 arm64、Python 3.12.13、SQLite 3.53.1。三次 wall 分别为 3.008、3.019、4.398 秒和 5.985、5.610、7.542 秒。两版合计行数从 20 万增至 40 万，wall 中位数为原来的 1.98 倍。两档扫描的最大 RSS 增量都低于 64 MiB。这些读数对应本组字段长度、类别数及本地磁盘，复测其他语料时应连同实际分母和临时盘用量一起记录。

本次交付的 53 项专项测试全部通过，包含从独立工作目录调用已安装的 CLI 并检查业务库保持未创建。指定范围的 Ruff 检查与格式、严格 Pyright、源码规模、存储边界、公开工作树扫描以及全部 5 项导入合同均通过。
