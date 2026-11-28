# 通过 MCP 发现和读取证据

`find_evidence_refs` 返回配对样本的证据卡片。客户端可以先看样本的证据状态、质量分和数据切分，再对选中的 URI 发起一次 `resources/read`，取得该来源版本的证据详情。此工具仅注册在 MCP 网关。

## 从卡片读取详情

1. 从 `datakeel://datasets` 选择有权查询的数据集。调用 `find_evidence_refs` 时传入 `dataset_id`。如果服务端已经用 `--dataset` 绑定了数据集，调用参数可以直接是 `{}`。
2. 读取 `structuredContent.cards`。每张卡片同时对应一个 MIME 类型为 `application/json` 的标准 `resource_link` 内容块。只支持文本内容块的客户端可以解析同一响应里的 JSON 文本，取得完整卡片、URI 和翻页信息。
3. 将卡片的 `uri` 原样传给 `resources/read`。返回的 JSON 包含 `asset_ref`、`dataset_id` 和 `source_version`，可与选中的卡片核对。有数据时，详情还包括 caption、证据锚点、标注框、近重复关系及断言的当前审核状态。

以下是一个结构化响应示例，ID 和数值均为示意。

```json
{
  "cards": [
    {
      "dataset_id": "scenes",
      "asset_id": "scene-007",
      "source_version": "v1",
      "evidence_states": ["absent", "present"],
      "assertion_statuses": ["candidate"],
      "quality": 93.0,
      "split": "train",
      "uri": "datakeel://datasets/scenes/versions/v1/evidence/scene-007"
    }
  ],
  "total": 2,
  "next_cursor": "scene-007",
  "truncated": false
}
```

`evidence_states` 汇总查询中可见断言的 `present`、`absent`、`unknown` 值，`assertion_statuses` 汇总这些断言的审核状态。空数组表示没有观察到对应的值。想知道哪个概念被测得缺失，或查看已拒绝的断言，请读取详情。卡片仅公开标识、枚举状态、质量分、切分和 URI。原始 caption、存储键、本机路径和对象字节均不进入卡片或文本回退。

## 分页和权限

- `page_size` 默认为 20，可取 1–20 的整数。按资产 ID 排序。将 `next_cursor` 作为下一次同数据集查询的 `cursor`，直到其值为 `null`。
- `total` 是底层证据查询本次选中的样本数，上限为 1,000。若匹配数超过该上限，`truncated` 为 `true`。例如有 21 个样本时，默认第一页有 20 张卡、`total=21`、`truncated=false`，第二页有 1 张卡。
- `all`、`readonly`、`governance` 提供此工具和资源模板。profile、数据集锁定和查询身份由服务端配置。已锁定的网关会拒绝请求中的其他数据集，并核对相关证据来源的归属。发现调用和拒绝的隐藏工具调用会写入调用审计。
- 模板为 `datakeel://datasets/{dataset_id}/versions/{source_version}/evidence/{asset_id}`。每次读取都核对原始不可变清单中的配对样本和当前查询授权。将同一文件 ID 换到后续快照也会被拒绝。来源版本固定，审核结论和访问授权按读取当时的状态生效，撤权后旧链接立即失效。
- URI 的每个 ID 是长度 1–128 的单个路径段，字符限于 ASCII 字母、数字及 `-._~`，且不能是 `.` 或 `..`。协议端拒绝百分号编码、额外路径段、查询串和片段。读取只解析此网关已注册的资源。证据读取不会启动工作流、执行动作或调用模型。

## 已实测的 SDK 和传输

| 传输 | 实测入口 | 协商协议 |
| --- | --- | --- |
| stdio | 公共 CLI 子进程，经 stdin/stdout 连接 | `2025-11-25` |
| Streamable HTTP | 本机回环监听器的 `/mcp` | `2025-11-25` |
| legacy SSE | 本机回环监听器的 `/sse` | `2025-11-25` |

使用仓库锁定的 FastMCP 4.1.3、Python MCP SDK 2.3.0 和 mcp-types 2.3.0。上述三种传输均使用 FastMCP 客户端的 `mode="legacy"`。测试从 21 个本地生成并提取证据的样本翻页到第 21 个，再读取其来源详情，同时验证声明的输出 schema、链接和 JSON 文本回退。

授权测试在隔离的 SQLite 和 PostgreSQL 17.11 数据库上运行，覆盖重复文件 ID、版本替换、跨数据集的近重复关系、嵌套 caption 来源、授权撤销和隐藏工具调用。stdio 子进程使用专用 SQLite 文件，两种 HTTP 传输使用测试夹具分配的数据库。可在本地重跑这组证据引用测试：

```bash
uv run pytest -q tests/mcp/test_evidence_ref_*.py
```

## 可选的 GUI 客户端手动验证

本次自动化验证使用 SDK，尚未实测 GUI 客户端。已有个人本地 demo 数据时，从同一工作目录、使用同一数据库配置启动只读网关：

```bash
uv run datakeel mcp --transport streamable-http --host 127.0.0.1 --port 8766 --profile readonly
```

在支持 MCP 资源读取的客户端选择 Streamable HTTP，连接 `http://127.0.0.1:8766/mcp`。打开数据集目录，取配对图像证据数据集的 ID。调用 `find_evidence_refs`，参数填入 `{"dataset_id":"你的数据集ID","page_size":1}`，打开第一条资源链接并核对 `source_version`。如果界面仅呈现文本，可从 JSON 中复制 `cards[0].uri` 到客户端的资源读取入口。记录客户端名称、版本、能否展示链接及读取结果，即可区分该 GUI 的显示能力与 SDK 层的验证结果。
