# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0
# The Chinese table uses Chinese punctuation on purpose.
# ruff: noqa: RUF001

"""English and Chinese wording for recheck case files; both tables share every key."""

from typing import Literal

Lang = Literal["en", "zh"]

_EN = {
    "note_title": "# Leakage recheck: return note",
    "delivery": "Delivery: {after} · compared with: {before}",
    "unnamed": "(unnamed revision)",
    "result": "Result: still present {still} · no longer present {gone} · new {new}",
    "refused": (
        "Result: NOT COMPARABLE. Nothing was compared, so this note draws no conclusion about "
        "any finding. It is neither an acceptance nor a rejection."
    ),
    "checked": (
        "Checked: cross-split leakage only ({signals}); Datakeel {version}; fingerprint "
        "v{fingerprint}; image distance ≤ {image}; text distance ≤ {text}"
    ),
    "samples": "Samples: earlier {before} · this delivery {after} · {inventory}",
    "unassigned": "no split {count}",
    "unknown": "unknown",
    "inventory_same": "same samples and splits",
    "inventory_different": "samples or splits changed",
    "inventory_unknown": "change unknown (the earlier receipt has no inventory)",
    "none_found": "Neither revision has a cross-split leakage finding.",
    "fix_title": "## Please fix ({count})",
    "fix_intro": (
        "Keep each listed content or group in one split, or explain why it must appear in "
        "more than one."
    ),
    "confirm_title": "## Please confirm ({count})",
    "why_title": "## Why there is no conclusion",
    "refused_next": (
        "Once these reasons are resolved, the receiving team will run the recheck again and "
        "send a new note."
    ),
    "open_title": "## Not established by this note",
    "open_body": (
        "Datakeel compares content fingerprints only. Whether each finding is a real leak, "
        "whether your change notes match these results, and whether this delivery holds every "
        "sample are confirmed separately by the receiving team. This note is not an acceptance."
    ),
    "footer": (
        "This note lists file names, line numbers and 12-character fingerprint prefixes from "
        "your delivery. It contains no sample text, absolute paths or reviewer notes."
    ),
    "reproduce_package_index": (
        "To list every copy yourself, install Datakeel {version} and run "
        "`datakeel audit <your copy> --leakage-only --json`; each finding key starts with the "
        "reference shown here."
    ),
    "reproduce_source": (
        "This note was made by a Datakeel {version} build that was not installed from a package "
        "index; the published release with the same number may lack `--leakage-only`. To list "
        "every copy yourself, ask the receiving team which build to use."
    ),
    "build_package_index": "",
    "build_source": " (source build)",
    "build_unknown": " (install origin unknown)",
    "before": "Before",
    "now": "Now",
    "related": "Related",
    "more": "+{count} more",
    "no_copy": "no copy in a split",
    "status_still_present": "Still present",
    "status_no_longer_present": "No longer present",
    "status_new": "New",
    "status_not_comparable": "Not compared",
    "rule_leakage.exact": "identical content across splits",
    "rule_leakage.image": "near-duplicate images across splits",
    "rule_leakage.text": "near-duplicate text across splits",
    "rule_leakage.group": "one group across splits",
    "absent_single_split": (
        "Now only in {split}: {where}. Please confirm that {split} is intended; the copies in "
        "the other split are gone."
    ),
    "absent_content_absent": (
        "No copy is left in this delivery. It may have been removed or rewritten; please say which."
    ),
    "absent_not_matched": (
        "Copies remain in {splits} but no longer match; the receiving team will review them by "
        "hand."
    ),
    "related_gone": "It may have been rewritten as {refs}.",
    "related_new": "It shares content with the earlier finding {refs}.",
    "reason_baseline_has_no_content_keys": (
        "The earlier receipt has no content fingerprints; the receiving team must regenerate it."
    ),
    "reason_settings": "The two checks used different settings ({detail}).",
    "reason_baseline_not_fully_checked": ("The earlier revision was not fully checked ({detail})."),
    "reason_current_not_fully_checked": (
        "This delivery could not be fully checked ({detail}). Every sample needs train, val or "
        "test, with at least two splits."
    ),
    "list_title": "# Recheck case: local review checklist",
    "list_internal": (
        "Internal. Do not send this file, case.json or the receipts: they hold fingerprints and "
        "locations from both revisions. Send return-note.md only."
    ),
    "side_before": "Earlier",
    "side_after": "This delivery",
    "side": "{side}: {label} · {receipt} · SHA-256 {digest}… · {source}",
    "source_dataset": "audited from local data in this run",
    "source_receipt": "copied from the given receipt",
    "tool": "Datakeel {version} · leakage only · --format {format}",
    "record_title": "## Record before relying on this case",
    "record_intro": (
        'Edit case.json. Leave "unknown" wherever you have not checked; unknown is never '
        "counted as confirmed or rejected."
    ),
    "record_coverage_before": (
        "- [ ] Does the earlier copy hold every sample of that revision? "
        "`review.coverage_before`: unknown → complete or partial"
    ),
    "record_coverage_after": (
        "- [ ] Does this copy hold every sample of the delivery? "
        "`review.coverage_after`: unknown → complete or partial"
    ),
    "record_fix_note": (
        "- [ ] Do the supplier's change notes match the statuses below? "
        "`review.fix_note_consistency`: unknown → consistent, inconsistent or no_fix_note"
    ),
    "record_verdicts": (
        "- [ ] Is each finding below a real leak? `findings[].verdict`: unknown → true_leak or "
        "not_a_leak ({recorded} of {total} recorded)"
    ),
    "record_causes": (
        "- [ ] Why did each no-longer-present finding stop appearing? Ask the supplier; the "
        "fingerprints cannot tell. `findings[].cause`: unknown → removed, rewritten, moved or "
        "unexplained ({recorded} of {total} recorded)"
    ),
    "not_comparable_title": "## Not comparable",
    "findings_title": "## Findings ({count})",
    "check_still_present": "Check: open the copies listed under Now; are they the same sample?",
    "check_new": "Check: open the copies listed under Now; are they the same sample?",
    "check_single_split": (
        "Check: confirm the remaining split is intended and ask where the other copies went."
    ),
    "check_content_absent": (
        "Check: ask whether the content was removed or rewritten; any byte change hides it."
    ),
    "check_not_matched": "Check: copies remain in several splits; review them by hand.",
    "check_no_longer_present": "Check: ask the supplier what happened to this content.",
    "check_not_comparable": "Not compared; resolve the reasons above first.",
    "record_line": "Record: set `verdict` for key `{key}` in case.json",
    "measured_title": "## Measured in this run",
    "measured_counts": (
        "- Earlier findings {baseline} · still present {still} · no longer present {gone} "
        "(single_split {single}, content_absent {absent}, not_matched {unmatched}) · new {new}"
    ),
    "measured_related": (
        "- No longer present with a related new finding (possible rewrite): {related}"
    ),
    "measured_none": "- Nothing: the receipts are not comparable, so no status was counted.",
    "measured_open": (
        "- Not measured: whether findings are real, why findings stopped appearing, change-note "
        "consistency, coverage. They stay unknown in case.json until recorded."
    ),
    "term_refused": "Recheck case: NOT COMPARABLE, no conclusion drawn (see review-checklist.md)",
    "term_not_pass": (
        "This is a comparison, not an acceptance: exit 0 only means both receipts were compared."
    ),
    "term_wrote": "Wrote {out}:",
    "term_send": "send to the supplier",
    "term_keep": "keep internal",
    "term_case": "keep internal; record manual review here",
    "term_next": "keep internal; baseline for the next resubmission",
    "term_unknown": (
        "Unknown until recorded in case.json: {total} finding verdicts, change-note "
        "consistency, coverage of both revisions."
    ),
}

