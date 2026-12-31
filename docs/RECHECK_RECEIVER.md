# First recheck as a receiver

[简体中文](RECHECK_RECEIVER.zh.md) · [Resubmission recheck reference](RECHECK.md)

> Use a v0.30.0 checkout. Both rounds run offline on fictional files in `docs/samples/`. The 0.29.0 CLI lacks the recheck commands.

You received a dataset, found the same sample in train and test, sent it back, and got a
corrected revision. Then another. This page runs those two rounds from a checkout of this
repository with `uv`: compare, reply to the supplier, record what a person decided, summarize,
and trace an open item back to a file and line. It starts with what each file is for.

## Before you start: who may see what

| File | Written by | Read by | May it leave your team? |
| --- | --- | --- | --- |
| `return-note.md` | `recheck-case` | The supplier, after you read it | Yes. It is the only one |
| `review-checklist.md` | `recheck-case` | The reviewer | No |
| `case.json` | `recheck-case`, then the reviewer | The reviewer and `recheck-summary` | No (`audience: internal`) |
| `receipt-before.json`, `receipt-after.json` | `recheck-case` | `recheck-summary` and the next round's `--baseline` | No. Anyone holding them can confirm a guessed short text by hashing it |
| `summary.md` | `recheck-summary` | Whoever decides what to do next | No |
| `summary.json` | `recheck-summary` | Internal scripts | No (`audience: internal`) |

A command that succeeds has written files. It has not accepted any data:

| You see | It means | It does not mean |
| --- | --- | --- |
| `recheck-case` exit `0`, `"comparable": true` | Both receipts were compared under the same checks | The revision is accepted. Every verdict, cause and review answer is still `unknown` |
| `recheck-case` exit `1`, `NOT COMPARABLE` | Nothing was compared | Rejected, or passed. There is no conclusion |
| `no_longer_present` | The fingerprint no longer crosses splits | Fixed. Ask why and record the cause |
| `recheck-summary` exit `0` | The summary was written | Any dataset passed. Read its open items |

## 1. First resubmission: compare v2 with v1

```bash
W="$(mktemp -d)"
uv run datakeel recheck-case docs/samples/recheck-batch-2.jsonl \
  --before docs/samples/recheck-batch-1.jsonl --out "$W/case-v1-v2" \
  --dataset fictional-sentences --before-label v1 --after-label v2
```

`$W` stands for any new folder outside the checkout and outside the dataset. The terminal prints
`Result: still present 1 · no longer present 1 · new 1`, then `This is a comparison, not an
acceptance`, and which file may be sent. Add `--lang zh` for Chinese files.

## 2. Read the note, then send only the note

Open `$W/case-v1-v2/return-note.md` and check three things before it leaves:

- **Names.** Labels are printed in the note. The dataset name is not, but it and the case folder
  name are printed in the summary. Use neutral names: no local paths, customer or people names.
- **Locations.** Every file name under *Now* comes from the folder you audited. Audit only what
  the supplier delivered: mix in your own held-out files or another supplier's data and their
  names reach this supplier.
- **The last paragraph.** A build of this repository adds `(source build)` after the Datakeel
  version and tells the supplier that the published release may lack `--leakage-only`. Only a
  package-index install names the command to run. Do not add a command their Datakeel lacks.

Send `return-note.md`. Keep every other file.

## 3. Record what a person decided

Datakeel leaves every judgement `unknown`. `$W/case-v1-v2/review-checklist.md` lists each
finding, its locations, what to check and which `case.json` field to set. In this walkthrough
the reviewer decided that the `still_present` and `new` findings are real leaks
(`"verdict": "true_leak"`), and the supplier said the copy that is now only in train was moved
there on purpose (`"cause": "moved"`).

Edit `case.json` in any editor, or repeat exactly these edits with a small helper:

```bash
record() {  # folder, verdict for still_present and new findings (- keeps unknown), cause for single_split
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

`review` stays `unknown` until someone checks coverage and the supplier's change notes. Unknown is
counted as unknown, never as yes.

## 4. Second resubmission: continue from the kept receipt

Compare the next revision with the receipt you kept, not with data you may no longer have:

```bash
uv run datakeel recheck-case docs/samples/recheck-batch-3.jsonl \
  --baseline "$W/case-v1-v2/receipt-after.json" --out "$W/case-v2-v3" \
  --dataset fictional-sentences --before-label v2 --after-label v3
