# 接收方第一次复验

[English](RECHECK_RECEIVER.md) · [重交复验参考](RECHECK.zh.md)

> 请在 v0.30.0 源码目录里操作。下文用 `docs/samples/` 里的虚构数据离线跑两轮。0.29.0 缺少复验命令。

你收到一份数据集，发现同一个样本同时在 train 和 test，退回后拿到修正版，之后又来一版。本页在装有 `uv` 的本仓库目录里走完这两轮：比对、回复供应方、记录人工判断、汇总，再把一条未完项追回到具体文件和行号。先说清每个文件给谁看。

## 开始前：哪些文件给谁看

| 文件 | 谁写出 | 谁读 | 能否发出团队 |
| --- | --- | --- | --- |
| `return-note.md` | `recheck-case` | 供应方，你先读过之后 | 可以，只有它可以 |
| `review-checklist.md` | `recheck-case` | 复核人 | 不能 |
| `case.json` | `recheck-case` 写出，复核人补记 | 复核人和 `recheck-summary` | 不能（`audience: internal`） |
| `receipt-before.json`、`receipt-after.json` | `recheck-case` | `recheck-summary` 和下一轮的 `--baseline` | 不能。拿到回执的人可以对猜测的短文本算哈希来确认 |
| `summary.md` | `recheck-summary` | 决定下一步的人 | 不能 |
| `summary.json` | `recheck-summary` | 内部脚本 | 不能（`audience: internal`） |

命令成功只表示文件已写出，不表示任何数据已验收：

| 你看到 | 表示 | 不表示 |
| --- | --- | --- |
| `recheck-case` 退出码 `0`、`"comparable": true` | 两份回执已在相同口径下比对 | 本版已验收。所有判断、原因和复核项仍是 `unknown` |
| `recheck-case` 退出码 `1`、`NOT COMPARABLE` | 没有做任何比对 | 退回或通过，都没有结论 |
| `no_longer_present` | 该指纹不再跨划分出现 | 已修复。要问清原因并记录 |
| `recheck-summary` 退出码 `0` | 已写出汇总 | 任何数据集通过。请看未完项 |

## 1. 第一次重交：v2 对比 v1

```bash
W="$(mktemp -d)"
uv run datakeel recheck-case docs/samples/recheck-batch-2.jsonl \
  --before docs/samples/recheck-batch-1.jsonl --out "$W/case-v1-v2" \
  --dataset fictional-sentences --before-label v1 --after-label v2 --lang zh
```

`$W` 代表任意一个不在本仓库、也不在数据集里的新文件夹。终端先打印 `结果：仍在 1 · 这次不再出现 1 · 新出现 1`，再打印「这是比对结果，不是验收结论」，并说明哪个文件可以发出。

## 2. 先读退回单，只发退回单

打开 `$W/case-v1-v2/return-note.md`，发出前核对三件事：

- **名称。** 版本名会印在退回单里；数据集名不会，但它和案例文件夹名会出现在汇总中。请用中性的名称，不写本地路径、客户名或人名。
- **位置。**「现在」下的每个文件名都来自你审计的文件夹。只审计供应方交来的内容：混入你自己的留出集或其他供应方的数据，它们的文件名就会被发给这家供应方。
- **最后一段。** 本仓库的构建会在 Datakeel 版本号后加「（源码构建）」，并告诉供应方公开发布版可能没有 `--leakage-only`；只有从包索引安装时才会写出可直接运行的命令。不要手工补上对方 Datakeel 没有的命令。

只发 `return-note.md`，其余文件全部留在内部。

## 3. 记录人工判断

Datakeel 把所有判断都留作 `unknown`。`$W/case-v1-v2/review-checklist.md` 列出每个问题的位置、要核对什么、在 `case.json` 里改哪个字段。本例中复核人判定 `still_present` 和 `new` 两个问题确实泄漏（`"verdict": "true_leak"`），供应方说明现在只在 train 的那份是有意移过去的（`"cause": "moved"`）。

可以用任意编辑器改 `case.json`，也可以用下面的小函数做完全相同的修改：

```bash
record() {  # 文件夹、still_present 与 new 的判断（- 表示保持 unknown）、single_split 的原因
uv run python - "$@" <<'EOF'
import json, sys
from pathlib import Path
folder, verdict, cause = sys.argv[1:4]
path = Path(folder, "case.json")
case = json.loads(path.read_text(encoding="utf-8"))
for finding in case["findings"]:
    if verdict != "-" and finding["status"] in ("still_present", "new"):
        finding["verdict"] = verdict
    if finding["reason"] == "single_split":
        finding["cause"] = cause
path.write_text(json.dumps(case, indent=2) + "\n", encoding="utf-8")
EOF
}
record "$W/case-v1-v2" true_leak moved
```

没人核对样本覆盖和供应方修改说明之前，`review` 保持 `unknown`。unknown 只按未知计数，从不算作“是”。

## 4. 第二次重交：接着上一轮留下的回执比

下一版与你留下的回执比对，不需要再拿上一版数据：

```bash
uv run datakeel recheck-case docs/samples/recheck-batch-3.jsonl \
  --baseline "$W/case-v1-v2/receipt-after.json" --out "$W/case-v2-v3" \
  --dataset fictional-sentences --before-label v2 --after-label v3 --lang zh
cmp "$W/case-v1-v2/receipt-after.json" "$W/case-v2-v3/receipt-before.json" && echo "same v2"
record "$W/case-v2-v3" - rewritten
```

