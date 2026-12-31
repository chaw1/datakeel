# Resubmission Recheck (`audit --baseline`, `recheck-case`, `recheck-summary`)

Use this guide when a supplier sent a corrected batch, when the user kept only an earlier
receipt, when there have been two or more rounds, or when reviewers disagree about a finding.
Everything runs offline on local files.

**Requires v0.30.0 or later.** Use the matching GitHub release wheel or run the examples in
a v0.30.0 checkout. Check `datakeel recheck-case --help` in the installed environment before
the first run. The 0.29.0 CLI lacks these commands. Do not substitute unrelated flags.

## 1. Pick the path from the user's question

| The user asks or has | Path |
| --- | --- |
| "Does the resubmission still leak?" or a CI gate on it | §2 leakage state: `audit --baseline` with `--fail-on-leakage --fail-on-new` |
| "Only stop new problems", and the user explicitly accepts the findings that are still present | §2 new only: `audit --baseline` with `--fail-on-new` |
| A reply to the supplier, or a record of this round | §3 `recheck-case` |
| Only the earlier `--json` receipt is left, not the earlier data | §3 `recheck-case --baseline RECEIPT` |
| A second or later resubmission | §3 chain from the previous case's `receipt-after.json` |
| "What is still open?", several rounds, reviewers disagree, or a hand-edited case | §5 `recheck-summary` |
| A summary set a case file aside, or wrote `restored-I<n>-case.json` | §6 recovery |

Ask which question the user has when it is unclear. Leakage state and "only new" are different
answers: the first fails on every cross-split finding, old or new; the second lets known
findings through. Never switch from the first to the second to get a green run.

## 2. Gate a resubmission in a terminal or CI (`audit --baseline`)

```bash
# Earlier batch: save stdout as receipt-1.json (v0.30.0 checkout)
uv run datakeel audit ./batch-1 --leakage-only --json
# Leakage state: fails on every finding, old or new, and on a recheck that cannot be compared
uv run datakeel audit ./batch-2 --leakage-only --baseline ./receipt-1.json --fail-on-leakage --fail-on-new --json
# New only, after the user explicitly accepted the still-present findings
uv run datakeel audit ./batch-2 --leakage-only --baseline ./receipt-1.json --fail-on-new --json
```

| Exit | Meaning |
| --- | --- |
| `0` | No requested gate failed. Without `--fail-on-new` a not-comparable recheck also exits `0`: read `recheck.comparable` |
| `1` | A gate failed: `cross_split_leakage`, `leakage_check_incomplete`, `new_findings` or `recheck_not_comparable` |
| `2` | Unreadable input or baseline, a file that is not an `audit --json` receipt, `--fail-on-new` without `--baseline`, or `--format lerobot` |

With "new only", still report how many findings are `still_present`; never call that batch
leak-free.

## 3. Keep a round as a case (`recheck-case`)

1. Choose a new or empty `--out` folder outside every dataset folder. Each run needs its own
   folder. Never delete, empty or reuse an earlier case folder.
2. Use one neutral `--dataset` name for every round of the same dataset (no local paths,
   customer or people names) and labels that name each revision once.
3. Run one of:

```bash
# First resubmission, earlier data still available
uv run datakeel recheck-case ./deliveries/v2 --before ./deliveries/v1 --out ./recheck/case-v1-v2 --dataset vendor-a-captions --before-label v1 --after-label v2
# Only the earlier receipt is left
uv run datakeel recheck-case ./deliveries/v2 --baseline ./receipt-v1.json --out ./recheck/case-v1-v2 --dataset vendor-a-captions --before-label v1 --after-label v2
# Next resubmission: chain from the kept receipt, with a new folder
uv run datakeel recheck-case ./deliveries/v3 --baseline ./recheck/case-v1-v2/receipt-after.json --out ./recheck/case-v2-v3 --dataset vendor-a-captions --before-label v2 --after-label v3
cmp ./recheck/case-v1-v2/receipt-after.json ./recheck/case-v2-v3/receipt-before.json
```

Add `--lang zh` for Chinese notes. `--format` works as with `audit`, except `lerobot`.

| Exit | Meaning | Next |
| --- | --- | --- |
| `0` | Case written; both receipts were compared | Not an acceptance. Every verdict, cause and review answer is `unknown` |
| `1` | Case written, `NOT COMPARABLE` | No conclusion, neither rejected nor passed. Fix the reasons below and run again into a new folder |
| `2` | Nothing written: invalid input, unreadable receipt, or `--out` not new/empty or inside a dataset | Fix the input or pick another new folder |

