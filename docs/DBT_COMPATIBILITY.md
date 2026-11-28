# dbt 指标导入兼容性

运行 `datakeel import dbt` 后，在 JSON 摘要的 `notes` 中查找指标的 dbt `unique_id`。即使整个项目导入成功，某个指标也可能还需要补全定义。在已初始化的本地 Datakeel 环境中，从仓库根目录导入车队样例即可查看两种结果。

```sh
uv run datakeel import dbt --source-id fleet \
  --manifest tests/fixtures/dbt-fleet/v12/manifest.json \
  --catalog tests/fixtures/dbt-fleet/v12/catalog.json
```

样例中的 `metric.fleet.fleet_distance` 以天为粒度汇总 `distance_km`，草稿带有可供审阅的指标定义。`metric.fleet.long_trip_count` 有日期过滤条件，对应的报告条目以 `dbt metric metric.fleet.long_trip_count [unsupported_filter]` 开头，后接修复建议。直接去掉过滤条件会把其他日期的行也算进去。

## 支持转换（supported）

下列条件同时满足时，导入器生成 `MetricDefinition`。草稿仍需经过人工审阅、签批和执行才能生效。[指标草稿确认流程](METADATA_IMPORTS.md#指标草稿需要人工确认)

- 指标类型为 `simple`，`type_params.measure` 是度量名或包含 `name` 的对象。指标及度量引用均无过滤条件，引用也未启用 `join_to_timespine` 或设置 `fill_nulls_with`。
- 该度量名在导入的所有 semantic model 中只有一个匹配项，所在模型解析到一张已导入的表。度量直接引用该表的一列，省略 `expr` 时使用度量名。支持 `sum`、`count`、`avg`、`min`、`max` 和 `count_distinct`，且未设置 `agg_params` 和 `non_additive_dimension`。
- 能从指标或其 semantic model 取得负责人。度量的 `agg_time_dimension` 优先于模型的 `defaults.agg_time_dimension`。它必须指向唯一的 `type: time` 维度，映射到同表的一列，并明确指定 `day`、`month`、`quarter` 或 `year` 粒度。

## 保留草稿（retained draft）

无法直接转换的指标保留源声明，草稿的 `definition` 为 `null`。每条诊断说明该指标遇到的第一个阻塞原因。在 manifest 的 `metrics` 中找到对应声明，按建议修复后重新生成产物，使用原 `--source-id` 导入即可看到更新后的结果。支持性资源位于 `semantic_models`，也保留为草稿，供追溯度量和时间维度的来源。指标诊断只针对 `metrics`。

| 报告中的原因码 | 排查与修复 |
| --- | --- |
| `unsupported_metric_type` | ratio、cumulative、derived 等类型需要保留原有计算口径。如需在 Datakeel 使用，由负责人提供业务等价、可用单表度量表达的定义。 |
| `unsupported_filter` | 指标或度量引用带有过滤条件。将相同条件落实到上游 dbt 模型，再引用筛选后的数据。 |
| `unresolved_measure`、`ambiguous_measure` | 度量未解析时，核对 `type_params.measure` 与 `measures[].name`。存在多个匹配时，为同名度量分别命名并更新引用。 |
| `unresolved_table`、`ambiguous_table` | 检查 semantic model 的依赖，确保目标表包含在 manifest 中且能唯一定位。需要跨表时，先在 dbt 建好表达该业务关系的模型。 |
| `missing_owner` | 在指标或其 semantic model 的 `meta.owner` 或 `config.meta.owner` 填写负责人。 |
| `missing_time_field` | 设置 `agg_time_dimension` 并声明同名时间维度。 |
| `unsupported_time_field` | 检查同名时间维度是否唯一、类型是否为 `time`，以及粒度是否显式声明。仅在符合业务口径时选择受支持的粒度。 |
| `missing_physical_column` | 核对度量列和时间列的名称、大小写与别名，用同一次构建的 manifest 和 catalog 重新导入。 |
| `non_column_expression` | 在上游模型计算表达式并导出具名列，让 `expr` 直接引用该列。 |
| `unsupported_aggregation` | 检查 `agg` 和 `agg_params`。若替换聚合会改变结果，保留草稿。 |
| `time_spine`、`unsupported_null_fill` | 在上游模型实现相同的缺期补齐或空值填充逻辑，再对产出的列定义度量。 |
| `non_additive` | 核对 `non_additive_dimension` 的取值规则。例如期末余额只能取对应时点。在目标粒度上验证结果后再映射。 |

每次导入按完整 `unique_id` 排序，最多展示 100 条指标诊断。每条最长 512 个字符。标识中的空格、斜杠等特殊字符使用百分号编码，过长时保留前缀并追加原始标识的 SHA-256。超出条数时，末尾的 `Omitted N additional dbt metric diagnostics.` 给出省略数，所有草稿仍可在目录中查看。重复导入相同产物会得到相同诊断，诊断文字的变化不会产生新的指标源指纹或目录版本。

## 拒绝输入（rejected input）

必须提供 `manifest.json`。其 `metadata.dbt_schema_version` 必须为 dbt 官方 manifest v10、v11 或 v12 的 schema URL。缺失或未知版本，以及结构不合法的产物（例如把 `metrics` 写成数组）会导致整次导入失败，之前发布的目录版本仍可使用。

`catalog.json` 和 `run_results.json` 均可省略。缺少 catalog 时，导入器沿用该来源上次反射的列。首次导入仍可使用 manifest 声明的列。报告的 `retained_columns` 给出沿用的列数，`notes` 在指标诊断之前列出列保留说明。
