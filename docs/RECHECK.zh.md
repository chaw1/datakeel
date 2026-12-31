# 重交复验（`audit --baseline`）

[English](RECHECK.md) · [GitHub Action](GITHUB_ACTION.zh.md) · [训练划分](TRAINING.zh.md)

> 请使用 v0.30.0 源码或 [GitHub Release](https://github.com/chaw1/datakeel/releases/tag/v0.30.0) 中的 wheel。下文在源码目录运行。

供应方在第一次审计后重交一批数据。只重新数泄漏对，说不清哪些问题还在、哪些不再出现、哪些是新的：两批都报两对，也可能每一对都不同。`datakeel audit --baseline` 把新批次和第一次的 `--json` 输出（*回执*）按内容比对，把每个问题标为仍在、这次不再出现、新出现或无法比较，并给出样本位置和下一步。

## 两条命令上手

在本仓库目录中运行：

```bash
uv run datakeel audit docs/samples/recheck-batch-1.jsonl --json > receipt-1.json
uv run datakeel audit docs/samples/recheck-batch-2.jsonl --baseline receipt-1.json
```

第二条命令加 `--json`，结果以数据形式出现在 `recheck` 中。加 `--fail-on-new`，出现新增问题或回执无法比较时退出码为 `1`。

样例只有三句虚构句子 A、B、C，各占相邻两行：

| 行 | 句子 | 第一次 | 重交 | 预期状态 |
| --- | --- | --- | --- | --- |
| 1–2 | A | train, test | train, train | 这次不再出现，`single_split`（现在只在 train） |
| 3–4 | B | train, test | train, test | 仍在 |
| 5–6 | C | train, train | train, test | 新出现 |

两批都报两个跨划分泄漏对。复验结果是一处仍在、一处不再出现、一处新增：`Result: still present 1 · no longer present 1 · new 1`。

旁边还有两个反例：

- `recheck-batch-2-reordered.jsonl` 把 C 放到第 1–2 行、A 放到第 5–6 行。它的泄漏对行号和第一次完全相同，复验仍报 B 仍在、A 不再出现、C 新出现，因为行号从不决定状态。
- `recheck-batch-2-unassigned.jsonl` 有一行没有划分。复验结果为 `NOT COMPARABLE`，原因 `current_not_fully_checked`；加 `--fail-on-new` 时门禁 `recheck_not_comparable` 退出码为 `1`。

## 把一次重交复盘成案例

`audit --baseline` 适合在终端或 CI 里看结论。需要回复供应方并留下记录时，用 `datakeel recheck-case`：它跑同一套只查泄漏的审计和比对，把结果写进一个文件夹：

```bash
uv run datakeel recheck-case docs/samples/recheck-batch-2.jsonl \
  --before docs/samples/recheck-batch-1.jsonl --out recheck-case \
  --before-label "第一批" --after-label "第二批" --lang zh
```

手里只有上一版回执、没有上一版数据时，把 `--before` 换成 `--baseline RECEIPT.json`。不加 `--lang zh` 时写英文。加 `--dataset NAME`（最多 100 个可打印字符，如公开数据集名，不要用本地路径）后，[`recheck-summary`](#汇总多个案例) 才能区分不同数据集的案例；它只记在 `case.json` 里，不出现在退回单中。`--format` 与 `audit` 相同，但不支持 `lerobot`。`--out` 必须是新的或空的文件夹，且不在数据集文件夹里面，所以每次运行都要换一个新文件夹；已有案例永远不会被覆盖。

| 文件 | 给谁看 | 内容 |
| --- | --- | --- |
| `return-note.md` | 发给供应方 | 版本名、检查口径和结果；按文件名、行号和 12 位指纹前缀列出请修正和请确认的问题 |
| `review-checklist.md` | 仅限内部 | 回执摘要、每个问题的位置、要核对什么、记在哪里 |
| `case.json` | 仅限内部 | 案例记录（`case_version: 1`、`audience: internal`，以及说明“仅限内部、不是验收”的 `notice`）：工具版本与安装来源、两版信息、可比性、计数、全部问题和人工判断 |
| `receipt-before.json`、`receipt-after.json` | 仅限内部 | 实际比对的两份回执。下次重交时用 `receipt-after.json` 作基线 |

对同一份数据，`audit AFTER --leakage-only --baseline receipt-before.json --json` 打印的问题与比对结果和 `receipt-after.json` 相同，拿到两版数据的人都能复现这个案例。

发出 `return-note.md` 前先通读一遍。它最后一段告诉供应方如何自行列出全部副本：只有写出案例的 Datakeel 是从包索引安装的（`tool.installed_from: package_index`），才会写出 `datakeel audit <你方副本> --leakage-only --json`。本仓库的构建（源码目录里的 `uv run`、本地 wheel 或 VCS 安装，记为 `source`）会在退回单和清单的版本号后加「（源码构建）」，并改为说明同版本号的公开发布版可能没有 `--leakage-only`，请供应方向你确认应使用哪个构建。`unknown` 表示 Datakeel 读不到自己的安装记录，按 `source` 处理。

| 退出码 | 何时 |
| --- | --- |
| `0` | 案例已写入，两份回执可比。可比不等于验收：所有判断、原因和复核项仍是 `unknown`，终端也会这样提示 |
| `1` | 案例已写入但无法比较，不下任何结论 |
| `2` | 输入无效、回执无法读取或 `--out` 不安全，什么都不写 |

用样例运行时，退回单写着 `结果：仍在 1 · 这次不再出现 1 · 新出现 1`：句子 B 在「请修正」中，句子 C 作为新出现也在「请修正」中，句子 A 现在只在 train，列在「请确认」中。换成 `recheck-batch-2-unassigned.jsonl` 时，退回单写着「无法比较」并说明原因，不列任何请修正或请确认的问题，因为根本没有比较。

### 案例记录了什么，哪些保持未知

`case.json` 为每一版记录版本名、回执 SHA-256、来源（`dataset` 或 `receipt`）、格式、样本与划分计数、清点摘要和检查口径。`measured` 是本次实测的计数：前后问题数、仍在、按原因分的这次不再出现、新出现，以及这次不再出现但有相关新问题（可能是改写）的数量。两份回执无法比较时 `measured` 为 `null`。

下面几项 Datakeel 无法判断，一律从 `unknown` 开始，直到有人编辑 `case.json`：

- `findings[].verdict`：`true_leak` 或 `not_a_leak`。
- `findings[].cause`，只用于 `no_longer_present` 的问题：人工查明的“为什么不再出现”。`removed`（副本已删除）、`rewritten`（内容被改写）、`moved`（有意移到一个划分）或 `unexplained`（问过，但没人说得清）。机器的 `reason` 从不代填：`content_absent` 不等于已删除，`single_split` 不等于已移动。其他状态填了原因，案例即无效。
- `review.fix_note_consistency`：`consistent`、`inconsistent` 或 `no_fix_note`，即供应方的修改说明是否与各状态一致。
- `review.coverage_before`、`review.coverage_after`：`complete` 或 `partial`，即每份本地副本是否包含该版全部样本。

汇总多个案例时，`unknown` 要单独计数，它既不是“是”也不是“否”。版本名可选，会出现在退回单中，请用数据集名和版本号，不要用本地路径。不填版本名时，清点摘要仍把每一版和它的内容绑定在一起。

退回单不含样本原文、绝对路径、完整指纹或复核意见，但会列出供应方自己的文件名和行号。`case.json`、复核清单和两份回执含完整指纹（见[保密](#保密)），只能留在内部。

案例的限制：

- 只查跨划分泄漏。图片损坏时以退出码 `2` 结束，不会记成质量问题。
- 用 `--baseline` 时，上一份回执没有记录生成它的 Datakeel 版本，`tool.version` 是运行本案例的版本。
- 一个案例只覆盖一对版本。要合并多个案例，用 [`recheck-summary`](#汇总多个案例)。

## 汇总多个案例

经过几次重交，或者有多个数据集时，需要一份总的回答：哪些数据集有经人工确认的跨划分重复，人工确认了多少，有多少问题不再出现却没人记下原因，下一步先做什么。`datakeel recheck-summary` 读取 `recheck-case` 写出、并已由人编辑过 `case.json` 的案例文件夹，写出一个新文件夹：

```bash
uv run datakeel recheck-summary case-v1-v2 case-v2-v3 --out recheck-summary --lang zh
```

也可以直接传 `case.json` 的路径。不加 `--lang zh` 时写英文。它只读每个 `case.json` 及旁边的两份回执，不读数据集，也不跑审计。`--out` 必须是新的或空的文件夹，且不在案例文件夹里面，汇总永远不会被覆盖。

| 文件 | 给谁看 | 内容 |
| --- | --- | --- |
| `summary.md` | 仅限内部，不要发给供应方 | 报告：四个回答、已搁置的案例文件、范围与分母、修订对、数据集、机器观测、人工记录、未计入部分、全部问题和未完项 |
| `summary.json` | 仅限内部，不要发给供应方 | 同样内容的数据（`summary_version: 1`、`audience: internal`、`notice`，以及写出它的 Datakeel 版本和安装来源） |
| `restored-I<n>-case.json` | 仅限内部；只在某个案例因 `case_edited` 被搁置时写出 | 用两份回执重建的该案例，保留其判断、原因、完整性答案和数据集名 |

| 退出码 | 含义 |
| --- | --- |
| `0` | 已写出汇总，不表示任何数据集通过。有被搁置的案例文件、未完项、冲突或无法比较的修订对都不改变退出码 |
| `2` | 某个 `case.json` 缺失或无法读取，或 `--out` 不安全，什么都不写 |

### 哪些合并，哪些分开

- **修订对**：数据集名加前后两版的清点摘要（某一侧没有清点摘要时用回执摘要）。版本名只用于显示。同一对导入两次只算一次，并标为重复导入。同一个版本名指向不同版本时，开出 `label_conflict`。
- **问题**：一个数据集里的一个问题键，不论出现在几个修订对、几次导入、几份副本里都只算一个。三份完全相同的副本是一个问题、三份副本。不同规则下的问题仍是不同问题，互相回指（`related`）。
- **人工记录**在重复导入或多个修订对之间合并：`unknown` 不会覆盖已记录的值；两个不同的已记录值合并为 `conflict`，不会取其中一个。
- **可计入的修订对**必须可比，至少有一个案例文件能由其回执重建，且这些文件对实测结果一致。其他修订对和原因一起留在报告里，但其问题、判断和原因不进入任何数字（见「未计入」）。无法比较的修订对表示没有结论，不是通过。
- **逐个核对案例文件**：`case.json` 由人手工编辑，所以每个文件即使只导入一次也单独核对。两份回执先要与案例记录的 SHA-256 相符；再按 `audit --baseline` 的规则核对之后回执中的比对与之前回执是否对得上；最后用两份回执重建所有机器写入的字段：前后修订、可比性、原因、计数，以及每个问题的键、规则、状态、原因、划分和相关键。只有完全一致（`rebuilt`）的文件才计入。`verdict`、`cause`、`review` 和 `dataset` 是人工字段，按编辑后的内容采用。不读任何数据集；这防的是误操作，不是伪造。
- **被搁置的案例文件**在四个回答之后按导入编号（`I3`）和文件夹名逐条列出，并排在未完项最前面；其他案例文件照常计入。数据集有被搁置的文件时，原本不需要修复的结论（没有问题、全部判为非泄漏、无结论）改为 `incomplete`（有案例文件被搁置，修好前不下结论）。

  | 核对结果 | 发生了什么 | 怎么恢复 |
  | --- | --- | --- |
  | `case_edited` | 删掉、多出或重复了某条问题，或改了状态、原因、计数、修订字段 | 核对 `--out` 里的 `restored-I<n>-case.json`，用它覆盖该文件夹的 `case.json`，再汇总 |
  | `receipts_disagree` | 两份回执不属于同一次比对 | 放回随案例发出的回执，或重建案例 |
  | `evidence_mismatch` / `evidence_missing` | 回执与记录的摘要不符，或缺失 | 放回原回执 |
  | `digest_only` | 摘要相符，但回执无法恢复比对（例如不是回执） | 用 `recheck-case` 重建案例 |
  | `case_invalid` | `case.json` 不是有效案例；只列字段名，不列取值 | 撤销该处编辑，或重建案例 |

  恢复副本会逐个字段处理同一问题的重复行。若只有一个明确的判断或原因，就保留该值。若已填的值相互矛盾，该字段恢复为 `unknown`，请先核对原件再填写。

  摘要相符只说明字节就是案例记录的那份，报告不会把它称为已核对。副本数只取自可计入案例文件的回执。

机器观测和人工记录分节显示，互不推导：

| 机器观测（实测） | 人工记录（写在 `case.json` 里） |
| --- | --- |
| 状态、`single_split` / `content_absent` / `not_matched`、相关问题键、副本数 | `verdict`、`cause`、覆盖情况、修改说明是否一致 |

报告用一张表把两者交叉：行是机器原因，列是人工记录的原因。没人解释过的 `content_absent` 就照实显示，不会算成已删除。

### 四个回答和未完项

1. 有经人工确认的跨划分重复的数据集，以及每个数据集的结论：已人工确认、复核意见冲突、只有机器结果没有人工判断、全部判为非泄漏、没有问题、没有可比的修订对（无结论），或有案例文件被搁置、修好前不下结论（`incomplete`）。
2. 可计入的修订对中已确认的问题数和问题总数，其中最新版本里仍在的数量，以及非泄漏、有冲突、未复核的数量。
3. 不再出现的问题中原因不明的数量和总数：从未记录、问过但说不清、记录冲突。
4. 第一条未完项。未完项的顺序：被搁置的案例文件（`case_invalid`、`case_edited`、`receipts_disagree`、`evidence_mismatch`、`evidence_missing`、`digest_only`），矛盾（`verdict_conflict`、`cause_conflict`、`review_conflict`、`results_differ`、`label_conflict`），缺名称或无法比较（`dataset_unnamed`、`not_comparable`），再是缺人工记录（`unreviewed`、`cause_unknown`、`review_unknown`）。每条都写明数据集、数量和回指：修订对（`P1`）、导入（`I1`）、版本名或问题键。

汇总只供内部使用：含问题键和案例文件夹名，不含样本原文和本地路径。它不是质量评级、验收或付款决定。下面的虚构样例只演示合并方式，不是关于真实供应方的证据。

### 用样例试一次

`recheck-batch-3.jsonl` 是接在 `recheck-batch-2.jsonl` 之后的虚构第三版：A 又同时出现在 train 和 test（新出现），B 只剩 train（`single_split`），C 被删掉（`content_absent`），新句子 D 有三份副本，两份在 train、一份在 test（一个新问题、三份副本）。

[接收方第一次复验](RECHECK_RECEIVER.zh.md)用这些样例走完整条路径：两个前后衔接的案例、复核人要补的记录、汇总，以及把第一条未完项追回到具体文件和行号。它也说明如何造出一条 `verdict_conflict`（复制一份 `case-v1-v2` 并改成不同判断）和一条 `label_conflict`（为 `recheck-batch-2-unassigned.jsonl` 建一个版本名为 `v2` 的案例）。

## 状态

| 状态 | 含义 | 下一步 |
| --- | --- | --- |
| `still_present` | 同一内容仍跨划分 | 接收前把它放进同一个划分 |
| `no_longer_present` | 基线中的问题这次没有出现，见 `reason` | 核对原因。这**不**等于已修复 |
| `new` | 基线中没有的问题 | 放进同一个划分，或问清为何出现 |
| `not_comparable` | 没有做任何比较，见 `recheck.reasons` | 解决原因后重跑。这**不是**通过 |

`no_longer_present` 一定带原因：

- `single_split`：内容仍在本批，但只剩一个划分。确认这个划分是有意的。
- `content_absent`：任何划分里都没有这份内容了。可能被删除，也可能被改写，Datakeel 无法区分。
- `not_matched`：多个划分里仍有副本，但规则不再命中。请人工核对。

新问题和基线问题共享内容时，二者会在 `related_keys` 中互相指向。例如 test 中的 A 被改写，而 train 保留原文：A 的完全重复问题变为 `no_longer_present`，原因是 `single_split`（原文仍在 train，所以不是 `content_absent`），改写后的一对作为相关的新 `leakage.text` 问题出现。

## 问题如何定身份

每个问题的 `key` 只由规则和内容指纹组成：

- `leakage.exact`：样本字节的 SHA-256。三份相同副本是一个问题、三个位置，不会算成三个问题。
- `leakage.image`、`leakage.text`：两个近重复样本 SHA-256 的有序对。字节相同的近重复只按完全重复报一次。
- `leakage.group`：共享分组键的 SHA-256，回执里从不写分组键本身。

样本 ID（`文件#行号` 或相对路径）和划分写在 `locations` 中供人查看，但从不参与比较。改文件名或调整行序不会改变任何 key。

## 可比性

只有全部检查条件一致时才比较。否则所有问题都标为 `not_comparable`，`recheck.reasons` 写明原因：

| 原因 | 处理 |
| --- | --- |
| `baseline_has_no_content_keys` | 基线来自不支持复验的 Datakeel。对上一批重新运行 `audit --json` |
| `fingerprint_version_differs`、`signals_differ`、`image_threshold_differs`、`text_threshold_differs` | 用相同的 Datakeel 版本和检查条件生成两份回执 |
| `baseline_not_fully_checked`、`current_not_fully_checked` | 每个样本都分到 train、val 或 test，且至少两个划分 |

`recheck.inventory` 为 `same`、`different` 或 `unknown`，是所有样本“划分 + SHA-256”的摘要，与文件名和顺序无关。它只作提示，不影响状态。

## 门禁与退出码

| 退出码 | 情形 |
| --- | --- |
| `0` | 审计完成，请求的门禁都未触发 |
| `1` | 请求的门禁触发：`cross_split_leakage`、`leakage_check_incomplete`、`score_below_threshold`、`new_findings`、`recheck_not_comparable` |
| `2` | 输入或基线无法读取、文件不是 `audit --json` 回执、`--fail-on-new` 缺少 `--baseline`，或与 `--format lerobot` 同用 |

`--fail-on-new` 只增加门禁。`--fail-on-leakage` 仍对每个问题（无论新旧）失败。不加 `--fail-on-new` 时，无法比较的复验退出码为 `0`，但报告写明 `NOT COMPARABLE ... not a pass`，JSON 中 `"comparable": false`；自动化流程必须检查它（GitHub Action 的 `recheck` 输出此时为 `not-comparable`），或加 `--fail-on-new`。

## 回执字段

`audit --json` 保持 `schema_version: 1`，新增：

- `findings[]`：`key`、`rule`、`content`（指纹）、`splits`、`locations`。
- `inventory`：`sample_count` 与 `digest`。
- `checks`：`fingerprint_version`、`signals`、`image_threshold`、`text_threshold`、`coverage`。
- `recheck`（仅在 `--baseline` 时出现）：`comparable`、`reasons`、`inventory`、`baseline_sample_count`、`summary`、`items[]` 与 `next_step`。每项含 `status`、`key`、`rule`、`reason`、`splits_before`、`splits_now`、`locations_before`、`locations_now`、`related_keys`、`note` 与 `next_step`。

读取基线时忽略未知字段，因此较新版本生成的回执也能读取。

## 保密

报告和回执从不包含样本原文或绝对路径，基线错误信息也不回显路径或回执内容。但回执包含样本 ID（文件名与行号）和 SHA-256 指纹。持有回执的人可以对猜测的短文本（如人名、标签）求哈希来确认。回执须与数据同等保密：不要公开发布、不要附在公开 issue 中，也不要作为公开 CI 产物上传。

## 限制

- 身份按字节精确匹配。重新编码、空白或大小写变化都会产生新 key；旧问题显示为 `no_longer_present`（`content_absent` 或 `single_split`），改写后的内容只有仍在近重复阈值内时才显示为相关的新问题。
- 近重复问题按对计：三个相似但不同的样本最多可形成三个问题。
- 可比性按整份回执判断，不按单个问题。
- 清单摘要只说明批次是否变化，不说明哪些样本变化。
- `--format lerobot` 暂不支持 `--baseline`。
- 只比较泄漏问题（exact、image、text、group），不复验质量问题。
