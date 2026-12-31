# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0
# The Chinese table uses Chinese punctuation on purpose.
# ruff: noqa: RUF001

"""English and Chinese wording for the recheck summary; both tables share every key."""

from datakeel.cli.recheck_case_text import Lang
from datakeel.cli.recheck_summary_text_checks import CHECKS_EN, CHECKS_ZH

_EN = {
    **CHECKS_EN,
    "title": "# Recheck summary (internal)",
    "internal": (
        "Internal: lists finding keys and reviewer records; do not send it to a supplier. It "
        "summarizes only the imported cases. It is not a quality grade, an acceptance or a "
        "payment decision, and fictional samples are not external evidence."
    ),
    "answers_title": "## Answers",
    "answer_datasets": "Datasets with a cross-split duplicate a person confirmed: {names}.",
    "none": "none",
    "dataset_line": "{dataset}: {status} ({confirmed} of {issues} issues confirmed)",
    "answer_people": (
        "Confirmed by a person: {confirmed} of {issues} issues in counted pairs, {present} of "
        "them still present in the latest revision. Not a leak {rejected} · reviewers disagree "
        "{conflict} · machine only, no verdict {unknown}."
    ),
    "answer_causes": (
        "Cause not known: {open} of {gone} findings that stopped appearing (never recorded "
        "{missing} · asked but unexplained {unexplained} · records disagree {conflict})."
    ),
    "answer_no_gone": "Cause: no finding stopped appearing in a counted pair.",
    "answer_first": "Do first: {item}",
    "answer_nothing": "Do first: nothing is open.",
    "status_confirmed": "confirmed by a person",
    "status_conflict": "reviewers disagree",
    "status_machine_only": "machine findings without a verdict",
    "status_rejected": "every finding judged not a leak",
    "status_none_found": "no finding in counted pairs",
    "status_no_conclusion": "no comparable pair, no conclusion",
    "scope_title": "## Scope and denominators",
    "scope_counts": (
        "Case files imported {imports} (set aside, not counted {aside}) · distinct revision "
        "pairs {pairs} (repeat imports merged {repeats}) · counted {counted} · not counted "
        "{uncounted}."
    ),
    "scope_identity": (
        "A pair is its dataset name plus both inventory digests (a receipt digest when there is "
        "no inventory); labels are only shown. An issue is one finding key in one dataset, "
        "counted once however many pairs, imports or copies show it."
    ),
    "scope_check": "Checked scope `{scope}`: {count} counted pairs.",
    "scope_mixed": (
        "Counted pairs were checked under {count} different scopes, so a finding missing under "
        "one scope may simply be outside another; compare per pair."
    ),
    "scope_none": "No pair was counted, so no checked scope applies.",
    "pairs_title": "## Revision pairs",
    "pairs_head": (
        "| Pair | Dataset | Earlier → later | Counted | Latest | Findings "
        "| Imports (earlier, later receipt) | Reasons |"
    ),
    "yes": "yes",
    "no": "no",
    "pair_revisions": "{before} → {after}",
    "repeat": "repeat",
    "unnamed_dataset": "(no dataset name)",
    "unnamed_revision": "(unnamed)",
    "datasets_title": "## Datasets",
    "datasets_head": (
        "| Dataset | Answer | Pairs (counted, files set aside) | Issues | Present now | Confirmed "
        "| Not a leak | No verdict | Disagree |"
    ),
    "measured_title": "## Machine observations (no person involved)",
    "measured_issues": "Issues {issues}; present in the latest revision {present}.",
    "measured_status": (
        "Per counted pair: still present {still} · no longer present {gone} (one split left "
        "{single}, content not found {absent}, not matched {unmatched}) · new {new}."
    ),
    "measured_links": (
        "No longer present but a related new finding exists: {related} · issues linked to a "
        "finding under another rule: {cross}."
    ),
    "measured_copies": (
        "Copies located in receipts of counted case files: {located}; issues without a located "
        "copy count {unknown}; issues with more than two copies {multi}."
    ),
    "measured_note": (
        "These counts say what the fingerprints show. They do not say whether a copy was "
        "removed, rewritten or moved; only a cause a person recorded says that."
    ),
    "recorded_title": "## Human records (written by people, not measured)",
    "recorded_verdicts": (
        "Verdicts over {issues} issues: confirmed {true_leak} · not a leak {not_a_leak} · not "
        "recorded {unknown} · disagree {conflict}."
    ),
    "recorded_causes": (
        "Why findings stopped appearing, over {gone} observations: rows are what the machine "
        "saw, columns what a person recorded."
    ),
    "causes_head": (
        "| Machine reason | removed | rewritten | moved to one split | asked, unexplained "
        "| not recorded | disagree |"
    ),
    "reason_single_split": "one split left (`single_split`)",
    "reason_content_absent": "content not found (`content_absent`)",
    "reason_not_matched": "not matched (`not_matched`)",
    "recorded_coverage": (
        "Local copy holds the whole revision, over {sides} sides: complete {complete} · partial "
        "{partial} · unknown {unknown} · disagree {conflict}."
    ),
    "recorded_fix_note": (
        "Supplier change notes match the result, over {pairs} pairs: consistent {consistent} · "
        "inconsistent {inconsistent} · no notes {none} · unknown {unknown} · disagree {conflict}."
    ),
    "uncounted_title": "## Not counted",
    "uncounted_none": "Every pair and every case file was counted.",
    "uncounted_body": (
        "{pairs} pairs are not counted: not comparable, every case file of the pair set aside, "
        "or counted imports disagree on what was measured. {files} case files are set aside. "
        "Their {findings} findings, {verdicts} recorded verdicts and {causes} recorded causes "
        "are left out of every number above."
    ),
    "issues_title": "## Issues ({count})",
    "issues_head": (
        "| Dataset | Finding | Latest revision | Verdict | Copies | Per pair (imports) | Related |"
    ),
    "now_present": "present",
    "now_not_present": "not present",
    "verdict_true_leak": "confirmed",
    "verdict_not_a_leak": "not a leak",
    "verdict_unknown": "no verdict",
    "verdict_conflict": "disagree",
    "cause_removed": "removed",
    "cause_rewritten": "rewritten",
    "cause_moved": "moved to one split",
    "cause_unexplained": "asked, unexplained",
    "cause_unknown": "cause not recorded",
    "cause_conflict": "causes disagree",
    "unknown": "unknown",
    "open_title": "## Open items (do the first one first)",
    "open_none": "Nothing is open.",
    "open_item": "`{kind}` · {dataset} · {count}: {what}. Refs: {refs}",
    "more": "+{count} more",
    "open_verdict_conflict": "imports or pairs record different verdicts; settle one verdict",
    "open_cause_conflict": "imports record different causes for one disappearance",
    "open_review_conflict": "imports record different coverage or change-note answers",
    "open_results_differ": (
        "imports of one pair disagree on what was measured; run recheck-case again"
    ),
    "open_label_conflict": "one label names different revisions; rename one of them",
    "open_dataset_unnamed": "pairs without a dataset name; use --dataset or set it in case.json",
    "open_not_comparable": "pairs with no conclusion; resolve their reasons and recheck again",
    "open_unreviewed": "issues without a verdict; record true_leak or not_a_leak",
    "open_cause_unknown": "findings that stopped appearing without a recorded cause",
    "open_review_unknown": "pairs whose coverage or change-note answer is still unknown",
    "footer": (
        "Summarized by Datakeel {version} from {imports} case files. Machine-written fields "
        "count only where both receipts rebuild them; human records are taken from case.json "
        "as people edited them, and Datakeel did not check them."
    ),
    "term_wrote": (
        "Wrote {out}: {markdown} and {json}, both internal; do not send either to a supplier. "
        "Exit 0 means the summary was written, not that any dataset passed."
    ),
}

