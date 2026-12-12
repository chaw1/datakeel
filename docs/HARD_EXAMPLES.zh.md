# 下一批该复核哪些局部目标？

[English](HARD_EXAMPLES.md) · [标签复核排序](LABEL_QUALITY_RANKING.md) · [训练集切分](TRAINING.zh.md)

`datakeel hard-examples` 在相同复核名额下比较四种选样方法。提供局部图向量和至少一个人工确认的训练集错例，程序先冻结名单，再读取人工复核结论。全程离线，无需业务数据库，不调用模型，也不会改动原标注。

## 复现麦穗示例

在仓库根目录运行。

```sh
uv run datakeel hard-examples demo
```

示例直接生成 12 个二维向量和模拟复核记录，不读取图片。`demo --json` 中的 `fixture` 为 `synthetic-wheat-v1`，编码器质量标为 `not_tested`。以下数字只用来检查计算是否符合预期。

先排除 5 个区域。00 是已确认的错例，01 与它同源，02 和 04 属于测试集和验证集，03 与 02 属于同一个近重组。每种策略从剩下的 7 个区域中选出 3 个。

| 策略 | 复核顺序（区域编号） | 确认有错的条数 | 独立错误数 |
| --- | --- | ---: | ---: |
| 随机抽样 `random` | 10、09、08 | 2 | 2 |
| 风险排序 `risk` | 11、09、10 | 1 | 1 |
| 局部相似 `similarity` | 05、06、07 | 2 | 1 |
| 相似与多样性 `diverse` | 05、08、06 | 3 | 2 |

与种子最相似的 05 和 06 都指向同一个问题 `miss-01`，只算一个独立错误。给相似度过高的候选降权以后，08 进入复核名单。这组模拟数据中，随机抽样也能发现两个独立错误。

## 分开选样、盲审和复验

下面的命令在一个新建的临时目录中复现完整示例。使用自己的数据时，先换成真实请求，再将人工填写的复核表保存为 `reviews.json`，跳过生成模拟答案的命令。

```sh
out=$(mktemp -d)
uv run datakeel hard-examples example request > "$out/request.json"
uv run datakeel hard-examples select "$out/request.json" --json > "$out/selection.json"
uv run datakeel hard-examples template "$out/request.json" "$out/selection.json" > "$out/form.json"
uv run datakeel hard-examples example reviews > "$out/reviews.json"
uv run datakeel hard-examples evaluate "$out/request.json" "$out/selection.json" "$out/reviews.json" --json
```

`select`、`evaluate`、`demo` 默认输出简短的文字报告，`example` 和 `template` 始终输出 JSON。
保留原始请求和名单。`template` 和 `evaluate` 都会用请求重新选样，对比完整结果。即使有人在改动分数后重新计算了校验值，复验仍会失败。图片修订变化后应重新选样。摘要用于核对内容，验证发送人身份还需独立的签名或授权手段。

## 补采数据前先复验切片预测

遇到漏检时，如果原始候选里已经有这个目标，可以先比较筛选规则。这个实验针对单次切片预测保存的主视图候选，与上面的向量选样实验相互独立。

```sh
trial=$(mktemp -d)
uv run datakeel hard-examples example snapshot > "$trial/snapshot.json"
uv run datakeel hard-examples replay "$trial/snapshot.json" > "$trial/baseline.json"
printf '%s\n' '{"min_confidence":0.4,"containment_threshold":null}' > "$trial/changes.json"
uv run datakeel hard-examples replay "$trial/snapshot.json" --policy "$trial/changes.json"
```

使用自己的数据时，可将上面生成的快照换成标注工作台导出的 JSON，或用 `datakeel production candidates TASK_ID REVISION_ID [--actor ACTOR]` 导出。导出步骤会读取业务数据库，要求有权查看目标模型修订，且该修订保存了可用的候选池。快照中含有标识符、模型来源、坐标和标签，请妥善保管。离线重放只需快照副本。

重放时会校验候选池摘要、切片几何、保留顺序和每个被过滤候选的判定。省略 `--policy` 时按原策略复核，变更列表为空。策略 JSON 只覆盖明确提供的字段，可以修改 `min_confidence`、`min_box_area`、`exclude_internal_edge`、`nms_iou_threshold`、`containment_threshold` 和 `containment_max_area_ratio`。把 `containment_threshold` 设为 `null` 可关闭包含去重。切片大小、重叠量和原始接缝距离保持不变。

命令输出完整的 JSON 对照结果。`source_digest` 标识原候选池，`original_policy` 和 `policy` 给出两套实际使用的策略。`before` 与 `after` 包括保留框、过滤原因和数量。`restored`、`removed` 分别列出找回和移除的框及对应过滤依据。本例找回 `cand-00001`（低置信度）和 `cand-00004`（包含去重），保留框从 1 个变为 3 个。变更是否有益仍需人工对照原图确认。重放不能找回模型从未提出的框，也不会修改已保存的草稿。

## 从生产任务的原图开始

