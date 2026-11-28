# 注册指标的 SQL 语义反例验证

`datakeel metric-verify` 在合法小表上运行生产编译器为指定指标生成的 SQL，并将结果与独立 Python 求值器对照。一次分歧就能给出可重放的反例。给出 `reference_metric` 时，还可以检查同一问题在两次业务修订之间是否改变了答案。

## 运行与重放

下面的文件可直接保存为 `metric.yaml`。它检查三月份已完成订单的总金额，金额列允许 NULL。

```yaml
metric:
  definition:
    id: sales
    name: Sales
    description: Completed order amounts
    owner: Retail
    measure:
      table: bench/main/orders
      column: bench/main/orders/amount
      aggregation: sum
    time:
      column: bench/main/orders/booked
    filters:
      - {column: bench/main/orders/status, value: completed}
query:
  dialect: sqlite
  time_range: {start: '2024-03-01', end: '2024-04-01'}
profile:
  columns:
    - {name: amount, kind: integer}
    - {name: booked, kind: date}
    - {name: status, kind: text}
    - {name: id, kind: integer}
  primary_key: [id]
seed: 0
```

```sh
uv run datakeel metric-verify --profile metric.yaml --witness-out witness.json
uv run datakeel metric-verify --replay tests/metrics/witnesses/count_star.json
```

第一条命令在发现反例时才写入 `witness.json`。第二条可直接重放已随仓库保存的 COUNT 反例。程序从标准输出返回 JSON。也可使用 `.json` 格式的输入文件。输入不完整或存在未知字段时，诊断写入标准错误。

| 退出码 | 结果 | 含义 |
| --- | --- | --- |
| 0 | `NO_COUNTEREXAMPLE_WITHIN_BUDGET` | 在报告列出的方言、数据库版本和预算内，每个已执行实例均得到一致结果。有限搜索不能证明等价。 |
| 1 | `COUNTEREXAMPLE` | 已找到合法的、按行删除最小化的分歧，详见 `witness`。成功重现分歧的 replay 也返回 1。 |
| 2 | `UNRESOLVED` 或输入错误 | 检查 `reason` 或标准错误。缺少原生数据库工具、超时、截断、无法表示的语义或最小化预算耗尽均无法给出验证结论。 |

CLI 在应用设置、目录和事实库初始化之前分派。验证 profile 只描述指标、请求和生成表的结构。SQLite 每次新建私有文件，只支持 `main` schema。PostgreSQL 需要本机可执行的 `initdb`、`postgres`、`pg_ctl` 和普通用户权限。选择 `query.dialect: postgres` 会启动独立临时集群，使用私有 Unix socket、UTF-8、C 排序规则及 UTC，读查询使用只有 SELECT 权限的角色。集群在本次检查结束时关闭并清理。既有业务连接和 `DATAKEEL_TEST_DATABASE_URL` 均不参与该流程。

## 求值合同

- `sum`、`avg`、`min`、`max`、`count` 和 `count_distinct` 都忽略 NULL 度量值。COUNT 统计非空值，COUNT DISTINCT 统计非空唯一值。无分组的空输入返回一行，两种 COUNT 返回 0，其余返回 NULL。有分组的空输入返回零行。布尔维度支持切片、分组及去重计数。SQLite 的布尔投影为 0/1，PostgreSQL 的布尔投影为 false/true。
- 注册过滤器、请求过滤器和维度切片共同以 AND 生效。支持 `eq/ne/in/gte/lte`。与 NULL 的 `eq/ne` 表示 IS NULL / IS NOT NULL。空 IN 列表永不命中，IN 列表中的 NULL 不会匹配 NULL 行。维度通过注册 ID 解析到列，切片是等值筛选。
- 时间范围使用指标本次修订选定的字段，起日零点包含，止日零点排除。原始时间支持 ISO 日期及秒精度无时区时间戳 `YYYY-MM-DD HH:MM:SS`。日、月、季度、年分桶均输出桶首日期。NULL 时间在范围过滤中被排除，在没有范围过滤的分桶查询中形成 NULL 组。
- 分组键依次为 `query.group_by` 指定的维度和可选时间桶。默认比较列名及带类型的行多重集，重复行出现的次数必须一致。只有声明 `ordered: true` 才比较返回顺序，按分组键升序，SQLite 中 NULL 在前，PostgreSQL 中 NULL 在后。
- 整数域取共同支持的有符号 32 位，八行整数求和精确。AVG 使用有理数计算后转换为输出浮点数。浮点 SUM/AVG 的相对和绝对容差均为 `1e-12`，分组键、MIN/MAX 以及整数结果均进行精确比较。存在溢出风险、严重相消或非有限结果时返回未决。生产执行器会把 Decimal 转为 float，这个合同不提供精确货币、汇率、重述或额外舍入规则的认证。

## 生成、执行与证据范围

`profile.columns` 的顺序就是反例中每行值的位置。支持 `integer/real/boolean/text/date/timestamp`、`nullable`、列级 `unique`、主键、复合唯一键，以及数值列的闭区间 `minimum/maximum`。合法性在纯 Python 检查器和临时库 DDL 中各检查一次。主键不接受 NULL，唯一键允许含 NULL 的重复键。其他完整性约束列入 `profile.unsupported_constraints`，其他业务义务列入 `required_semantics`，两者有内容时返回未决。

