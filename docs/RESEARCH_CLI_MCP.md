# 离线研究 CLI 与 MCP 执行树回查

四条 CLI 从指定的本地 JSON 文件读取输入，在本机计算。省略 `--json` 时，标准输出是文本摘要；加上它可取得一份完整的 JSON 报告。退出码 `0` 表示计算完成，包括发现可疑标签、建议保留标题或路由弃权。输入文件不可读、格式或参数无效时，退出码为 `2`，错误信息在标准错误中。运行这些命令无需设置业务数据库、模型凭证或服务地址。

## 生成一组可直接运行的输入

在仓库根目录运行。以下数据全部在新建的临时目录中生成。

```sh
research_dir=$(mktemp -d)
uv run python - "$research_dir" <<'PY'
import json
import math
import sys
from hashlib import sha256
from pathlib import Path

directory = Path(sys.argv[1])

def save(name, data):
    (directory / name).write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")

samples, rows = [], []
for i, probability in enumerate([0.125, 0.125, 0.875, 0.75, 0.75, 0.75]):
    sid = f"image-{i}"
    target = {"sample_id": sid, "content_revision": sha256(sid.encode()).hexdigest(),
              "group": "orchard", "observed_label": "apple" if i >= 3 else "other"}
    samples.append(target)
    rows.append({**target, "p1": probability, "predictor_digest": "a" * 64,
                 "training_group": "orchard", "fold_id": f"fold-{i % 2}",
                 "provenance": "out_of_fold"})
save("predictions.json", {
    "artifact": {"schema_version": "1", "class_order": ["other", "apple"],
                 "predictor_scope": "group_specific", "rows": rows},
    "snapshot": {"samples": samples},
})

save("edges.json", [
    {"source_id": "a", "target_id": "b", "score": 0.9, "kind": "dhash"},
    {"source_id": "b", "target_id": "c", "score": 0.8, "kind": "text"},
])
caption = {"caption": "apple", "pixel_sha256": "b" * 64}
save("captions.json", {"retained": [{"asset_id": "a", **caption}],
                       "removed": [{"asset_id": "b", **caption},
                                   {"asset_id": "c", "caption": "apple blossom"}]})

save("layout.json", {
    "schema_version": "1", "adapter_version": "layout-v1", "source_id": "page-scan",
    "pages": [{"page_no": 1, "width": 100, "height": 100}],
    "blocks": [{"block_id": "line-1", "page_no": 1, "kind": "paragraph",
                "bbox": {"left": 1, "top": 1, "right": 50, "bottom": 8},
                "text": "Cafe\u0301 茶"}],
})

context = {"vocabulary": ["sort", "inspect", "NONE"], "revision": "recording-v1",
           "tiers": [{"model": "small", "draws": 2}, {"model": "large", "draws": 2}]}

def observation(family, hard):
    small = ["inspect", "sort"] if hard else ["sort", "sort"]
    probs = [0.5, 0.5] if hard else [0.875, 0.125]
    tiers = [
        {"prediction": small[0], "samples": small, "cost": "0.25",
         "signal": {"mode": "top_two_logprob", "logprobs": [[math.log(p) for p in probs]]}},
        {"prediction": "sort", "samples": ["sort", "sort"], "cost": "2"},
    ]
    return {"family": family, "truth": "sort", "replay": {"context": context, "tiers": tiers}}

save("observations.json", {
    "calibration": [observation(f"fit-{i}", i >= 2) for i in range(4)],
    "evaluation": [observation("test-easy", False), observation("test-hard", True)],
    "as_of": "2026-01-01T00:00:00Z", "expires_at": "2026-02-01T00:00:00Z",
})
PY
```

## 审计标签

```sh
uv run datakeel audit-labels "$research_dir/predictions.json" --top-k 1 --json
```

`artifact` 保存预测结果，`snapshot.samples` 提供独立取得的当前标签、分组和内容版本。只有匹配当前快照的预测才能进入排序。二分类可传 `p1` 表示 `class_order[1]` 的概率，也可用 `probabilities` 按声明的类别顺序给出完整分布。可选 `policy` 默认为 `{"metric":"self_confidence","min_per_class":3}`，另支持 `normalized_margin`。默认返回全部排序结果，`--top-k` 接受正整数，分组诊断始终使用完整的符合条件的样本。

示例的首位是 `image-2`，怀疑度为 `0.875`。报告的 `class_order`、`predictor_scope`、`schema_version` 和 `policy` 标识本次审计口径。`ranked` 保留原预测行、两种质量分数、`suspicion`、来源问题和是否触发阈值冲突。`groups` 给出每组的证据模式、原因、正负类样本数与两个阈值，`excluded` 给出被排除的预测及原因，`missing_prediction_ids` 列出缺少预测的样本。[标签排序与阈值说明](LABEL_QUALITY_RANKING.md)

## 审计复核批次和标题

```sh
uv run datakeel audit-review-batches "$research_dir/edges.json" --max-cluster 2 --captions "$research_dir/captions.json" --json
```

输入直接相似边数组，每条边包含 `source_id`、`target_id`、`kind` 和 `score`。另可传 `{"edges":[],"asset_ids":["isolated"]}` 纳入孤立资产。`--max-cluster` 默认为 8。可选标题文件使用 `retained` 和 `removed` 指定提议保留与移除的记录，`verdicts` 可提供定向配对判断。运行命令只生成复核报告。