`cmp` 证明链条没断：新案例比对的正是上一个案例留下的那份字节，`case.json` 也记下了它的 SHA-256。v3 中 B 只剩 train（`single_split`），C 不见了（`content_absent`），A 又同时出现在两个划分，新句子 D 有三份副本。复核人只记录 B 是被改写的；C 为什么消失没人说明，A 和 D 也还没人看，所以它们保持 `unknown`。

## 5. 汇总

```bash
uv run datakeel recheck-summary "$W/case-v1-v2" "$W/case-v2-v3" --out "$W/summary" --lang zh
```

终端最后一行说明两个文件都仅限内部，退出码 `0` 只表示已写出、不表示通过。按上面的记录，四个回答是：

1. `fictional-sentences` 有经人工确认的跨划分重复。
2. 4 个问题中 2 个已确认（B 和 C，到 v3 都已不在）；A 和 D 没有判断。
3. 3 个不再出现的问题中有 1 个（C）没有记录原因。
4. 先做：`unreviewed`，回指 A 和 D 的问题键。

## 6. 把未完项追回到文件和行号

1. 在 `$W/summary/summary.md` 的「未完项」里，第 1 条列出 12 位的问题键前缀，例如 `leakage.exact:1a2b3c4d5e6f`。
2. 在「问题」表中找到这个前缀。「各修订对（导入）」一列写明它在哪个修订对（`P…`）、哪次导入（`I…`）中出现，以及当时的状态。
3. 「修订对」表把 `P…` 对应到导入；每次导入写明案例文件夹（这里是 `case-v2-v3`），以及 `case.json` 中机器写入的字段是否都能由两份回执重建（已由两份回执重建）。只有这样的文件才计入。
4. 在该文件夹的 `review-checklist.md` 里搜同一个前缀，「现在」按文件和行号列出每份副本，例如句子 D 的 `recheck-batch-3.jsonl#7 (test)`。完整问题键在 `case.json` 的 `findings[].key`。

在那里记下判断，再汇总到一个新的 `--out` 文件夹，这条未完项就关闭了。

## 7. 可选：看看分歧和缺口

```bash
cp -R "$W/case-v1-v2" "$W/case-v1-v2-second-look"
```

把副本 `case.json` 中 `new` 问题的 `verdict` 改成 `not_a_leak`。再为一个无法比较的版本建案例并重新汇总：

```bash
uv run datakeel recheck-case docs/samples/recheck-batch-2-unassigned.jsonl \
  --before docs/samples/recheck-batch-1.jsonl --out "$W/case-v1-v2-incomplete" \
  --dataset fictional-sentences --before-label v1 --after-label v2 --lang zh
uv run datakeel recheck-summary "$W/case-v1-v2" "$W/case-v1-v2-second-look" \
  "$W/case-v1-v2-incomplete" "$W/case-v2-v3" --out "$W/summary-2" --lang zh
```

`recheck-case` 这次退出码为 `1`（无法比较：有一行没有划分）。新汇总中：

- 副本是同一修订对的重复导入，第一条未完项变成 `verdict_conflict`。两种不同判断，汇总从不替人选一个；
- 不完整的案例是一个未计入的修订对，带一条 `not_comparable`；同时出现 `label_conflict`，因为 `v2` 现在指向两个不同版本。

手工编辑也可能出错。从另一份副本里删掉一条问题再汇总：

```bash
cp -R "$W/case-v1-v2" "$W/case-v1-v2-trimmed"
uv run python - "$W/case-v1-v2-trimmed/case.json" <<'EOF'
import json, sys
from pathlib import Path
path = Path(sys.argv[1])
case = json.loads(path.read_text(encoding="utf-8"))
case["findings"].pop()
path.write_text(json.dumps(case, indent=2) + "\n", encoding="utf-8")
EOF
uv run datakeel recheck-summary "$W/case-v1-v2-trimmed" "$W/case-v2-v3" --out "$W/summary-3" --lang zh
```

终端在「已搁置、不计入」下列出这份副本：`case_edited`（findings: 1 missing），第一条未完项是 `case_edited`；回答 1 不再列出任何数据集，因为已确认的判断只在被搁置的文件里。`$W/summary-3` 中还有 `restored-I…-case.json`：用两份回执重建的案例，保留了其余判断和原因，被删的问题回来了，但没有判断。用它覆盖后再汇总，这个文件就会计入：

```bash
cp "$W"/summary-3/restored-I*-case.json "$W/case-v1-v2-trimmed/case.json"
uv run datakeel recheck-summary "$W/case-v1-v2-trimmed" "$W/case-v2-v3" --out "$W/summary-4" --lang zh
```

走完后可用 `rm -rf "$W"` 删除演练文件夹。

## 这条路径证明不了什么

- 样例是虚构的，专门写成会出现这些状态。在它们上运行只演示命令怎么用，不能证明方法能在真实交付中发现问题、供应方会接受退回单，或能为谁节省时间。
- 上面的判断和原因是本演练直接写入的，不是复核人看过数据后的结论。
- 只比较跨划分泄漏，不涉及图片质量、标注质量或缺失样本。
- 这里没有在 GitHub Actions 中运行，也没有用已发布版本运行。
