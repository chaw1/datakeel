# 有界多模态复核批次与标题保留审计

策划人员可以先按相似度安排图片、文本的复核顺序，再检查一份具体的删除提案会丢掉哪些标题信息。两个步骤都是纯 Python 内存计算，输入由调用方提供，包括已观测的边、资产记录和可选的人工或回放裁决。此实现采用了 VL-Dedup 的有界合并与保留集评估思路，运行时无需 CLIP 或 VLM。[VL-Dedup §4.2 与保留集评估](https://arxiv.org/html/2611.03080v1)

## 一条链产生两个复核批次

例如 A、B 的图片哈希很接近，B、C 也很接近，但 A、C 相差较大。令每批最多容纳两条资产，优先复核得分较高的 A、B。B、C 的直接观测仍出现在桥边审计中。

```python
from datakeel.core.review_batch_models import SimilarityEdge
from datakeel.training.review_batches import compare_review_batches

ab = SimilarityEdge(kind="dhash", score=0.98, source_id="A", target_id="B")
bc = SimilarityEdge(kind="dhash", score=0.95, source_id="B", target_id="C")
comparison = compare_review_batches([bc, ab], max_cluster_size=2)

review = comparison.projection
assert tuple(batch.asset_ids for batch in review.batches) == (("A", "B"), ("C",))
assert review.review_pair_count == 1
(bridge,) = review.skipped_bridges
assert (bridge.edge, bridge.source_size, bridge.target_size) == (bc, 2, 1)
assert comparison.complete_exclusion_components == (("A", "B", "C"),)
```

`build_review_batches(edges, max_cluster_size=8, *, asset_ids=())` 可单独生成复核批次。传入 `asset_ids` 可将没有观测边的资产纳入单条批次。边类型有 `exact`、`dhash`、`text`、`caption`。分数为 `[0, 1]` 内的有限值，分数越高处理越早。边必须连接两个不同的资产 ID。同分按原始 `source_id`、`target_id` 升序处理，两端也相同时按 `kind` 升序。连接关系是无向的，审计保留提交时的端点顺序与重复观测。

每个批次的 `observed_edges` 保留批内直接观测。批内所有可能配对都计入 `pair_count`，其中可以包含未直接测过的配对。每遇到一条会让两簇合并后超限的边，`skipped_bridges` 都保留该边及两簇当时的大小。即使有人误报了桥边，仍能找到原始观测并重新评估。错误边若优先级高、当时的合并又未超限，它仍可能把不同资产带进同一批次。

令 `n` 为所有批次覆盖的资产数，`K` 为正整数 `max_cluster_size`。含 `s` 条资产的一个批次需复核 `s*(s-1)/2` 对。由于 `s <= K`，将各批的工作量相加，可得 `review_pair_count <= n*(K-1)/2`。这个上界只约束批内两两复核量，输入边的排序和桥边审计仍需处理所有观测。

## 防泄漏按连通分量分配

`compare_review_batches` 的 `complete_exclusion_components` 对**传入的所有边**计算无上限连通分量。在上例中，将 A、B 分到训练集而把 C 分到测试集，会让直接边 B–C 跨集合。排除连通分量把三者放在一起，至于 A 和 C 的图片是否相同，仍需直接证据。

生成训练切分时，`split_samples` 继续依据样本的显式组键，以及启用防泄漏时的内容哈希、图片和文本信号进行分组。复核输入可能只有部分样本，也可能含额外的标题边。需要分配 train/val/test 时使用原有切分入口。[训练切分与泄漏报告](TRAINING.zh.md)

## 检查拟删除记录的每一条标题

下面两条记录代表相同像素的两份样本。第一条标题给出灯杆编号，拟保留的第二条只描述颜色。示例使用固定值代表可信像素摘要。实际接入时，应统一编码图像尺寸、像素格式和规范化后的像素字节，再计算小写十六进制 SHA-256。

```python
from datakeel.core.review_batch_models import CaptionRecord, CaptionVerdict, RetainedCaptionRequest
from datakeel.training.review_batches import evaluate_retained_captions

digest = "ab" * 32
number = CaptionRecord(asset_id="number", caption="灯杆编号为 7", pixel_sha256=digest)
color = CaptionRecord(asset_id="color", caption="路灯为红色", pixel_sha256=digest)

proposal = RetainedCaptionRequest(removed=(number,), retained=(color,))
report = evaluate_retained_captions(proposal)
assert report.findings[0].status == "unresolved"
assert report.recommend_keep_ids == ("number",)

judgment = CaptionVerdict(removed=number, retained=color, source="human", status="complementary")
reviewed = RetainedCaptionRequest(removed=(number,), retained=(color,), verdicts=(judgment,))
assert evaluate_retained_captions(reviewed).findings[0].status == "complementary"
```

每条拟删除记录都要在**实际拟保留的集合**中寻找能完整覆盖它的记录。拟删除集合中的两条记录无法相互作证。审计保留原始标题，只在比较时进行 Unicode NFC 与空白规范化。大小写、数字和标点差异都保留。两条记录的可信像素摘要相同，且标题规范化后相同或拟删除标题为空时，可自动判定为冗余。dHash 接近、位于同一复核批次、两张不同图片复用同一句标题，都不足以证明可以删去其中一条。

| `status` | 对拟删除记录的含义 | 建议 |
| --- | --- | --- |
| `redundant` | 找到一条保留记录，能覆盖该视觉对象及拟删除标题的全部信息 | 报告给出覆盖证据 |
| `complementary` | 裁决确认拟删除标题提供了另一条标题未覆盖的事实 | 保留 |
| `mismatch` | 裁决发现配对或图文对应有误 | 保留并核查配对 |
| `unresolved` | 现有证据不足以确认覆盖关系 | 保留 |

`CaptionVerdict` 支持 `human` 或 `replay` 来源。裁决绑定有方向的完整记录快照，资产 ID 应标识不可复用的具体版本。裁决的 ID、标题或摘要与提案不符时，请求校验会拒绝该裁决。对同一对记录，显式裁决优先于自动判定。空标题不能为非空标题作证。

有多个保留候选时，只需一条证据能完整覆盖拟删除记录，即可报告 `redundant`。若没有完整覆盖，报告在已有裁决中依次选取 `complementary`、`mismatch`、`unresolved`，同级选资产 ID 最小的保留记录。没有裁决和覆盖证据时，报告 `unresolved`。

每项 `finding` 给出拟删除记录、状态、依据 `basis` 和适用时的 `retained_id`。依据值标明来源或触发条件，包括 `human`、`replay`、`identical_pixels_and_caption`、`empty_caption`、`no_witness`。`recommend_keep_ids` 汇总仍需保留的资产。函数返回报告，删除提案的变更与执行由调用方负责。持久化报告供回读时，使用 `report.model_dump_json(round_trip=True)` 存储原始字段，再用 `RetainedCaptionReport.model_validate_json(...)` 重建并计算派生字段。
