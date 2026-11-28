# 记忆合并与留存

两条账单规则只差一个“不”字，也可能给出相反的操作要求。Datakeel 在合并前检查这种差异。需要控制一条记忆在召回中保留多久时，Python 调用方还可以显式指定留存等级。两个机制均在本地确定性执行。设计参考 [FadeMem v2](https://arxiv.org/abs/2601.18642)。

## 哪些记忆可以合并

活动条目超过 `MemoryPolicy.max_entries` 时，合并流程先找同一数据集作用域内的规范化完全匹配，再找字符二元组 Jaccard 相似度至少为 0.8 的候选。每个候选都经过冲突守卫。

| 输入 | 否决条件 | 原因示例 |
| --- | --- | --- |
| 显式事实 | 主体、谓词、值、有效期、极性或适用范围任一槽位不同 | `slot:value`、`slot:time_validity` |
| 自由文本 | 关键数值、上下界或单位不同 | `numeric` |
| 自由文本 | 否定词、允许或禁止等极性标记及其邻近对象不同 | `polarity` |
| JSON 对象候选 | 两段不同正文中至少一段以 `{` 开头，且有一方无法解析为已知事实格式 | `fact_format` |

`FactSlots` 把显式事实表示成普通记忆正文中的 JSON，可经现有写入入口保存。主体和谓词必填。字符串值区分大小写，已声明的值与缺失值独立保留。例如可以将以下内容传给 `create_memory`。

```python
from datakeel.core.memory_models import MemoryCreate
from datakeel.memory.conflict_veto import FactSlots

fact = FactSlots(subject="月度账单", predicate="含退款", value=False, scope="华东")
request = MemoryCreate(content=fact.model_dump_json())
```

`conflict_reason(a, b)` 可直接检查任意一对记忆。`consolidate_with_report(entries, now, policy)` 在 `conflicts` 中返回本次合并遇到的冲突，每项包含两个条目 ID 和原因。原有 `consolidate` 及数据库写入路径执行同一守卫。容量不足时，其中一条仍可能按强度归档，但双方保留独立 ID，删除一条不会循来源关系误删另一条。人工修正过期偏好可对活动 ID 调用 `update_memory` 替换正文。规则只覆盖可识别的槽位和词面差异，复杂条件和隐含矛盾仍需要显式表达。

## 分段衰减与升降级

未指定留存状态时，默认半衰期为 14 天，强度下限为 0.05，原有强化每次加 0.5、最高为 3。显式加入分级时，`RetentionState.from_entry` 先按原策略算出加入时刻的强度。显式 `standard` 和旧策略的半衰期相同，显式状态使用下表的升降级和递减强化规则。

| v1 等级 | 半衰期 | 晋升一级所需的累计成功提问数和强化后强度 | 降级阈值 |
| --- | ---: | --- | --- |
| `ephemeral` | 3 天 | 至少 2 个，强度 ≥ 1.5 | — |
| `standard` | 14 天 | 至少 5 个，强度 ≥ 2.0 | ≤ 0.35 |
| `durable` | 60 天 | — | ≤ 0.75 |

每一段的强度为 `max(0.05, 段首强度 × 2^(-经过天数 / 本段半衰期))`。例如从强度 1 的 `ephemeral` 开始，第 3 天转为 `standard` 时，强度恰好为 0.5。再过 14 天降至 0.25。时钟采用带时区的时间，回拨时按当前段的起点计算。

`strength_at` 只读当前段。`transition` 在指定时刻结算旧段并开启所选等级。`advance` 在调用时刻结算衰减并按低阈值降级，长时间未使用时可连续降两级。各阈值都在观察或成功使用的时刻生效。强度只用于排序，触及下限的条目仍可保留，频繁使用也不会产生事实确认。

## 在召回中使用显式等级

下面假定 `db` 中有一条全局记忆 `memory`，`now` 是本次召回的业务时间。提问标识取自根会话，`finished_at` 和 `provider_succeeded` 分别取自该次尝试的结束时间和执行结果。

```python
from datakeel.core.memory_models import MemoryUseScope
from datakeel.memory.retention import RetentionLevel, RetentionState
from datakeel.memory.service import select_memories

state = RetentionState.from_entry(memory, RetentionLevel.STANDARD, now)
selection = select_memories(db, "monthly billing", retention=(state,), clock=lambda: now)

# provider 调用结束后，用本次实际选中的 ID、根提问和尝试结果更新状态。
scope = MemoryUseScope(root_conversation_id="billing-review", user_message_number=1)
if any(item.id == state.memory_id for item in selection.entries):
    state = state.record_use(scope, finished_at, succeeded=provider_succeeded)
```

同一根会话与用户消息序号对每条记忆只贡献一次。失败返回原状态，随后备用 provider 成功仍可强化。已有 `n` 个成功提问时，下一次成功的增幅为 `(3 - 当前强度) / (4 + n)`。第一次成功后若再次处理同一提问，即使调用来自委派子会话或重试，增幅也是零。

`select_memories` 和 `list_memories` 均接受按 ID 关联的留存快照。存储路径先检查权限与作用域，召回再用投影后的强度排序。跨语种扩展、字面重合门槛、前三条和提示预算沿用现有实现。

每次状态变更返回新快照。需要跨进程重放时，调用方保存 `model_dump_json()` 并用 `RetentionState.model_validate_json()` 恢复。快照记录每个已成功使用的根提问身份，大小随不同提问数增长。内置数据库继续保存原有记忆模型，v1 迁移档案只携带正文与作用域。

给既有数据库强化入口显式传入 `reinforce_memories(..., scope=scope, succeeded=False)` 会跳过写入，后续成功仍可使用同一去重键。现有 Agent 的计量回调没有传递 provider 结果，默认路径仍按首次实际尝试记账，包括失败尝试。需要按成功计数的调用方应在已知结果后传入 `succeeded`。默认计量与导入导出协议详见 [Agent 记忆说明](AGENT.md#explicit-memory--显式记忆)。