_ZH = {
    **CHECKS_ZH,
    "title": "# 复核汇总（内部）",
    "internal": (
        "内部文件：列出问题指纹和复核人的记录，不要发给供应方。只汇总导入的案例；"
        "不是质量评级、验收或付费结论；虚构样例不是外部实证。"
    ),
    "answers_title": "## 结论",
    "answer_datasets": "有经人工确认的跨划分重复的数据集：{names}。",
    "none": "无",
    "dataset_line": "{dataset}：{status}（{issues} 个问题中确认 {confirmed} 个）",
    "answer_people": (
        "人工确认：可计入的修订对中 {issues} 个问题确认了 {confirmed} 个，其中 {present} 个"
        "在最新修订中仍在。判定不是泄漏 {rejected} · 复核人意见冲突 {conflict} · "
        "只有机器结果、尚无判断 {unknown}。"
    ),
    "answer_causes": (
        "原因不明：{gone} 个不再出现的问题中有 {open} 个（从未记录 {missing} · "
        "问过但说不清 {unexplained} · 记录冲突 {conflict}）。"
    ),
    "answer_no_gone": "原因：可计入的修订对中没有不再出现的问题。",
    "answer_first": "先做：{item}",
    "answer_nothing": "先做：没有未完项。",
    "status_confirmed": "已人工确认",
    "status_conflict": "复核人意见冲突",
    "status_machine_only": "只有机器发现、尚无判断",
    "status_rejected": "所有问题都判定不是泄漏",
    "status_none_found": "可计入的修订对中没有发现",
    "status_no_conclusion": "没有可比的修订对，不下结论",
    "scope_title": "## 范围与分母",
    "scope_counts": (
        "导入的案例文件 {imports}（已搁置、不计入 {aside}）· 不同的修订对 {pairs}"
        "（合并重复导入 {repeats}）· 可计入 {counted} · 不计入 {uncounted}。"
    ),
    "scope_identity": (
        "修订对按数据集名和前后两份清单摘要识别（没有清单时用回执摘要），标签只用于显示。"
        "一个问题是同一数据集里的一个问题指纹，"
        "不论出现在几个修订对、几次导入或几个副本中都只算一次。"
    ),
    "scope_check": "检查范围 `{scope}`：{count} 个可计入的修订对。",
    "scope_mixed": (
        "可计入的修订对用了 {count} 种不同的检查范围，"
        "在一种范围下找不到的问题可能只是不在另一种范围内；请逐对比较。"
    ),
    "scope_none": "没有可计入的修订对，因此没有适用的检查范围。",
    "pairs_title": "## 修订对",
    "pairs_head": (
        "| 修订对 | 数据集 | 之前 → 之后 | 计入 | 最新 | 问题数 | 导入（之前、之后回执） | 原因 |"
    ),
    "yes": "是",
    "no": "否",
    "pair_revisions": "{before} → {after}",
    "repeat": "重复导入",
    "unnamed_dataset": "（未命名数据集）",
    "unnamed_revision": "（未命名）",
    "datasets_title": "## 数据集",
    "datasets_head": (
        "| 数据集 | 结论 | 修订对（可计入、已搁置文件） | 问题 | 现在仍在 "
        "| 已确认 | 不是泄漏 | 尚无判断 | 冲突 |"
    ),
    "measured_title": "## 机器观测（无人参与）",
    "measured_issues": "问题 {issues} 个；在最新修订中仍在 {present} 个。",
    "measured_status": (
        "按可计入的修订对：仍在 {still} · 这次不再出现 {gone}（只剩一个划分 {single}、"
        "找不到内容指纹 {absent}、未匹配 {unmatched}）· 新出现 {new}。"
    ),
    "measured_links": ("不再出现但有相关的新问题：{related} · 与另一规则下的问题相关联：{cross}。"),
    "measured_copies": (
        "在可计入案例的回执中定位到的副本：{located}；没有定位到副本数的问题 {unknown}；"
        "超过两个副本的问题 {multi}。"
    ),
    "measured_note": (
        "这些数只说明指纹显示了什么，不说明副本是被删除、改写还是挪动；只有人工记录的原因才能说明。"
    ),
    "recorded_title": "## 人工记录（由人填写，不是测量结果）",
    "recorded_verdicts": (
        "{issues} 个问题的判断：确认 {true_leak} · 不是泄漏 {not_a_leak} · "
        "未记录 {unknown} · 冲突 {conflict}。"
    ),
    "recorded_causes": (
        "问题为何不再出现，共 {gone} 次观测：行是机器看到的情况，列是人工记录的原因。"
    ),
    "causes_head": (
        "| 机器看到的情况 | 删除 | 改写 | 挪到一个划分 | 问过但说不清 | 未记录 | 冲突 |"
    ),
    "reason_single_split": "只剩一个划分（`single_split`）",
    "reason_content_absent": "找不到内容指纹（`content_absent`）",
    "reason_not_matched": "未匹配（`not_matched`）",
    "recorded_coverage": (
        "本地副本是否完整，共 {sides} 侧：完整 {complete} · 部分 {partial} · "
        "未知 {unknown} · 冲突 {conflict}。"
    ),
    "recorded_fix_note": (
        "供应方修改说明是否与结果一致，共 {pairs} 对：一致 {consistent} · "
        "不一致 {inconsistent} · 没有说明 {none} · 未知 {unknown} · 冲突 {conflict}。"
    ),
    "uncounted_title": "## 不计入",
    "uncounted_none": "所有修订对和案例文件都已计入。",
    "uncounted_body": (
        "{pairs} 个修订对不计入：不可比、该对的案例文件全部被搁置，或可计入的多次导入对测量结果"
        "不一致。{files} 个案例文件被搁置。它们的 {findings} 个问题、"
        "{verdicts} 条已记录判断和 {causes} 条已记录原因都不计入以上任何数字。"
    ),
    "issues_title": "## 问题（{count}）",
    "issues_head": "| 数据集 | 问题 | 最新修订 | 判断 | 副本 | 各修订对（导入） | 相关 |",
    "now_present": "仍在",
    "now_not_present": "不在",
    "verdict_true_leak": "已确认",
    "verdict_not_a_leak": "不是泄漏",
    "verdict_unknown": "尚无判断",
    "verdict_conflict": "冲突",
    "cause_removed": "删除",
    "cause_rewritten": "改写",
    "cause_moved": "挪到一个划分",
    "cause_unexplained": "问过但说不清",
    "cause_unknown": "原因未记录",
    "cause_conflict": "原因冲突",
    "unknown": "未知",
    "open_title": "## 未完项（先做第一项）",
    "open_none": "没有未完项。",
    "open_item": "`{kind}` · {dataset} · {count}：{what}。回指：{refs}",
    "more": "另有 {count} 项",
    "open_verdict_conflict": "不同导入或修订对记录了不同判断；请统一为一个判断",
    "open_cause_conflict": "不同导入对同一次消失记录了不同原因",
    "open_review_conflict": "不同导入记录了不同的完整性或修改说明答案",
    "open_results_differ": "同一修订对的多次导入测量结果不一致；请重新运行 recheck-case",
    "open_label_conflict": "同一标签指向不同修订；请给其中之一改名",
    "open_dataset_unnamed": "修订对没有数据集名；用 --dataset 或在 case.json 中填写",
    "open_not_comparable": "修订对没有结论；先解决不可比原因再复验",
    "open_unreviewed": "问题尚无判断；请记录 true_leak 或 not_a_leak",
    "open_cause_unknown": "不再出现的问题没有记录原因",
    "open_review_unknown": "修订对的完整性或修改说明答案仍是未知",
    "footer": (
        "由 Datakeel {version} 从 {imports} 个案例文件汇总。"
        "机器写入的字段只在两份回执能重建时计入；"
        "人工记录取自人编辑后的 case.json，Datakeel 没有核实。"
    ),
    "term_wrote": (
        "已写入 {out}：{markdown} 和 {json}，均仅限内部，不要发给供应方。"
        "退出码 0 只表示汇总已写出，不表示任何数据集通过。"
    ),
}


def text(lang: Lang, key: str, /, **values: object) -> str:
    """Return one localized sentence with its placeholders filled."""
    return (_ZH if lang == "zh" else _EN)[key].format(**values)