| `recheck.reasons` | Fix |
| --- | --- |
| `baseline_has_no_content_keys` | The receipt predates recheck. Rerun `audit --leakage-only --json` on the earlier batch; if that data is gone, say no comparison is possible |
| `fingerprint_version_differs`, `signals_differ`, `image_threshold_differs`, `text_threshold_differs` | Make both receipts with the same Datakeel build and checks |
| `baseline_not_fully_checked`, `current_not_fully_checked` | Every sample needs train, val or test, with at least two splits |

Report statuses as still present, no longer present with its reason (`single_split`,
`content_absent`, `not_matched`), new, or not comparable. `no_longer_present` is not fixed.

## 4. File boundaries and who decides

| File | May it leave the team? |
| --- | --- |
| `return-note.md` | Yes, and it is the only one. A person sends it after reading it |
| `review-checklist.md`, `case.json`, `receipt-before.json`, `receipt-after.json` | No |
| `summary.md`, `summary.json`, `restored-I<n>-case.json` | No |

- Never send, upload, email, attach or post any of these files yourself. Give the user the path
  of `return-note.md` and ask them to check names, the file names under *Now*, and the last
  paragraph (a source build tells the supplier the published release may lack
  `--leakage-only`; do not add a command their Datakeel lacks).
- Receipts let anyone confirm a guessed short text by hashing it. Keep them as confidential as
  the dataset.

People own these `case.json` fields; Datakeel and agents leave them `unknown`:

| Field | Values |
| --- | --- |
| `findings[].verdict` | `unknown`, `true_leak`, `not_a_leak` |
| `findings[].cause` (only on findings that stopped appearing) | `unknown`, `removed`, `rewritten`, `moved`, `unexplained` |
| `review.coverage_before`, `review.coverage_after` | `unknown`, `complete`, `partial` |
| `review.fix_note_consistency` | `unknown`, `consistent`, `inconsistent`, `no_fix_note` |
| `dataset` | The neutral dataset name |

- Write a value only when the user tells you what a named person decided for a specific finding
  key, then say what you changed. Never infer one from a status, the data or a supplier claim
  the reviewer has not adopted: `single_split` is not `moved`, `content_absent` is not
  `removed`.
- Never change statuses, reasons, counts, keys, revisions or receipts, never add or delete
  findings, and never add fields (such as who decided); the summary then sets the file aside.
- Two reviewers disagree: do not pick one. Keep the second opinion in a copy
  (`cp -R ./recheck/case-v1-v2 ./recheck/case-v1-v2-second-look`, then edit the copy) and
  summarize; `verdict_conflict` stays open until the person who owns the decision makes the
  records agree.

## 5. Summarize reviewed cases (`recheck-summary`)

```bash
uv run datakeel recheck-summary ./recheck/case-v1-v2 ./recheck/case-v2-v3 --out ./recheck/summary-1 --lang zh
```

- Exit `0` means the summary was written, not that any dataset passed. Exit `2` writes nothing:
  an unreadable `case.json`, or `--out` not new/empty or inside a case folder.
- Each run needs a new `--out`. Pass every case folder of the dataset, including set-aside or
  disagreeing ones; never leave one out to make an answer look complete.
- Report the four answers and the first open item. Only case files rebuilt from their two
  receipts are counted; not-comparable pairs are listed but left out of every number, and a
  dataset with a set-aside case file answers `incomplete`.
- To trace an open item: take its 12-character key prefix from *Open items* in `summary.md`,
  find the pair and import under *Issues*, the case folder under *Revision pairs*, then the same
  prefix in that folder's `review-checklist.md`, which lists every copy by file and line.

## 6. Recover a set-aside case file

| Check | Recover |
| --- | --- |
| `case_edited` | Show the user `restored-I<n>-case.json` from `--out`: it keeps verdicts, causes, review answers and dataset name; deleted findings return as `unknown`. Only after the user agrees, keep the edited `case.json` outside the case folder and copy the restored file over it, then summarize into a new `--out` |
| `evidence_missing`, `evidence_mismatch` | Put back the original receipt bytes. A receipt from a new `audit` run is not the original; if none is left, re-create the case into a new folder |
| `receipts_disagree` | Put back the receipts made with the case, or re-create it |
| `digest_only` | Re-create the case with `recheck-case` into a new folder |
| `case_invalid` | Undo the edit (a value outside the table above, or an added field), or re-create the case |

Contradictions (`verdict_conflict`, `cause_conflict`, `review_conflict`, `results_differ`,
`label_conflict`) go to a person with both values and their `P…`/`I…` references.
`not_comparable` needs a new case after the reasons in §3 are fixed. `unreviewed`,
`cause_unknown` and `review_unknown` go to the reviewer with the checklist.

To rehearse every path on fictional data, follow `docs/RECHECK_RECEIVER.md` in a checkout with
the samples in `docs/samples/`.