还没有局部向量时，可以从[标注工作台](ANNOTATION_WORKBENCH.zh.md)已有的原图生成。假设复核员刚发现一个漏检，手动画出了 `r01`，另一次切片预测里有个值得检查的候选 `r02`。把下方示例保存为 `plan.json`，替换项目、任务、模型修订和候选 ID，并按实际数据填写其余字段。候选 ID 可以从修订历史导出的 JSON 中找到。要比较策略，需要再加入更多不同来源的候选和留出集记录。

```json
{
  "schema_version": "1",
  "project_id": "PROJECT_ID",
  "confirmed_seed_ids": ["r01"],
  "budget": 1,
  "sources": [
    {
      "task_id": "TASK_A", "split": "train",
      "source_group": "scene-1", "duplicate_group": "group-1",
      "regions": [{"region_id": "r01", "box": [12, 8, 44, 36], "risk_score": 0.8}]
    },
    {
      "task_id": "TASK_B", "revision_id": "REVISION_B", "split": "train",
      "source_group": "scene-2", "duplicate_group": "group-2",
      "regions": [{"region_id": "r02", "candidate_id": "cand-00001", "risk_score": 0.6}]
    }
  ]
}
```

- 每个任务列一次。每个区域二选一，填 EXIF 摆正后原图像素的 `box`（左、上、右、下）或填该任务模型修订中的 `candidate_id`。只有引用候选时才填 `revision_id`。被筛掉的候选也可以引用。越界框会被拒绝。
- `risk_score` 必须在本次盲审前确定。请使用中性区域编号。切分、同源和近重组由你提供，程序只检查已声明的关联。计划最多 4 MiB，含 1–128 个任务，每个任务最多 128 个区域，总量最多 5,000。图像只接受单帧，单张最多 16 MiB、16,777,216 像素。透明区域按白底合成，16 位无符号灰度图按全量程映射至 0–255。缺少固定量程的整数或浮点图会被拒绝。
- 两条 `production` 命令都使用本机配置的数据库及对象存储，逐任务检查查询与下载权限、数据版本和原图 SHA-256。下面以本地身份举例。仅在授权的数据环境中执行。

```sh
uv run datakeel production regions plan.json --actor local > request.json
uv run datakeel hard-examples select request.json --json > selection.json
uv run datakeel production review-pack plan.json selection.json --actor local --output review.html
```

`regions` 只取原图像素，把每个区域向外取整后缩放到 32 × 32，按 4 × 4 分块计算颜色和边缘方向，输出 177 维外观向量。它适用于重复纹理和相似外观，不保证识别相同语义。请求的 `origin` 记录原图坐标，模型候选还带有修订号、候选 ID 与候选池摘要。编码参数及 Pillow、NumPy 版本参与指纹计算。变更任一项后请重新选样。

如果目标居中且周围有少量空白，可在 `plan.json` 顶层加入 `"align_edges": true`，减轻选框轻微偏移对相似度的影响。默认关闭。编码前在 128 × 128 的局部图上，分别沿两个方向统计 RGB 相邻像素的差异，取累计强度 2% 至 98% 的中点。每轴平移最多 16 像素，缺口用裁剪区域内的边缘像素延伸。原坐标和盲审图保持不变。此模式使用独立的编码指纹，切换后需重新选样。当偏移本身就是缺陷、边缘被截断或附近有干扰物时，应保留默认设置，并用隔离样本分别评测。

`review-pack` 从原计划重新计算名单，核对一致才会生成离线双语表单。只包含选中区域的去重并集，按盲审顺序排列。最长边缩至 768 像素以内，JPEG 合计最多 32 MiB。文件已存在时拒绝覆盖。表单包含原图局部、名单摘要和匿名编号，不含原区域 ID、原图摘要、策略或排名。请按源数据的权限保管。仅把网页交给有权限的复核员，协调人自己留存请求和名单。熟悉原图的人仍可能认出样本。

复核前先约定一个从局部图就能判断的问题，例如指定区域是否存在缺陷。若需要整图、原始标注或精确像素才能判断，请改用下文的 JSON 表单和受控原图。用浏览器打开 `review.html`，逐张记录判断、实际毫秒数和费用，确认有误时填写独立错误 ID。填写内容仅保留在页面内存中，关闭或刷新前下载 `reviews.json`。网页下载的版本号是 `blind-1`，评测时用原始名单验证匿名编号，拒绝缺项、重复和串用其他批次。把下载结果放到命令工作目录后运行以下命令。

```sh
uv run datakeel hard-examples evaluate request.json selection.json reviews.json --json
```

## 准备选样请求

用 `example request` 查看完整的输入示例。选样请求和手工填写的通用复核文件均为 UTF-8 JSON 对象，`schema_version` 是字符串 `"1"`。标识符采用稳定、中性的 NFC 规范化文本，长度为 1–200 个字符，不含空白或控制字符。摘要为 64 位小写十六进制字符串。

