# Resubmission recheck (`audit --baseline`)

[简体中文](RECHECK.zh.md) · [GitHub Action](GITHUB_ACTION.md) · [Training splits](TRAINING.md)

> Use the v0.30.0 checkout or the wheel from the [GitHub release](https://github.com/chaw1/datakeel/releases/tag/v0.30.0). The examples use the checkout.

A supplier resubmits a batch after your first audit. Counting leakage pairs again does not tell
you which findings remain, which went away and which are new: two batches can both report two
pairs and still differ in every pair. `datakeel audit --baseline` compares the new batch with the
first run's `--json` output (the *receipt*) by content and lists each finding as still present,
no longer present, new, or not comparable, with sample locations and a next step.

## First run in two commands

From a checkout of this repository:

```bash
uv run datakeel audit docs/samples/recheck-batch-1.jsonl --json > receipt-1.json
uv run datakeel audit docs/samples/recheck-batch-2.jsonl --baseline receipt-1.json
```

Add `--json` to the second command to get the same result as data in `recheck`. Add
`--fail-on-new` to exit `1` on new findings or receipts that cannot be compared.

The samples hold three fictional sentences, A, B and C, each on two adjacent lines:

| Lines | Sentence | First batch | Resubmission | Expected status |
| --- | --- | --- | --- | --- |
| 1–2 | A | train, test | train, train | no longer present, `single_split` (only in train now) |
| 3–4 | B | train, test | train, test | still present |
| 5–6 | C | train, train | train, test | new |

Both batches report two cross-split pairs. The recheck reports one still present, one no longer
present and one new finding: `Result: still present 1 · no longer present 1 · new 1`.

Two counterexamples ship next to them:

- `recheck-batch-2-reordered.jsonl` puts C on lines 1–2 and A on lines 5–6. Its pairs sit on
  the same line numbers as the first batch, yet the recheck still reports B still present,
  A no longer present and C new, because line numbers never decide a status.
- `recheck-batch-2-unassigned.jsonl` leaves one line without a split. The recheck is
  `NOT COMPARABLE` with reason `current_not_fully_checked`; with `--fail-on-new` the gate
  `recheck_not_comparable` exits `1`.

## Review a resubmission as a case

`audit --baseline` answers in a terminal or in CI. When you have to reply to the supplier and
keep a record, `datakeel recheck-case` runs the same leakage-only audit and comparison and
writes the result to a folder:

```bash
uv run datakeel recheck-case docs/samples/recheck-batch-2.jsonl \
  --before docs/samples/recheck-batch-1.jsonl --out recheck-case \
  --before-label "batch 1" --after-label "batch 2"
```

If you kept the earlier receipt instead of the earlier data, pass `--baseline RECEIPT.json`
instead of `--before`. Add `--lang zh` for Chinese notes. Add `--dataset NAME` (up to 100
printable characters, such as a public dataset name, never a local path) so that
[`recheck-summary`](#summarize-several-cases) can tell cases of different datasets apart; it is
stored in `case.json` and not shown in the return note. `--format` works as with `audit`,
except that `lerobot` is not supported. `--out` must be a new or empty folder outside the
dataset folders, so each run needs a new folder; an earlier case is never overwritten.

| File | Who sees it | Contents |
| --- | --- | --- |
| `return-note.md` | Send to the supplier | Revision labels, the checked scope and the result. Lists what to fix and what to confirm by file name, line number and 12-character fingerprint prefix |
| `review-checklist.md` | Internal | Receipt digests, every finding with its locations, what to check and where to record it |
| `case.json` | Internal | The case record (`case_version: 1`, `audience: internal`, and a `notice` saying it is internal and not an acceptance): tool version and install origin, both revisions, comparability, counts, every finding and the human judgements |
| `receipt-before.json`, `receipt-after.json` | Internal | The exact receipts that were compared. Keep `receipt-after.json` as the baseline for the next resubmission |

`receipt-after.json` holds the same findings and comparison that
`audit AFTER --leakage-only --baseline receipt-before.json --json` prints for the same data, so
anyone with both revisions can replay the case.

Read `return-note.md` before you send it. Its last paragraph tells the supplier how to list every
copy themselves, and it only names `datakeel audit <copy> --leakage-only --json` when the
Datakeel that wrote the case was installed from a package index (`tool.installed_from:
package_index`). A build of this repository (`uv run` in a checkout, a local wheel or a VCS
install, recorded as `source`) adds `(source build)` to the version in the note and the
checklist, and says instead that the published release with the same number may lack
`--leakage-only`, so the supplier asks you which build to use. `unknown` means Datakeel could not
read its own install record and is treated like `source`.

| Exit | When |
| --- | --- |
| `0` | The case was written and the receipts are comparable. Comparable is not accepted: every verdict, cause and review answer is still `unknown`, and the terminal says so |
| `1` | The case was written but is not comparable: no conclusion is drawn |
| `2` | Invalid input, an unreadable receipt, or an unsafe `--out`. Nothing is written |

With the samples, the note reads `Result: still present 1 · no longer present 1 · new 1`:
sentence B under *Please fix*, sentence C under *Please fix* as new, and sentence A under
*Please confirm* because it is now only in train. With `recheck-batch-2-unassigned.jsonl` the
note reads `NOT COMPARABLE`, gives the reason, and lists nothing to fix or confirm, because
nothing was compared.

### What a case records and what it leaves unknown

For each side, `case.json` records the label, receipt SHA-256, source (`dataset` or `receipt`),
format, sample and split counts, inventory digest and checked scope. `measured` holds what this
run counted: findings before and now, still present, no longer present by reason, new, and
findings that are no longer present but have a related new finding (a possible rewrite).
`measured` is `null` when the receipts are not comparable.

Datakeel cannot judge the following, so they start as `unknown` and stay so until a person edits
`case.json`:

- `findings[].verdict`: `true_leak` or `not_a_leak`.
- `findings[].cause`, only on `no_longer_present` findings: what a person learned about why the
  finding stopped appearing. `removed` (the copies were deleted), `rewritten` (the content was
  changed), `moved` (moved into one split on purpose) or `unexplained` (asked, but nobody could
  say). The machine `reason` never fills it in: `content_absent` does not mean removed and
  `single_split` does not mean moved. A cause on any other status makes the case invalid.
- `review.fix_note_consistency`: `consistent`, `inconsistent` or `no_fix_note`, comparing the
  supplier's change notes with the statuses.
- `review.coverage_before`, `review.coverage_after`: `complete` or `partial`, that is, whether
  each local copy holds the whole revision.

When you combine cases, count `unknown` separately: it is neither yes nor no. Labels are
optional and appear in the return note, so use a dataset name and revision, never a local path.
Without labels, the inventory digest still ties each side to its content.

The return note holds no sample text, absolute paths, full fingerprints or reviewer judgements.
It does name the supplier's own files and line numbers. `case.json`, the checklist and the
receipts hold full fingerprints (see [Confidentiality](#confidentiality)), so keep them
internal.

Limits of a case:

- Only cross-split leakage is checked. A corrupt image ends the run with exit `2` instead of
  becoming a quality finding.
- With `--baseline`, the earlier receipt does not record which Datakeel version produced it.
  `tool.version` is the version that ran the case.
- A case covers one pair of revisions. To combine cases, use
  [`recheck-summary`](#summarize-several-cases).

## Summarize several cases

After several resubmissions, or several datasets, people need one answer: which datasets have a
cross-split duplicate a person confirmed, how much was confirmed, how many findings stopped
appearing for a reason nobody recorded, and what to do first. `datakeel recheck-summary` reads
case folders written by `recheck-case`, after people edited their `case.json`, and writes a new
folder:

```bash
uv run datakeel recheck-summary case-v1-v2 case-v2-v3 --out recheck-summary
```

A `case.json` path works as well as its folder. Add `--lang zh` for Chinese. It reads only each
`case.json` and the two receipts next to it; it never reads a dataset or runs an audit. `--out`
must be a new or empty folder outside the case folders, so a summary is never overwritten.

| File | Who sees it | Contents |
| --- | --- | --- |
| `summary.md` | Internal; never send it to a supplier | Report: the four answers, set-aside case files, scope and denominators, revision pairs, datasets, machine observations, human records, what was not counted, every issue and the open items |
| `summary.json` | Internal; never send it to a supplier | The same as data (`summary_version: 1`, `audience: internal`, a `notice`, and the version and install origin of the Datakeel that wrote it) |
| `restored-I<n>-case.json` | Internal; only when a case was set aside as `case_edited` | That case rebuilt from its two receipts, with its verdicts, causes, review answers and dataset name kept |

| Exit | When |
| --- | --- |
| `0` | The summary was written. That is not a pass for any dataset: set-aside case files, open items, conflicts and not-comparable pairs do not change it |
| `2` | A `case.json` is missing or unreadable, or `--out` is unsafe. Nothing is written |

### What is merged and what stays apart

- **Revision pair**: the dataset name plus both inventory digests (the receipt digest when a side
  has no inventory). Labels are only shown. Importing the same pair twice counts it once; the
  import is marked as a repeat. When one label names different revisions, `label_conflict` is
  opened.
- **Issue**: one finding key in one dataset, counted once however many pairs, imports or copies
  show it. Three identical copies are one issue with three copies. Findings under different
  rules stay different issues and point at each other (`related`).
- **Human records** from repeat imports or several pairs are merged: `unknown` never overrides a
  recorded value, and two different recorded values become `conflict`, never one of them.
- **Counted pairs** are comparable, have at least one case file rebuilt from its receipts, and
  every such file agrees on what was measured. Other pairs stay in the report with their
  reasons, but their findings, verdicts and causes are left out of every number (see *Not
  counted*). A not-comparable pair is no conclusion, not a pass.
- **Checked case files**: people edit `case.json` by hand, so every file is checked on its own,
  even when it is imported once. Its receipts must match the SHA-256 the case recorded; then the
  later receipt's comparison must fit the earlier receipt (same rules as `audit --baseline`), and
  the two receipts rebuild every machine-written field: revisions, comparability, reasons,
  counts and each finding's key, rule, status, reason, splits and related keys. Only a file
  that matches (`rebuilt`) is counted. `verdict`, `cause`, `review` and `dataset` are people's
  fields and are taken as edited. No dataset is read; this catches mistakes, not forgery.
- **Set-aside case files** are listed by import (`I3`) and folder name right after the answers,
  and come first among the open items. Other case files are still counted. While a dataset has
  one, an answer that would ask for no fix (no finding, every finding judged not a leak, no
  conclusion) is `incomplete` instead: no answer until the file is fixed.

  | Check | What happened | Recover |
  | --- | --- | --- |
  | `case_edited` | A finding deleted, added or repeated, or a status, reason, count or revision field changed | Check `restored-I<n>-case.json` in `--out`, copy it over that folder's `case.json`, summarize again |
  | `receipts_disagree` | The two receipts do not belong to one comparison | Put back the receipts sent with the case, or re-create it |
  | `evidence_mismatch` / `evidence_missing` | A receipt differs from its recorded digest, or is missing | Put back the original receipt |
  | `digest_only` | Digests match, but the receipts cannot rebuild the comparison (for example not a receipt) | Re-create the case with `recheck-case` |
  | `case_invalid` | `case.json` is not a valid case; fields are named, never values | Undo the edit, or re-create the case |

  When a finding has duplicate rows, recovery keeps each verdict or cause with one distinct
  known value. Conflicting fields revert to `unknown`. Check the original before filling them in.

  A digest that matches only says the bytes are the ones the case recorded; the report never
  calls that checked. Copy counts come only from receipts of counted case files.

Machine observations and human records are separate sections and never feed each other:

| Machine observation (measured) | Human record (written in `case.json`) |
| --- | --- |
| statuses, `single_split` / `content_absent` / `not_matched`, related keys, copies | `verdict`, `cause`, coverage, change-note consistency |

The report crosses them in one table: rows are machine reasons, columns are recorded causes, so a
`content_absent` finding nobody explained is shown as such, never as removed.

### The four answers and the open items

1. Datasets with a cross-split duplicate a person confirmed, then every dataset's answer:
   confirmed, reviewers disagree, machine findings without a verdict, every finding judged not a
   leak, no finding, no comparable pair (no conclusion), or `incomplete` (a case file is set
   aside).
2. Confirmed issues out of all issues in counted pairs, how many of them are still present in the
   latest revision, and how many are not a leak, disputed or unreviewed.
3. Findings that stopped appearing whose cause is not known, out of all that stopped appearing:
   never recorded, asked but unexplained, or records disagree.
4. The first open item. Open items are ordered: set-aside case files (`case_invalid`,
   `case_edited`, `receipts_disagree`, `evidence_mismatch`, `evidence_missing`, `digest_only`),
   contradictions (`verdict_conflict`, `cause_conflict`, `review_conflict`, `results_differ`,
   `label_conflict`), missing names and comparisons (`dataset_unnamed`, `not_comparable`), then
   missing human records (`unreviewed`, `cause_unknown`, `review_unknown`).
   Each item names its dataset, count and back-references: pairs (`P1`), imports (`I1`),
   labels or finding keys.

The summary is internal: it holds finding keys and case folder names, but no sample text or
local paths. It is not a quality grade, an acceptance or a payment decision. With the fictional
samples below it shows how the merge works, not evidence about real suppliers.

### Try it with the samples

`recheck-batch-3.jsonl` is a fictional third revision after `recheck-batch-2.jsonl`: A is back
in train and test (new), B is only in train (`single_split`), C is gone (`content_absent`), and a
new sentence D has three copies, two in train and one in test (one new finding with three
copies).

[First recheck as a receiver](RECHECK_RECEIVER.md) runs the whole path with these samples: two
chained cases, the records a reviewer adds, the summary, and tracing its first open item back to
a file and line. It also shows how to add a `verdict_conflict` (a copy of `case-v1-v2` with a
different verdict) and a `label_conflict` (a case for `recheck-batch-2-unassigned.jsonl`
labelled `v2`).

## Statuses

| Status | Meaning | Next step |
| --- | --- | --- |
| `still_present` | The same content still crosses splits | Keep it in one split before accepting |
| `no_longer_present` | The baseline finding no longer appears; see `reason` | Review the reason. This is **not** proof of a fix |
| `new` | A finding that is not in the baseline | Keep it in one split, or ask why it appeared |
| `not_comparable` | Nothing was compared, see `recheck.reasons` | Fix the reasons and run again. This is **not** a pass |

`no_longer_present` always carries a reason:

- `single_split`: the content is still in this batch, but now in one split only. Confirm that
  split is intended.
- `content_absent`: no copy of the content is left in any split. It may have been removed or
  rewritten; Datakeel cannot tell which.
- `not_matched`: copies remain in several splits but the rule no longer matched them. Review by
  hand.

When a new finding shares content with a baseline finding, both list each other in
`related_keys`. Example: the test copy of A is rewritten while train keeps the original. A's exact
finding becomes `no_longer_present` with `single_split` (the original is still in train, so it is
not `content_absent`), and the rewritten pair appears as a related new `leakage.text` finding.

## How findings are identified

Each finding has a `key` made of its rule and content fingerprints only:

- `leakage.exact`: SHA-256 of the sample bytes. Three identical copies are one finding with three
  locations, never three findings.
- `leakage.image`, `leakage.text`: the sorted SHA-256 pair of two near-duplicate samples.
  Near-duplicates with identical bytes are reported once, as exact.
- `leakage.group`: SHA-256 of the shared group key; the key itself is never written.

Sample IDs (`file#line` or relative paths) and splits appear in `locations` for readers but are
never compared. Renaming a file or reordering lines keeps every key.

## Comparability

Two receipts are compared only when every check matches. Otherwise every finding becomes
`not_comparable` and `recheck.reasons` lists why:

| Reason | Fix |
| --- | --- |
| `baseline_has_no_content_keys` | The baseline came from a Datakeel without recheck. Rerun `audit --json` on the earlier batch |
| `fingerprint_version_differs`, `signals_differ`, `image_threshold_differs`, `text_threshold_differs` | Make both receipts with the same Datakeel version and checks |
| `baseline_not_fully_checked`, `current_not_fully_checked` | Assign every sample to train, val or test, with at least two splits |

`recheck.inventory` is `same`, `different` or `unknown`: a digest of every sample's split and
SHA-256, so it ignores names and order. It is informational and does not affect statuses.

## Gates and exit codes

| Exit | When |
| --- | --- |
| `0` | The audit finished and no requested gate failed |
| `1` | A requested gate failed: `cross_split_leakage`, `leakage_check_incomplete`, `score_below_threshold`, `new_findings`, `recheck_not_comparable` |
| `2` | Unreadable input or baseline, a file that is not an `audit --json` receipt, `--fail-on-new` without `--baseline`, or either flag with `--format lerobot` |

`--fail-on-new` only adds gates. `--fail-on-leakage` still fails on every finding, old or new.
Without `--fail-on-new`, a not-comparable recheck exits `0` but the report says
`NOT COMPARABLE ... not a pass` and JSON has `"comparable": false`; automation must check it (the
GitHub Action's `recheck` output is then `not-comparable`) or use `--fail-on-new`.

## Receipt fields

`audit --json` keeps `schema_version: 1` and adds fields:

- `findings[]`: `key`, `rule`, `content` (fingerprints), `splits`, `locations`.
- `inventory`: `sample_count` and `digest`.
- `checks`: `fingerprint_version`, `signals`, `image_threshold`, `text_threshold`, `coverage`.
- `recheck` (only with `--baseline`): `comparable`, `reasons`, `inventory`,
  `baseline_sample_count`, `summary`, `items[]` and `next_step`. Each item has `status`, `key`,
  `rule`, `reason`, `splits_before`, `splits_now`, `locations_before`, `locations_now`,
  `related_keys`, `note` and `next_step`.

Unknown fields in a baseline are ignored, so a receipt from a newer release can still be read.

## Confidentiality

Reports and receipts never contain sample text or absolute paths, and baseline errors do not
echo paths or receipt values. Receipts do contain sample IDs (file names and line numbers) and
SHA-256 fingerprints. Anyone holding a receipt can confirm a guessed short text, such as a name
or a label, by hashing it. Keep receipts as confidential as the dataset: do not publish them,
attach them to public issues or upload them as public CI artifacts.

## Limits

- Identity is byte-exact. Re-encoding, whitespace or case changes produce a new key; the old
  finding shows as `no_longer_present` (`content_absent` or `single_split`), and the rewrite
  shows as a related new finding only if it is still within the near-duplicate threshold.
- Near-duplicate findings are pairwise: three similar but different samples can form up to
  three findings.
- Comparability is decided for the whole receipt, not per finding.
- The inventory only says whether the batch changed, not which samples changed.
- `--format lerobot` does not support `--baseline` yet.
- Only leakage findings (exact, image, text and group) are compared; quality issues are not
  rechecked.
