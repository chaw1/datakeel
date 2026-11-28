# KG 源片段与混合检索

这两个 Python 接口用于复核一段引文，以及从一个数据集版本中查找相关实体。调用方提供已获准读取的源文件或 KG 查询投影。两者均可离线运行，无需新增依赖。

## 用坐标渲染原文

`render_span(source_id, raw_bytes, selector)` 接收服务端读到的源 ID 和 UTF-8 原始字节。选择器分别固定原始字节的 SHA-256、整篇 NFC 文本重新编码成 UTF-8 后的 SHA-256，以及 NFC 文本中的半开区间 `[start, end)`。偏移以 Unicode 码点计数。调用方可以传入 `block=TextSpan(...)`，将可选范围约束在一个抽取块内。服务端核对 ID、两个哈希及所有边界后，直接返回 `nfc_text[start:end]`。任一校验失败都会抛出异常。

```python
from hashlib import sha256

from datakeel.core.kg_grounding_models import SourceSpanSelector
from datakeel.kg.span_render import render_span
from datakeel.kg.text import decode_text

raw = "Cafe\u0301. Cafe\u0301.".encode()
text = decode_text(raw)  # "Café. Café."
selector = SourceSpanSelector(
    source_id="menu",
    raw_bytes_sha256=sha256(raw).hexdigest(),
    nfc_text_sha256=sha256(text.encode()).hexdigest(),
    start=6,
    end=10,
)
result = render_span("menu", raw, selector, reported_quote="Tea")
assert (result.quote, result.selector.start, result.support) == ("Café", 6, "candidate_only")
```

预先分解和预先组合的字符可能产生相同的 NFC 哈希。原始字节哈希可以检测这种修订；绝对位置则把重复短语绑定到指定的那一次出现。图片转写要使用转写资产的 ID 与文本字节，像素框仍使用原图坐标。

| `support` | 判定条件 |
| --- | --- |
| `verbatim` | 仅提交有效坐标，或附带的引文与切片逐字符相同。 |
| `normalized` | 完整引文和完整切片经 NFKC、大小写折叠与移除空白后相等。显示时保留切片原貌。 |
| `candidate_only` | 附带的引文为空白或与切片不匹配。有效坐标仍能展示原文供人复核。 |

对于旧录制，`locate_replay_quote(source, quote)` 在原抽取块内先找逐字符匹配，再尝试规范化匹配。它返回 `ReplayQuoteMatch`，只有最佳匹配等级下的位置唯一时才给出绝对坐标。多处匹配、仅匹配到大小写展开字符的一部分、整段引文位于其他块等情况都会返回 `candidate_only` 和空坐标。现有 `assemble_extraction` 使用此结果，并独立检查所选引文是否包含关系两端；缺失项进入既有复核流程。

调用 `render_span(..., relation=extracted_relation)` 时，关系自报的 `evidence` 仅参与支持级别比较。结果的 `review_hints` 可提示引文缺少头端或尾端、局部明确否定以及方向颠倒。例如，对“Acme 使用 Widget”的主张，引文“Acme 不使用 Widget”可逐字匹配，同时产生 `local_negation`。规则只识别少量显式句式。核对引文、判断关系真伪与人工接受各自独立；复核提示和检索命中均只读。

该接口实现了 CHyD 关于引文连续取自源文本的输出约束。这里通过服务端切片实现，旧抽取器继续使用原有录制格式。[论文 P11](https://arxiv.org/abs/2609.10046)

## 按词法与一跳邻居查找实体

`hybrid_search(graph, query)` 接收现有 `KGQueryResult`。传入同一版本的实体提及和关系；有权限读取且已进入输入投影的数据构成检索范围。若上游 `graph.truncated` 为真，结果只覆盖该投影。

```python
from datakeel.core.kg_grounding_models import HybridSearchQuery
from datakeel.core.kg_queries import KGQueryResult
from datakeel.kg.hybrid_search import hybrid_search


def related_ids(graph: KGQueryResult) -> list[str]:
    query = HybridSearchQuery(
        text="Acme", source_id="manual", status="accepted", max_candidates=8, max_neighbors=4
    )
    return [hit.entity.asset_ref.asset_id for hit in hybrid_search(graph, query)]
```

1. 词法通道按规范化实体名的完整匹配、前缀匹配、子串匹配排序，同级按实体 ID 排序。一个实体至少要有一条符合过滤条件的提及。
2. 以词法命中为起点，沿已接受的关系边双向查找直接邻居。边和两端实体的提及都必须符合查询过滤条件。`status="candidate"` 或 `"rejected"` 只返回相应的词法命中。邻居按种子的词法名次、目标实体 ID、边断言 ID 排序，同一邻居只保留最靠前的一条路径。
3. 两个通道的名次从 1 开始，每个命中通道贡献 `1 / (60 + rank)`。例如词法第 2、邻居第 1 的实体得分为 `1/62 + 1/61`。返回值含实体、两个通道的名次、总分及贡献断言的 ID、来源与审核状态；邻居命中还记录种子实体和关系谓词。分数表达相关性，事实是否已接受由断言审核记录决定。

总分相同时，有词法名次的实体优先，再按词法名次和实体 ID 排序。`max_candidates`（默认 50，范围 1–500）同时限制词法种子与最终结果数；`max_neighbors`（默认 20，范围 0–500）限制整次查询参与融合的不同邻居数，设为 0 即可运行词法基线。

检索保留投影中的实体 ID 和既有人审决定。两个实体即使名称规范化后完全相同，只要 ID 不同，仍能作为两个结果返回。旧抽取器按数据集、类型和规范名称生成 ID；已经共用一个 ID 的同名实体，需要额外的身份信息才能区分。
