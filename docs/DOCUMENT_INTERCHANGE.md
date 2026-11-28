# 版面文档交换与混合分块

`parse_document_interchange(raw)` 把已经转换好的 UTF-8 JSON 变成一份冻结的文本投影。给定一段投影文本，可以找到它所在的原始块、页码和矩形。给定原始块 ID，也能取回它的完整投影文本。`chunk_document(projection)` 用同一套坐标分块。两个函数均在内存中运行，无需 Docling、OCR、模型服务或数据库。

## 输入格式

输入采用 Datakeel 的 `layout-v1` 扁平交换格式。已有原生 Docling 导出的生产端应按 `body` 树的阅读顺序展开支持的块，保留原始标识、页号和页框，再按下面的结构写入。分页表格按各页实际提供的表头与几何拆为独立块。此版本只接受单页块、单个矩形和矩形表格。上游的结构与分块概念见 [Docling 文档模型](https://docling-project.github.io/docling/concepts/docling_document/) 和 [Docling 混合分块](https://docling-project.github.io/docling/concepts/chunking/)。

把这个例子保存为 `layout.json` 即可运行下节代码。标题使用 JSON 转义表示组合重音。

```json
{
  "schema_version": "1",
  "source_id": "sample-report",
  "adapter_version": "layout-v1",
  "pages": [
    {"page_no": 1, "width": 120, "height": 160},
    {"page_no": 2, "width": 120, "height": 160}
  ],
  "blocks": [
    {
      "kind": "heading", "block_id": "title", "page_no": 1, "level": 1,
      "bbox": {"left": 8, "top": 10, "right": 90, "bottom": 23},
      "text": "Cafe\u0301"
    },
    {
      "kind": "paragraph", "block_id": "intro", "page_no": 2,
      "bbox": {"left": 8, "top": 8, "right": 110, "bottom": 21},
      "text": "样本 aa"
    },
    {
      "kind": "table", "block_id": "counts", "page_no": 2,
      "bbox": {"left": 8, "top": 28, "right": 110, "bottom": 72},
      "rows": [["id", "量"], ["A", "20"], ["B", "30"]]
    }
  ]
}
```

| 字段 | 约定 |
| --- | --- |
| `schema_version`、`adapter_version` | `schema_version` 必填，值为字符串 `"1"`。适配器版本可省略，提供时必须是 `"layout-v1"`。 |
| `source_id`、`block_id` | 最多 256 个 Unicode 码点，至少含一个非空白字符。块 ID 在文档内唯一，保持生产端拼写。 |
| `pages` | 1–1,024 页；按 1 起连续页号排列。宽高均为正的有限数值，上限 10,000,000。 |
| 块位置 | 每块都须引用已声明的 `page_no`。以左上角为原点，沿右、下两个方向递增。页和矩形使用相同的原始单位，满足 `0 ≤ left < right ≤ width`、`0 ≤ top < bottom ≤ height`。 |
| `blocks` | 1–8,192 项，数组顺序就是阅读顺序。一个页号可以重复出现，页框可以重叠。 |
| `heading` | 必须有整数 `level`（1–6）和 `text`。 |
| `paragraph`、`list_item`、`code` | 必须有 `text`。所有文本块的原始文本长 1–262,144 个码点。保留空格、缩进和换行。 |
| `table` | 必须有 `rows`。首行为表头，允许只有表头。各行等宽，1–4,096 行、1–128 列，每格是最多 16,384 个码点的字符串。单元格允许为空，每行至少一格有内容；格内禁止 TAB、CR、LF。 |

输入上限为 2 MiB，包含 JSON 空白。容器最多嵌套 8 层，字符串外的开容器符号与逗号合计最多 65,536 个。规范分解后，连续非零组合类字符最多 64 个。投影最多容纳 4,194,304 个 Unicode 码点。任一上限超出都会拒绝整份输入。解析也会拒绝无效 UTF-8、孤立代理码点、重复键、未知字段、错误字段类型和非有限数值。

## 从分块反查原文

```python
from pathlib import Path

from datakeel.datasheets.document_chunking import chunk_document
from datakeel.datasheets.document_interchange import (
    locate_span,
    parse_document_interchange,
    span_for_block,
)

doc = parse_document_interchange(Path("layout.json").read_bytes())
title = span_for_block(doc, "title")
assert (title.start, title.end, doc.text[title.start : title.end]) == (0, 4, "Café")
assert locate_span(doc, 4, 6) == ()  # 两个由投影插入的换行符

chunks = chunk_document(doc, max_chars=11, max_tokens=32)
assert [chunk.text for chunk in chunks] == ["Café\n\n样本 aa", "id\t量\nA\t20", "id\t量\nB\t30"]
assert chunks[0].page_numbers == (1, 2)
assert chunks[-1].heading_path == ("Café",)
assert chunks[-1].table_integrity == "row_split"

for chunk in chunks:
    assert chunk.text == "".join(doc.text[s.start : s.end] for s in chunk.source_spans)
    blocks = [b for s in chunk.source_spans for b in locate_span(doc, s.start, s.end)]
    assert tuple(sorted({b.page_no for b in blocks})) == chunk.page_numbers
assert {b.block_id for b in blocks} == {"counts"}
```

`text[start:end]` 采用 Python 的左闭右开 Unicode 码点区间。例如输入中的 `e\u0301` 在 NFC 中占一个位置，补充平面字符同样占一个位置。每个文本块或单元格独立转成 NFC。单元格用一个 TAB 连接，表格行用一个 LF 连接，各块之间用两个 LF 连接。表格的 `row_spans` 按原顺序记录各行区间，行尾分隔符在区间外。

`locate_span` 返回与区间相交的完整块，可从结果读取原始 `bbox`。区间只包含块间分隔符时返回空元组。表格内任意字符定位到该表格的块级页框，行区间仅给出文本位置。空区间或越界区间抛出 `ValueError`，未知块 ID 抛出 `KeyError`。

## 文本、版面与哈希

| 投影和分块携带的字段 | 校验对象 |
| --- | --- |
| `source_id`、`raw_bytes_sha256` | 标识生产端给出的文档，SHA-256 覆盖实际收到的完整 JSON 字节。调整页框、JSON 缩进或转义写法都会改变这个值。原始 PDF 或图片的版本由生产端管理。 |
| `nfc_text_sha256` | 覆盖整份 `doc.text.encode("utf-8")`。只调整页框时相同文本仍有同一摘要。所有字符区间都针对这一版完整文本。 |
| `adapter_version`、`adapter_sha256` | 固定投影规则版本，以及包含 Unicode 数据库版本、NFC、分隔符和坐标约定的规则描述串的 SHA-256。 |

生成输入时可用 `LayoutDocumentInput.model_json_schema()` 取得字段定义。`parse_layout_document(raw)` 返回冻结的 `LayoutDocument`，保留规范化前的原文、表格单元格与页框，并附上适配器计算的 `raw_bytes_sha256`。核验外部保存的投影时，用留存的原始 JSON 字节重新解析，并对比两份完整投影。仅核对文本摘要无法发现给相同文字换了一个合法页框。

## 分块预算和表格完整性

`max_chars` 默认 1,024，`max_tokens` 默认 4,096，均须为正整数。每个 `HybridChunk.text` 同时满足两项预算，重复的表头和块内分隔符也计入。离线 token 估算沿用 Datakeel 的 UTF-8 字节上界，例如 `中` 占一个字符、三个预算单位。标题面包屑单独放在 `heading_path`。调用方若把它附加到提示词，应另计这段上下文的开销。

- 新标题开始新块，同级或更高层标题替换对应的旧路径。正文可以跨页合并，`page_numbers` 为实际取文页号的有序去重集合，`block_types` 按首次出现顺序记录。
- 优先收纳完整的相邻文本块。过长文本优先利用块内段落边界，过长代码优先利用换行，仍装不下才按 Unicode 码点切分。原始块内的空白随片段保留。两个块被分到不同分块时，块间生成的分隔符只保留在投影中。
- 表格独立成块，放得下时标记 `whole`。超限时按完整数据行分组，每组都带首行并标记 `row_split`。续块的 `source_spans` 分别指向原表头和本组数据；用各区间依次切片、拼接即可复原。文本块的完整性标记为 `none`。
- 单个码点、表头本身，或表头加一整行无法适配预算时抛出 `ValueError`。一次调用最多返回 8,192 块，累计正文和标题面包屑以 UTF-8 计最多 16 MiB，重复内容逐次计入。超限调用整体失败。
