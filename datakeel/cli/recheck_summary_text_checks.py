# Copyright 2026 Datakeel contributors
# SPDX-License-Identifier: Apache-2.0
# The Chinese table uses Chinese punctuation on purpose.
# ruff: noqa: RUF001

"""Wording for checking case files against their receipts; both tables share every key.

``rebuilt`` means both receipts rebuilt the case's machine-written fields. A digest that
matches only says the receipt bytes are the ones the case recorded, so it is never shown as
checked on its own.
"""

CHECKS_EN = {
    "evidence_verified": "digest matches",
    "evidence_unreadable": "not a receipt",
    "evidence_missing": "missing",
    "evidence_mismatch": "digest differs",
    "evidence_invalid_reference": "invalid name",
    "evidence_not_checked": "not checked",
    "import_rebuilt": "rebuilt from both receipts",
    "import_set_aside": "set aside `{check}`; receipts {sides}",
    "status_incomplete": "a case file is set aside; no answer until it is fixed",
    "aside_title": "## Case files set aside (not counted)",
    "aside_none": (
        "None: every case file matches what its two receipts rebuild. People's verdicts, causes, "
        "review answers and dataset names are taken as edited."
    ),
    "aside_line": "{ref} `{source}` · {dataset} · `{check}`{differs}: {what}.",
    "aside_differs": " ({fields})",
    "aside_restored": (
        "Restored copy `{file}` keeps the dataset name, review answers and unambiguous verdicts "
        "and causes for matching keys. Conflicting duplicates need a fresh answer. Check the copy "
        "against the original before replacing case.json and summarizing again."
    ),
    "term_aside": "Set aside, not counted:",
    "open_case_invalid": (
        "case.json is not a valid case (fields named, no values); undo that edit, or re-create "
        "the case with recheck-case, then summarize again"
    ),
    "open_case_edited": (
        "machine-written fields of case.json differ from what its two receipts rebuild; use the "
        "restored copy written beside the summary"
    ),
    "open_receipts_disagree": (
        "the later receipt's comparison does not fit the earlier receipt, so the two do not "
        "belong to one case; put back the receipts sent with this case or re-create it"
    ),
    "open_evidence_mismatch": (
        "receipt bytes differ from the digest in case.json; put back the receipt sent with the "
        "case, or re-create the case"
    ),
    "open_evidence_missing": (
        "a receipt named in case.json is missing or unreadable; put it back next to case.json"
    ),
    "open_digest_only": (
        "only the receipt digests could be checked; these receipts cannot rebuild the comparison, "
        "so re-create the case with recheck-case"
    ),
}

CHECKS_ZH = {
    "evidence_verified": "摘要相符",
    "evidence_unreadable": "不是回执",
    "evidence_missing": "缺失",
    "evidence_mismatch": "摘要不符",
    "evidence_invalid_reference": "文件名无效",
    "evidence_not_checked": "未核对",
    "import_rebuilt": "已由两份回执重建",
    "import_set_aside": "已搁置 `{check}`；回执{sides}",
    "status_incomplete": "有案例文件被搁置，修好前不下结论",
    "aside_title": "## 已搁置的案例文件（不计入）",
    "aside_none": (
        "无：每个案例文件都与两份回执重建的结果一致。人工填写的判断、原因、完整性答案和数据集名"
        "按编辑后的内容采用。"
    ),
    "aside_line": "{ref} `{source}` · {dataset} · `{check}`{differs}：{what}。",
    "aside_differs": "（{fields}）",
    "aside_restored": (
        "恢复副本 `{file}` 保留了数据集名、复核答案和相同问题键下无冲突的判断与原因。"
        "重复记录中有冲突的答案请重新填写。对照原件核实后，用副本覆盖 case.json，再重新汇总。"
    ),
    "term_aside": "已搁置、不计入：",
    "open_case_invalid": (
        "case.json 不是有效案例（只列字段名，不含取值）；撤销该处编辑，"
        "或用 recheck-case 重建案例后再汇总"
    ),
    "open_case_edited": (
        "case.json 中机器写入的字段与两份回执重建的结果不符；改用汇总旁写出的恢复副本"
    ),
    "open_receipts_disagree": (
        "之后回执中的比对与之前回执对不上，两份回执不属于同一案例；"
        "放回随该案例发出的回执，或重建案例"
    ),
    "open_evidence_mismatch": (
        "回执字节与 case.json 记录的摘要不符；放回随案例发出的原回执，或重建案例"
    ),
    "open_evidence_missing": "case.json 中列出的回执缺失或无法读取；把它放回 case.json 旁",
    "open_digest_only": "只能核对回执摘要，这两份回执无法恢复比对；用 recheck-case 重建案例",
}
