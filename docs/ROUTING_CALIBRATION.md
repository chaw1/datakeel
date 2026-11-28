# 离线路由校准与级联弃权

这个 harness 用已经录制的有限标签预测回答两个问题：首档给出的错误概率是否可信，以及多付一次模型费用后能否安全地给出工作流建议。P12 用带真值的录制结果学习升级阈值。P13 用黑盒重复采样形成预测集，只有一个工作流入选时才给出建议。两条路径可以在同一留出集上分别回放。[P12 UCCI](https://arxiv.org/abs/2605.18796) · [P13 Conformal Cascade](https://arxiv.org/abs/2607.25018)

## 准备录制数据

- `RoutingContext` 保存完整、有序、包含一次 `NONE` 的词表，以及从弱到强的模型标识和各档抽样次数。`revision` 应标识工作流定义、提示词、解码/采样参数和特征提取方式。修改其中任何一项时换版本并重新校准。
- 每个 `TierReplay` 记录 `prediction`（该档单次点预测）、`samples`（固定次数的标签抽样）及 `cost`（整个档位的实际费用）。点预测可与一次采样复用。如需另一次调用取得点预测、特征或判分，把费用也计入该档。使用相同币种。可记录整档 token 数和耗时。
- `ReplayInput` 按模型顺序保存所有档位的录制结果，以便离线比较不同选择。`CalibrationObservation` 另存 `truth` 和原始意图的 `family`。决策函数只接收 `ReplayInput`。金标缺失、越出词表、录制不全或抽样次数错误都会在输入边界报错。
- 按原始意图划分拟合、调阈、评估集，同一意图的改写和变异归在同一分区。P13 校准每个独立家族只取一个预先选定的代表。每一档都需要所有校准请求的录制，包含本来会在首档接受的请求。评估函数检查留出集与使用的拟合、调阈家族有无重合。

## P12 · 根据预测错误概率升级

真实 `TopTwoSignal` 记录贪心生成的每个 token 位置上，概率最大的两个不同 token 的自然对数概率。先还原概率，再跨位置平均：

```text
u = 1 − mean(exp(logp_first) − exp(logp_second))
y = int(首档点预测与金标不同)
```

缺少可信 logprob 时，可单独拟合 `FeatureSignal(score=...)`。输入范围为 [0, 1]，值越大表示越不确定。表内的 `mode` 区分原始 UCCI 信号和特征适配，两者不能混合拟合或交叉查表。

`fit_isotonic` 先按分数排序，以观测数为权重合并同分样本，再用 PAVA 反复合并错误率逆序的相邻块。最终表保存每个平坦区间的右端点和经验错误率。推理对 `k` 个端点做一次二分查找，复杂度为 O(log k)。恰好落在端点上取该段的值，超出拟合范围时取最近一端。

`tune_escalation` 用独立的两档配对录制，在每个不同的拟合错误率处试切分，并考虑全部升级。优化目标是所选路径的实际费用加上 `error_penalty × 点预测错误数`，其中 `NONE` 也有对应金标。相同概率整组决策。目标相同时优先错误少、其次升级少的选择。执行时，拟合概率高于选定阈值才升级，阈值为 `None` 表示全部升级。任一选中档给出 `NONE` 都记为弃权。结果依赖这批配对数据、账单和错误代价，P12 报告的 `joint_error_bound` 为空。

## P13 · 只接受单一工作流

对于词表中每个标签（含从未采到的标签和 `NONE`），使用 `(抽样次数 − 标签出现次数) / 抽样次数` 计算非一致性分数。各档校准时取真值标签的分数。推理时按冻结词表的顺序保留所有分数小于等于阈值的标签。并列者一起入集，居于词表第四位及更后的候选也参与计算。

`fit_conformal` 将总预算 `alpha` 平分给所有档位。遇到无限循环小数时向下取整，以保证各档预算之和不超过输入预算。对于 `n` 个独立校准样本，第 `k` 档使用从 1 起算的精确秩：

```text
rank = ceil((n + 1) × (1 − alpha_k))
```

- `rank <= n` 时取排序后的第 `rank` 个分数。例如两档平分 0.4 时各得 0.2，4 个校准样本取第 4 个分数。
- `rank > n` 时返回正无穷，文件中编码为 `null`。该档强制升级，即使所有采样一致。末档则弃权。
- 有限阈值下，唯一的工作流直接接受。唯一的 `NONE` 结束并请求澄清。空集或多标签集进入下一档，末档仍有歧义就返回 `NONE`。返回值保留实际经过的各档预测集。

**有限样本保证**为 `P(错误且接受) ≤ Σ alpha_k`。如果接受了错误的单例，则真值必然落在给出该单例的档位集合之外。各档在完整校准总体上控制真值落在集合外的概率，对这些事件取并集即可得到级联界。这个结论要求校准和未来请求在各档的分数可交换，词表、预算、模型、提示词及独立随机抽样协议事先固定。它对随机校准集和新请求取边际概率。一次固定测试集的实际错误比例可能超过这个数。评估按请求计数；比较联合错误率时，留出集也应沿用校准集选取家族代表的方式。测试中有一个可枚举的十例样本，四例接受且全部出错，联合错误率为 4/10，接受后的条件错误率为 4/4。

## 最小回放

在仓库根目录运行以下 Python。例子使用生成的观测，仅演示计算。

```python
from datetime import UTC, datetime
from decimal import Decimal

from datakeel.core.routing_calibration_models import (
    CalibrationObservation,
    FeatureSignal,
    ReplayInput,
    RoutingContext,
    TierReplay,
    TierSpec,
)
from datakeel.harness.routing_calibration import fit_isotonic, tune_escalation
from datakeel.harness.routing_calibration_artifacts import (
    artifact_digest,
    dump_artifact,
    load_artifact,
)
from datakeel.harness.routing_calibration_eval import evaluate_conformal, evaluate_isotonic
from datakeel.harness.routing_conformal import fit_conformal

now = datetime(2026, 1, 1, tzinfo=UTC)
expiry = datetime(2026, 2, 1, tzinfo=UTC)
context = RoutingContext(
    vocabulary=("sort", "audit", "NONE"),
    tiers=(TierSpec(model="small-v1", draws=2), TierSpec(model="strong-v1", draws=2)),
    revision="workflow-prompt-sampler-v1",
)


def case(family, difficult):
    small = ("audit", "sort") if difficult else ("sort", "sort")
    return CalibrationObservation(
        family=family,
        truth="sort",
        replay=ReplayInput(
            context=context,
            tiers=(
                TierReplay(
                    prediction=small[0],
                    samples=small,
                    cost=Decimal("2"),
                    signal=FeatureSignal(score=float(difficult)),
                ),
                TierReplay(
                    prediction="sort",
                    samples=("sort", "sort"),
                    cost=Decimal("5"),
                    point_cost=Decimal("2.50"),
                ),
            ),
        ),
    )


cal = [case(f"cal-{i}", False) for i in range(4)]
test = [case("test-easy", False), case("test-hard", True)]
curve = fit_isotonic([case("fit-easy", False), case("fit-hard", True)], expires_at=expiry)
tuned = tune_escalation(
    curve,
    [case("tune-easy", False), case("tune-hard", True)],
    as_of=now,
    error_penalty=Decimal("20"),
)
table = fit_conformal(cal, alpha=Decimal("0.4"), expires_at=expiry)
p12 = evaluate_isotonic(tuned, test, as_of=now)
p13 = evaluate_conformal(table, test, as_of=now, error_table=curve, bin_edges=(0, 0.5, 1))

assert p12.tier_calls == p13.tier_calls == (2, 1)
assert p13.expected_cost == Decimal("4.5")
assert p13.always_strong_basis == "recorded_point"
assert p13.always_strong_cost == Decimal("2.50")
assert load_artifact(dump_artifact(table), expected_digest=artifact_digest(table)) == table
```

## 怎样读报告

| 字段 | 分母及含义 |
| --- | --- |
| `accepted_coverage` / `abstention_rate` | 接受数 / 总请求数，以及弃权数 / 总请求数 |
| `selective_error` | 被接受且错误的工作流数 / 接受数。零接受时为 `None` |
| `joint_accepted_error_rate` | 被接受且错误的工作流数 / 总请求数 |
| `joint_error_bound` | 可用 P13 表的各档预算之和，与上行实测值分别报告 |
| `brier_score` | 首档点预测的拟合错误概率与实际二元错误的均方差，覆盖可取得有效概率的所有样本 |
| `ece` | 每个非空箱内平均概率与实际错误率的绝对差，按箱内样本数加权 |
| `bin_edges` / `bin_counts` / `calibration_count` | 声明的边界、各箱计数和实际参与概率评估的样本数。默认十个等宽箱，左闭右开，最后一箱包含 1。缺少有效概率时 Brier/ECE 为 `None` |
| `tier_calls` / `expected_cost` | 每档被触达的请求数及每请求平均费用。包括最终弃权请求的已付费用 |
| `always_strong_cost` / `always_strong_basis` | 强档每例都有单次预测费用 `point_cost` 时按单次账单比较；全部缺省时按整个强档批次比较。两种账单口径不能混用 |
| `strong_accepted_coverage` / `strong_selective_error` | 同一批请求用强档点预测时的接受率及条件错误率 |
| `mean_tokens` / `p95_latency_ms` | 实际经过各档的总 token 均值及逐请求串行耗时的最近秩 p95。已触达档缺少相应计量时该项为 `None` |

两档固定单价时，`E[cost] = cost_small + P(escalate) × cost_large`。每次账单金额可变时，第二项取升级子集上的强档条件平均费用。实现逐条累加已触达档的整批费用再取平均。上例两次首档各付 2，只有困难请求加付 5，平均 4.50；直接使用强档点预测平均 2.50。若另做单次贪心调用的 P12 实验，应给它录制对应调用次数与成本。

## 产物、失效与重放

`dump_artifact` 导出带版本号、类型、有效期、拟合家族及 SHA-256 的 YAML 1.2 文本，使用 JSON 兼容语法。可将返回值以 UTF-8 写入 `.yaml`。`load_artifact` 支持此语法，按规范化的类型化内容校验摘要，可用单独保存的 `expected_digest` 核对版本。曲线、调阈后的策略及各档 Conformal 阈值都可以往返；校验和错误或不合法的产物会在加载时报错。

回放显式传入带时区的 `as_of`。缺表、达到失效时间、上下文不匹配时返回弃权。P12 也会在缺少必要分数或信号模式变化时弃权。这个入口从首档已经计费的时点开始，即使提前弃权也会保留首档费用。相同版本内的数据分布变化需要独立留出样本检查。此套件只消费录制值；任何线上建议仍需通过现有意图范围、否定语义、模型限制、预算和审批检查。

确定性回归从仓库根目录执行 `uv run pytest tests/harness/test_routing_calibration*.py -q`。