`projection.batches` 给出成员、直接观测到的边和待比对数，`max_cluster_size` 和 `review_pair_count` 分别给出上限和全批次比对总数。`skipped_bridges` 记录会使批次超限的桥接边和两端当时的规模。本例生成 `[a,b]` 和 `[c]`，跳过 `b → c`。`captions.findings` 记录每个拟移除标题的状态、保留方见证 ID 和依据，`recommend_keep_ids` 建议保留缺乏等价见证的 `c`。省略标题文件时 `captions` 为 `null`。[复核批次与标题证据](REVIEW_BATCHES.md)

## 按版面分块并回溯原文

```sh
uv run datakeel chunk-document "$research_dir/layout.json" --max-chars 3 --max-tokens 3 --json
```

提交原始 UTF-8 编码的 `layout-v1` 文件，保留页码、块的阅读顺序、矩形坐标与内容。默认每块最多 800 个字符、256 个估算 token。算法用 UTF-8 字节数保守估算 token，同时满足两项上限。示例被拆为 `"Caf"`、`"é "`、`"茶"`。

`projection.raw_bytes_sha256` 校验原始文件字节，`projection.nfc_text_sha256` 校验规范化文本的 UTF-8 字节。投影还给出 `source_id`、输入及适配器版本、适配器摘要、页信息、文本和原始块到字符区间及坐标的映射。`chunks` 中每块携带相同的来源标识和摘要，以及文本、`heading_path`、`block_types`、`page_numbers`、`table_integrity` 与 `token_estimate`。按顺序拼接各段 `projection.text[start:end]` 可从 `source_spans` 还原块文本。区间按 NFC 文本的 Unicode 码点计数，左闭右开。[文档交换格式与分块](DOCUMENT_INTERCHANGE.md)

## 校准路由并检查实际成本

```sh
uv run datakeel calibrate-routing "$research_dir/observations.json" --alpha 0.4 --json
```

`calibration` 和 `evaluation` 都是带有真值和家族标识的录制观测。校准集每个家族只取一个代表，评估集与校准集的家族必须分离。`expires_at` 定义产物有效期，`as_of` 定义回放时刻，两个时间都带时区。每档的 `cost` 是该档全部采样的实际花费。可用首档 `top_two_logprob` 计算 UCCI 分数，或用独立拟合的 `feature_score`。总误差预算 `--alpha` 默认为 `0.1`，取值严格介于 0 和 1 之间。

- `isotonic` 的 `endpoints`、`rates` 是按首档不确定性拟合的分段右端点和错误率。本例为两个区段，错误率分别为 0 和 1。
- `conformal.thresholds` 记录各档预算 `alpha`、样本量 `n`、有限样本秩 `rank` 和阈值 `cutoff`。两个表都携带冻结上下文、拟合家族与有效期。预算 0.4 平分到两档后，4 个样本的秩为 4。换用默认预算则秩为 5，阈值 `null` 表示正无穷，该档继续升级或在末档弃权。
- `evaluation` 用保序表评估首档错误率预测，并在留出集回放 Conformal 级联。报告给出接受数、弃权率、错误数及其分母、有限样本联合错误界、每档调用次数、平均成本、始终使用强档的参照成本、可靠性指标和已记录的 token/耗时。本例用预算 0.4 时调用次数为 `[2,1]`，平均成本为 1.25，弃权率为 0。默认预算下两个请求都弃权，平均成本为 2.25。[路由报告字段与分位数计算](ROUTING_CALIBRATION.md)

## 通过 MCP 查看一个会话的执行树

将 MCP 客户端的 stdio 启动命令配置为以下命令，并将 `DATASET_ID` 替换为会话所属的数据集 ID。网关读取该 Datakeel 实例里已经持久化的执行记录。已有网关也可使用 SSE 或 Streamable HTTP。

```sh
uv run datakeel mcp --transport stdio --profile readonly --dataset-id DATASET_ID
```

现有启动参数 `--dataset` 同样可用。在客户端的 `tools/list` 找到 `get_trace_tree`。它在 `readonly` 和 `all` 两个 profile 中可见。其他三个专用 profile 会拒绝直接调用。使用原始会话 ID 调用 `tools/call`。以下是请求的 `params`。

```json
{"name":"get_trace_tree","arguments":{"conversation_id":"YOUR_CONVERSATION_ID"}}
```

成功响应的 `structuredContent.content.roots` 是根节点数组。沿 `children` 展开，可从计费分组（`root`）看到会话和委派专家（`agent`），以及各自的模型调用（`model`）和已完成的工具调用（`tool`）。同一节点的 `trace_id`、`span_id` 在重复查询时稳定，可用 `links` 对应触发委派的调用。`label` 区分工具和专家，`status` 标出已成功或失败的工具。未完成的调用记录在父节点的 `events` 中。起止时间和事件时间都以 Unix 纳秒表示。可用的会话还没有执行记录时，返回 `{"roots":[]}`。

网关按服务端绑定的数据集、会话归属和当前查询权限核对所选记录，范围涉及祖先、委派会话及跨会话计费关联。受限查询遇到跨数据集或归属不明的记录时，整个调用返回错误。公开节点只含类别、脱敏标识、状态、关联和时间。查询和拒绝均沿用网关调用审计，不改变会话、审批或执行状态。