生成器从两个不同值、可用的 NULL、过滤与切片字面量、日期边界及邻值构造候选。它先尝试 0、1、2、4、8 行，按两版定义构造满足或改变单个谓词的行，再以固定种子补充组合。约束可能减少可行行数或使搜索提前遍历完候选。默认且最高为 64 个实例、每表 8 行，两个上限均可下调。一次删行后若相同类别的分歧仍存在，就保留更小的表继续尝试，直到删除任意一行都不能保留该分歧。搜索和最小化共享实例上限，重复遇到同一张表复用本次观察。这里的最小性指单行删除意义上的最小性。

每个合法实例先事务性写入，再用生产 `compile_metric` 的原始 SQL 和 `execute_queries` 只读路径取数。两版 SQL 读取同一数据库快照。独立求值器只读取冻结定义、请求及行值，直接用 Python 筛选、分组和聚合。报告中的 `instances` 包含 `minimization_instances`。`generation_ms` 记录取候选的时间，`execution_ms` 记录装载行和运行受限查询的时间。两者均不包含启动临时集群的开销。`coverage` 列出实际观察到的表大小、重复值、谓词命中与排除、NULL 和区间位置，谓词序号依次对应注册过滤器、请求过滤器、切片。

`SqlWitness` 保存完整请求、指标版本与定义摘要、查询与 schema 摘要、种子、预算、数据库版本、最小表及其 SHA-256、实际执行的 SQL 与绑定参数、实际和预期结果。重放会校验范围和行值，限定 SQL 使用生成表及受支持的确定性表达式，重新跑原生查询并重新求 Python 结果。两份结果均须与记录吻合。更换同一方言的数据库版本后，成功重现会生成绑定新版本的结果。另一种方言必须单独运行。

## 跨修订

在示例 YAML 中加入同一指标的旧 `MetricCard` 作为 `reference_metric`，保留新定义于 `metric`。请求字段 `prior_scope_digest` 可填写之前报告的 `scope.scope_digest`。该摘要覆盖完整定义（含描述及同义词）、请求、维度、schema、生成范围、比较策略、套件版本及数据库版本。报告用 `evidence_binding` 标记 `current/stale/not_supplied`，每次仍运行原生检查。

两版 SQL 各自先与对应修订的独立求值结果比较，偏差归为 `compiler` 或 `reference_compiler`。两版都符合各自定义、但对同一张表的答案不同时，反例归为 `revision`。仅修改描述、同义词或版本会改变证据绑定，仍可能在所有测试实例上一致。用旧请求和新请求各运行一次即可覆盖两版定义与两个报告请求的四种组合。

## 验收语料

所有突变使用相同生成器。每个用例先检查正确控制组，再引入单一改动，最后移除测试注入，直接从 JSON 重放。在 SQLite 3.53.1、种子 0 下，8/8 个要求的家族及 1 个附加家族均检出，9 个对应控制组零误报，9 个突变零未决。生成这组反例的一次观测合计为候选生成 4.30 ms、装载与查询 228.40 ms，包含最小化，不含控制组和重放。

| 改动 | 最小行数 | 可重放样本 |
| --- | ---: | --- |
| 省略注册过滤器 | 1 | [omit_registered_filter.json](../tests/metrics/witnesses/omit_registered_filter.json) |
| 结束日也计入 | 1 | [inclusive_upper_boundary.json](../tests/metrics/witnesses/inclusive_upper_boundary.json) |
| 错用另一个时间字段 | 1 | [wrong_time_field.json](../tests/metrics/witnesses/wrong_time_field.json) |
| COUNT(column) 改为 COUNT(*) | 1 | [count_star.json](../tests/metrics/witnesses/count_star.json) |
| 漏掉 DISTINCT | 2 | [omit_distinct.json](../tests/metrics/witnesses/omit_distinct.json) |
| SUM 改为 MAX | 2 | [wrong_aggregate.json](../tests/metrics/witnesses/wrong_aggregate.json) |
| 把结果当集合，遗漏重复的投影行 | 2 | [duplicate_result_rows.json](../tests/metrics/witnesses/duplicate_result_rows.json) |
| 修订后沿用旧证据，纳入统计的订单范围已变化 | 1 | [stale_revision.json](../tests/metrics/witnesses/stale_revision.json) |
| AVG 改为整数除法 | 2 | [integer_division.json](../tests/metrics/witnesses/integer_division.json) |

原生控制还覆盖六种聚合与四种时间粒度的交叉组合、过滤器、切片与等价请求、NULL 排序，以及元数据、过滤条件、时间列、聚合方式在两个报告请求下的修订对比。PostgreSQL 测试独立检查原生查询、NULL 顺序、四种时间粒度及修订反例重放。缺少本地服务端工具时，测试报告显示跳过，CLI 返回未决。上述测量来自 SQLite。

### 复核命令

```sh
uv run pytest tests/metrics tests/harness/test_metric_verify*.py tests/cli/test_metric_verify*.py -q
uv run python scripts/check_size.py
uv run python scripts/check_boundaries.py
uv run python scripts/check_public_worktree.py
uv run lint-imports
```

本次快速门禁共 255 项测试通过，4 项 PostgreSQL 相关测试跳过（1 项既有方言矩阵测试、3 项私有集群测试）。源码大小、存储边界和公开工作树检查通过，5 条分层合同均满足。变更的 Python 文件通过 Ruff 检查、Ruff 格式检查和定向严格类型检查。主干集成时可在装有 PostgreSQL 服务端工具的普通用户环境复跑同一组测试，补上原生 PostgreSQL 执行记录。
