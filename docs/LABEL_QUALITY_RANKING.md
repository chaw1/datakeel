# 预测驱动的标签复核排序

`rank_predictions` 根据本地分类预测，为审核员生成只读复核队列。每条记录保留样本身份、模型来源、两种分数和可用的分组冲突证据。审核员需要回看原样本及标注规范才能确认错误。报告不写标注、不决定验收，也不向质量扣分或抽检模型传递计数。

## 本地调用

```python
from pathlib import Path

from datakeel.annotation_qa.prediction import rank_predictions
from datakeel.core.annotation_prediction_models import (
    PredictionArtifact,
    PredictionSnapshot,
    RankingPolicy,
)

artifact = PredictionArtifact.model_validate_json(Path("predictions.json").read_bytes())
snapshot = PredictionSnapshot.model_validate_json(Path("current-labels.json").read_bytes())
policy = RankingPolicy(metric="normalized_margin", min_per_class=3)
report = rank_predictions(artifact, snapshot, policy)

# 取最多十条有独立分组预测支持、且落入相反置信区间的样本。
supported_groups = {group.group for group in report.groups if group.mode == "group_oof"}
queue = [
    item
    for item in report.ranked
    if item.row.group in supported_groups and item.threshold_conflict is True
][:10]
```

上游分别导出预测文件和当前标注快照。从预测文件反造快照会失去检测过期预测的能力。可用 `PredictionArtifact.model_json_schema()` 和 `PredictionSnapshot.model_json_schema()` 获取完整输入格式。

| 输入 | 内容 |
| --- | --- |
| 预测文件头 | `schema_version` 为字符串 `"1"`，`class_order` 为至少两个互异标签的有序数组，`predictor_scope` 为 `group_specific` 或 `global`，`rows` 中每个样本出现一次。 |
| 样本绑定 | 每行提供 `sample_id`、`content_revision`（64 位小写十六进制 SHA-256）、`group` 和 `observed_label`。组名由调用方显式提供，如采集来源或复核批次。引擎不推断人口属性。 |
| 概率 | `probabilities` 按文件头的类别顺序给出完整分布，或对二分类提供 `p1`。两者恰选一个。每项为 [0, 1] 内有限数，向量总和与 1 的绝对误差最多为 1e-8。二分类 `p1` 总是第二个标签的概率。 |
| 预测来源 | 每行携带 `predictor_digest`、`provenance` 以及可空的 `fold_id` 和 `training_group`。摘要使用 64 位小写十六进制 SHA-256，标识一次完整交叉验证运行的训练清单，清单应绑定训练范围、配置和各折模型。一次运行的各折共享此摘要，由 `fold_id` 定位具体折。 |
| 当前快照 | `samples` 数组中的每个样本提供当前的 `sample_id`、`content_revision`、`group`、`observed_label`。重复 ID 会使输入校验失败。 |

## 如何读排序

令 `s` 为观测标签的预测概率，`r` 为其他标签中最大的预测概率。self-confidence 为 `s`，normalized margin 为 `(1 + s − r) / 2`。分数越低，模型对现有标签的支持越弱。`suspicion` 取所选分数的补数，报告按它降序排列。当极小概率的补数因浮点舍入而相同时，优先复核原始质量分较低的样本；两项都相同才按 `sample_id` 升序。对总和为 1 的二分类分布，两种质量分数在数学上相等；多分类中，另一个类别集中的高概率会拉低 margin。[Cleanlab 分数定义](https://docs.cleanlab.ai/stable/cleanlab/rank.html) · [FiftyOne 标签复核](https://docs.voxel51.com/api/fiftyone.brain.html#fiftyone.brain.compute_mistakenness)

`ranked` 包含所有与快照匹配的预测。观察性分数也可以来自 `in_sample` 或 `unknown` 预测，使用独立预测编排预算时应检查 `provenance_issue` 和组证据。`excluded` 记录快照缺项（`missing_target`）、revision 变化（`stale_revision`）或标签、分组变化（`target_mismatch`）的预测及对应快照条目。这些预测不进入队列或阈值计算。`missing_prediction_ids` 列出当前快照中完全没有预测记录的样本，便于核对覆盖面。整组漏交预测时，该组也会出现在证据表中，带有 `missing_prediction` 原因。

## 二分类分组阈值

对每个显式分组，先取快照匹配、声明为 `out_of_fold` 且有 fold 编号和相符训练范围的行。以观测标签划分两类，分别对 `p1` 求算术平均，得到 `negative_threshold`（T−）和 `positive_threshold`（T+）。当 T− < T+ 时，观测负例的 `p1 ≥ T+` 或观测正例的 `p1 ≤ T−` 触发 `threshold_conflict = true`。例如 T− 为 0.25 时，观测正例的 `p1` 恰好等于 0.25 也会进入复核候选。两条阈值之间的记录没有冲突标记。[DeCoLe §3.2](https://arxiv.org/html/2507.07216v2#S3.SS2)

| 组证据 | 解读 |
| --- | --- |
| `group_oof` | 组内独立训练由逐行 `training_group == group` 声明。组内使用同一训练清单摘要，不同训练组有各自的摘要。同一个摘要若在当前样本中被声明属于两个训练组，即使其中一条是训练内预测，使用该摘要的组也会弃权。每组至少有两个有样本的验证折，每个观测类别默认至少三条合格预测。 |
| `global_heuristic` | 各组使用同一份全局交叉验证运行，`training_group` 为空。阈值仍在业务组内求均值，报告显式记录 `global_predictor`。 |
| `insufficient_evidence` | 缺少任一观测类、单类样本不足、折数不足、训练清单混用或跨组复用同一分组模型，都会使组内阈值判定弃权。T− ≥ T+ 时保留两个均值和 `overlapping_thresholds` 供检查。多分类提供概率排序，二分类阈值字段为空。 |

每组的正负计数只统计合格的二分类预测。`reasons` 也记录该组被剔除的预测或来源降级原因。有足够合格数据的组可以继续估计阈值。样本的 `threshold_conflict` 为 `null` 表示该样本没有可用的阈值判断，`false` 表示已判断且未触发。支持量下限仅用于抑制极小样本的波动，可通过 `min_per_class` 调高，最低为 2。

## 统计假设与复核验证

分组方法依赖组内分数仍能区分两类，以及噪声可由组和类别部分解释的假设。上游应将同一实体、重复样本及近重复连通分量完整分到同一验证折，保存训练清单以便核验。引擎能检查输入声明之间的一致性，无法从摘要和折编号证明训练数据真正独立。部分覆盖、选择性缺预测或类别极不平衡也会改变组均值。

怀疑度没有经过真实错标率校准。预测器对少数类的系统性偏差会使正确标注反复出现在队首；即使两条均值分开，候选中仍可能有大量正确标注。用于线上预算前，需要独立人工复核的真值，同时按组检查命中率、召回率和固定预算命中数。只复核队首不足以估计漏检量。

生成测试的两个批次分别翻转了 4/20、1/30 个标签。分组候选在两组的精确率分别为 100%、50%，召回率均为 100%。全队列按 self-confidence 取前五条，命中四条真实翻转；全体 50 条中共有五条翻转。另一组完全正确的标签中，模型对三个少数类样本都给出错误的高置信预测，前三条复核命中 0/3，组阈值倒挂并弃权。这些数字用于复现算法行为，不能外推为业务精度。[可运行测试](../tests/annotation_qa/test_prediction_qa.py)