| 字段 | 含义 |
| --- | --- |
| `dataset_id`、`version_id` | 本轮固定的数据集和版本 |
| `encoder_digest` | 编码器权重、裁剪预处理和坐标规则的共同指纹，每行必须一致 |
| `confirmed_seed_ids` | 1–32 个不同的训练集错例区域 ID，漏检时可从人工确认的框提取局部图 |
| `budget` | 每种策略 1–200 个名额，合并四份名单后实际需要复核的条数最多可达预算的四倍 |
| `random_seed`、`diversity_weight` | 随机种子为无符号 32 位整数，默认 0。冗余惩罚权重取值 [0, 1]，默认 0.4 |
| `rows` | 完整局部区域池，包括种子和用来判断样本是否与验证集、测试集重合的记录 |

每行需提供全局唯一的 `region_id`、原图 `sample_id`、原图内容摘要 `content_revision`、所属切分 `split`（`train`、`val`、`test`）、同源组 `source_group`、近重组 `duplicate_group`、`encoder_digest`、非零向量 `vector` 和复核前已知的风险分数 `risk_score`（取值 [0, 1]）。同源组可用采集片段 ID，近重组可用去重聚类 ID。独立样本各用一个唯一组 ID，统一填写 `none` 会把它们连成同一组。请另存能从区域 ID 找回局部图的映射。

只要样本 ID、原图内容摘要、同源组或近重组中有一项相同，两个区域就属于同一组，这种关联可以传递。种子与验证集或测试集有交集时，整次请求会被拒绝。程序排除与种子或留出样本有关联的所有区域，记录原因。每种策略对剩下的每组最多选择一个区域，名额不足时在 `shortfall` 报告缺口。离线选样依赖调用方给出的元数据，不能识别遗漏的记录、核实原图字节或发现未提供的关联。

手动合并带有 `origin` 的请求时，同一个任务只能指向一张原图，同一修订只能属于一个任务和候选池，同一修订内的候选编号只能对应一个框。矛盾的记录会在选样前被拒绝。不同修订可以复用候选编号，不同图片也可能产生相同的候选池摘要。

## 阅读选样证据

- `random` 用固定种子先对组做散列抽样，再在组内选择区域。
- `risk` 按输入的风险分数降序排列。计算分数时应隔离本轮评测答案。
- `similarity` 精确计算与各个种子的余弦相似度，取最大值排序。
- `diverse` 首选最相似的区域，后续分数为 `(1 − 权重) × 相似度 − 权重 × 冗余度`。冗余度为与同一名单内已选局部区域的最大正余弦相似度，无正值时取零。

向量坐标先取有限的 float32 值，再计算摘要和相似度。严格成比例的向量同向时余弦得分为 1，反向时为 −1。分数相同时按区域 ID 排序。每项记录名次、原图修订、最近的种子、相似度、风险分、策略得分和适用时的冗余度。`request_digest` 包含规范化后的全部请求内容，也覆盖被排除的区域。`selection_digest` 覆盖冻结的选样报告。调整请求中各行的顺序不会改变摘要。

## 填写复核结果

使用 `hard-examples template` 生成的通用 JSON 表单时，给复核员提供表单和对应的局部图。这个表单保留原编号，适合需要自行对照原图的流程。表单将各策略选中的区域合并去重，按摘要排序。请用不带策略名或既有结论的中性 ID，保留原有的 `selection_digest`、`region_id` 和 `content_revision`。

- 确认有误后，用稳定的错误 ID 替换空白的 `error_id`，同一个实际错误才复用同一 ID。确认无误填写 JSON 的 `null`。空字符串和缺失字段均会被拒绝。
- `review_ms` 填写实际耗时，取 1–86,400,000 的整数毫秒数。按同一口径记录 `cost_nanos`，取 0–10,000,000,000,000 的整数，单位为人民币纳元，10 亿纳元等于 1 元。
- 名单并集中的每个区域都要复核一次。缺少、多出、重复的区域或错误的修订号都会使评测失败。

各策略根据自己选中的复核记录分别计算成本。多份名单可能重叠，不能将四项费用直接相加。`independent_errors` 统计去重后的非空错误 ID，`errors_per_hour` 和 `cost_per_error_nanos` 分别表示每小时发现的独立错误数和每个独立错误的成本，分母为零时返回 `null`。如需验证模型收益，应另行按来源隔离测试集，固定训练方案，重新训练后比较召回率和误检情况。

## 规模和失败行为

请求、名单和复核文件分别最多 128、16、4 MiB。重放快照最多 8 MiB，策略文件最多 16 KiB。选样输入 1–5,000 个区域，每个向量的维度相同，范围为 1–2,048，总坐标数最多 4,194,304。按保守上限估算，超过 250,000 对比较或 134,217,728 次坐标乘积时拒绝运行。数据量过大时可以缩小候选池或降低预算。

退出码 0 表示计算成功，可能有名额缺口。文件超限、字段重复、未知字段、非法数值或复验失败时返回 2，诊断信息写入标准错误，标准输出不留残缺报告。