_ZH = {
    "note_title": "# 跨划分泄漏复验：退回单",
    "delivery": "本次交付：{after} · 对照：{before}",
    "unnamed": "（未命名版本）",
    "result": "结果：仍在 {still} · 这次不再出现 {gone} · 新出现 {new}",
    "refused": (
        "结果：无法比较。本次没有做任何比对，因此不对任何问题下结论；本单既不是验收通过，"
        "也不是退回结论。"
    ),
    "checked": (
        "检查口径：只查跨划分泄漏（{signals}）；Datakeel {version}；指纹版本 v{fingerprint}；"
        "图片距离 ≤ {image}；文本距离 ≤ {text}"
    ),
    "samples": "样本：上一版 {before} · 本次 {after} · {inventory}",
    "unassigned": "无划分 {count}",
    "unknown": "未知",
    "inventory_same": "样本与划分完全相同",
    "inventory_different": "样本或划分有变化",
    "inventory_unknown": "是否变化未知（上一份回执没有清点摘要）",
    "none_found": "两版都没有跨划分泄漏问题。",
    "fix_title": "## 请修正（{count}）",
    "fix_intro": "请把下列每份内容或分组放进同一个划分，或说明为何必须出现在多个划分。",
    "confirm_title": "## 请确认（{count}）",
    "why_title": "## 为什么不下结论",
    "refused_next": "上述原因解决后，接收方会重新复验并发送新的退回单。",
    "open_title": "## 本单未确认的事项",
    "open_body": (
        "Datakeel 只比较内容指纹。每个问题是否真的泄漏、你方的修改说明是否与上述结果一致、"
        "本次交付是否包含全部样本，由接收方另行确认。本单不是验收结论。"
    ),
    "footer": (
        "本单只列出你方交付中的文件名、行号和 12 位指纹前缀，不含样本原文、绝对路径或复核意见。"
    ),
    "reproduce_package_index": (
        "如需列出全部副本，请安装 Datakeel {version} 后自行运行 "
        "`datakeel audit <你方副本> --leakage-only --json`，"
        "其中每个问题的 key 都以这里的编号开头。"
    ),
    "reproduce_source": (
        "本单由非包索引安装的 Datakeel {version} 构建生成，同版本号的公开发布版可能没有 "
        "`--leakage-only`。如需自行列出全部副本，请向接收方确认应使用哪个构建。"
    ),
    "build_package_index": "",
    "build_source": "（源码构建）",
    "build_unknown": "（安装来源未知）",
    "before": "之前",
    "now": "现在",
    "related": "相关",
    "more": "另 {count} 处",
    "no_copy": "任何划分中都没有",
    "status_still_present": "仍在",
    "status_no_longer_present": "这次不再出现",
    "status_new": "新出现",
    "status_not_comparable": "未比较",
    "rule_leakage.exact": "相同内容跨划分",
    "rule_leakage.image": "近似图片跨划分",
    "rule_leakage.text": "近似文本跨划分",
    "rule_leakage.group": "同一分组跨划分",
    "absent_single_split": (
        "现在只在 {split}：{where}。请确认保留在 {split} 是有意的；另一划分中的副本已不在。"
    ),
    "absent_content_absent": (
        "本次交付中已没有这份内容，可能被删除，也可能被改写，请说明是哪一种。"
    ),
    "absent_not_matched": "{splits} 中仍有副本，但规则不再命中，接收方会人工核对。",
    "related_gone": "可能已改写为 {refs}。",
    "related_new": "与上一版的问题 {refs} 共享内容。",
    "reason_baseline_has_no_content_keys": "上一份回执没有内容指纹，需由接收方重新生成。",
    "reason_settings": "两次检查的口径不同（{detail}）。",
    "reason_baseline_not_fully_checked": "上一版没有完整检查（{detail}）。",
    "reason_current_not_fully_checked": (
        "本次交付无法完整检查（{detail}）。每个样本都需要 train、val 或 test 划分，"
        "且至少有两个划分。"
    ),
    "list_title": "# 复验案例：本地人工复核清单",
    "list_internal": (
        "仅限内部。不要外发本文件、case.json 和两份回执，它们含两版的指纹与位置。"
        "对外只发 return-note.md。"
    ),
    "side_before": "上一版",
    "side_after": "本次交付",
    "side": "{side}：{label} · {receipt} · SHA-256 {digest}… · {source}",
    "source_dataset": "本次由本地数据生成",
    "source_receipt": "复制自给定回执",
    "tool": "Datakeel {version} · 只查泄漏 · --format {format}",
    "record_title": "## 依赖本案例前先记录",
    "record_intro": (
        '在 case.json 中填写。没核对过的保持 "unknown"；unknown 不会被算作确认或否定。'
    ),
    "record_coverage_before": (
        "- [ ] 上一版的本地副本是否包含该版全部样本？"
        "`review.coverage_before`：unknown → complete 或 partial"
    ),
    "record_coverage_after": (
        "- [ ] 本次的本地副本是否包含交付的全部样本？"
        "`review.coverage_after`：unknown → complete 或 partial"
    ),
    "record_fix_note": (
        "- [ ] 供应方的修改说明是否与下列状态一致？"
        "`review.fix_note_consistency`：unknown → consistent、inconsistent 或 no_fix_note"
    ),
    "record_verdicts": (
        "- [ ] 下列每个问题是否真的泄漏？`findings[].verdict`：unknown → true_leak 或 "
        "not_a_leak（已记录 {recorded}/{total}）"
    ),
    "record_causes": (
        "- [ ] 每个这次不再出现的问题是怎么消失的？请问供应方，指纹本身分辨不出。"
        "`findings[].cause`：unknown → removed、rewritten、moved 或 unexplained"
        "（已记录 {recorded}/{total}）"
    ),
    "not_comparable_title": "## 无法比较",
    "findings_title": "## 问题（{count}）",
    "check_still_present": "核对：打开「现在」下列出的副本，确认是否是同一样本。",
    "check_new": "核对：打开「现在」下列出的副本，确认是否是同一样本。",
    "check_single_split": "核对：确认保留的划分是有意的，并问清另一划分的副本去向。",
    "check_content_absent": "核对：问清内容是被删除还是被改写；字节有任何变化都会对不上。",
    "check_not_matched": "核对：多个划分中仍有副本，请人工查看。",
    "check_no_longer_present": "核对：向供应方确认这份内容的去向。",
    "check_not_comparable": "未比较；先解决上面的原因。",
    "record_line": "记录：在 case.json 中为 key `{key}` 填写 `verdict`",
    "measured_title": "## 本次实测",
    "measured_counts": (
        "- 上一版问题 {baseline} · 仍在 {still} · 这次不再出现 {gone}"
        "（single_split {single}、content_absent {absent}、not_matched {unmatched}）"
        "· 新出现 {new}"
    ),
    "measured_related": "- 这次不再出现且有相关新问题（可能是改写）：{related}",
    "measured_none": "- 无：两份回执无法比较，没有统计任何状态。",
    "measured_open": (
        "- 未测：问题真伪、问题消失的原因、修改说明一致性、样本覆盖。在 case.json 中记录前一律为 "
        "unknown。"
    ),
    "term_refused": "复验案例：无法比较，不下结论（原因见 review-checklist.md）",
    "term_not_pass": "这是比对结果，不是验收结论：退出码 0 只表示两份回执已完成比对。",
    "term_wrote": "已写入 {out}：",
    "term_send": "发给供应方",
    "term_keep": "仅限内部",
    "term_case": "仅限内部；在此记录人工复核",
    "term_next": "仅限内部；下次重交时作为基线",
    "term_unknown": (
        "在 case.json 中记录之前均为未知：{total} 个问题的真伪、修改说明一致性、两版的样本覆盖。"
    ),
}


def text(lang: Lang, key: str, /, **values: object) -> str:
    """Return one localized sentence with its placeholders filled."""
    return (_ZH if lang == "zh" else _EN)[key].format(**values)


def has_text(key: str) -> bool:
    """Report whether a wording exists, so unknown rules or reasons fall back to raw codes."""
    return key in _EN


def tool_version(lang: Lang, version: str, origin: str) -> str:
    """Mark a version not installed from a package index; it may differ from the release."""
    return version + text(lang, f"build_{origin}")