cmp "$W/case-v1-v2/receipt-after.json" "$W/case-v2-v3/receipt-before.json" && echo "same v2"
record "$W/case-v2-v3" - rewritten
```

`cmp` shows the chain is unbroken: the new case compared against the exact bytes the first case
kept, and its `case.json` records their SHA-256. In v3, B is only in train (`single_split`), C is
gone (`content_absent`), A is back in both splits and a new sentence D has three copies. The
reviewer records only that B was rewritten. Nobody has said why C disappeared, and nobody has
looked at A or D yet, so those stay `unknown`.

## 5. Summarize

```bash
uv run datakeel recheck-summary "$W/case-v1-v2" "$W/case-v2-v3" --out "$W/summary"
```

The terminal ends by saying both files are internal and that exit `0` means written, not passed.
Its four answers, with these records:

1. `fictional-sentences` has a cross-split duplicate a person confirmed.
2. Two of the four issues are confirmed (B and C, both gone by v3); A and D have no verdict.
3. One of the three findings that stopped appearing (C) has no recorded cause.
4. Do first: `unreviewed`, with the keys of A and D.

## 6. Trace an open item back to a file and line

1. In `$W/summary/summary.md`, *Open items* item 1 lists 12-character key prefixes such as
   `leakage.exact:1a2b3c4d5e6f`.
2. Find that prefix under *Issues*. *Per pair (imports)* shows each pair (`P…`) and import
   (`I…`) where it was seen, and its status there.
3. *Revision pairs* maps the `P…` to its imports; each import names its case folder (here
   `case-v2-v3`) and whether its two receipts rebuilt every machine-written field of its
   `case.json` (`rebuilt from both receipts`). Only such files are counted.
4. Search that folder's `review-checklist.md` for the same prefix. *Now* lists every copy by file
   and line, such as `recheck-batch-3.jsonl#7 (test)` for sentence D. The full key is in
   `case.json` under `findings[].key`.

Record the verdict there and summarize into a new `--out` folder; the item closes.

## 7. Optional: see a disagreement and a gap

```bash
cp -R "$W/case-v1-v2" "$W/case-v1-v2-second-look"
```

In the copy's `case.json`, change the `new` finding's `verdict` to `not_a_leak`. Then make a case
for a revision that cannot be compared:

```bash
uv run datakeel recheck-case docs/samples/recheck-batch-2-unassigned.jsonl \
  --before docs/samples/recheck-batch-1.jsonl --out "$W/case-v1-v2-incomplete" \
  --dataset fictional-sentences --before-label v1 --after-label v2
uv run datakeel recheck-summary "$W/case-v1-v2" "$W/case-v1-v2-second-look" \
  "$W/case-v1-v2-incomplete" "$W/case-v2-v3" --out "$W/summary-2"
```

The `recheck-case` run exits `1` (`NOT COMPARABLE`: one line has no split). In the new summary:

- the copy is a repeat import of the same pair, and the first open item is `verdict_conflict`.
  The summary never picks one of two different verdicts;
- the incomplete case is a pair that is not counted, with a `not_comparable` item, and
  `label_conflict` appears because `v2` now names two different revisions.

A hand edit can also go wrong. Delete one finding from another copy and summarize:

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
uv run datakeel recheck-summary "$W/case-v1-v2-trimmed" "$W/case-v2-v3" --out "$W/summary-3"
```

The terminal lists the copy under *Set aside, not counted* as `case_edited` (findings: 1
missing), the first open item is `case_edited`, and answer 1 names no dataset, because the
confirmed verdicts were only in the set-aside file. `$W/summary-3` also holds
`restored-I…-case.json`: the case rebuilt from its two receipts with the remaining verdicts and
causes; the deleted finding is back with no verdict. Copy it over and summarize again; the file
is counted:

```bash
cp "$W"/summary-3/restored-I*-case.json "$W/case-v1-v2-trimmed/case.json"
uv run datakeel recheck-summary "$W/case-v1-v2-trimmed" "$W/case-v2-v3" --out "$W/summary-4"
```

Remove the walkthrough folder with `rm -rf "$W"` when you are done.

## What this does not show

- The samples are fictional and were written to produce these statuses. A run on them
  demonstrates the commands; it is not evidence that the method finds problems in real
  deliveries, that suppliers accept the note, or that it saves anyone time.
- The verdicts and causes above were typed in by this walkthrough, not by a reviewer looking at
  data.
- Only cross-split leakage is compared. Image quality, label quality and missing samples are not.
- Nothing here ran in GitHub Actions or with a published release.
