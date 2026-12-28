# 30-minute external review guide

Thank you for looking. This project has plenty of self-reported
testing and very little independent review, so a sceptical half
hour from you is worth more than another internal test batch.
Please try to break things; a clear failure report is a success
for this exercise.

## Minutes 0–5: install and run the kit

```sh
pip install qasida==3.0.1
git clone https://github.com/themythofsisyphusjayant/RED-MOON-
cd RED-MOON-
python3 validation/run_validation.py --all
```

Note anything that failed, confused you, or took longer than it
should. Compare with `validation/RESULTS.md` and
`validation/LIMITATIONS.md` — including the three known
hosted-compiler segfaults in `validation/known_failures/`.

## Minutes 5–20: write three small programs of your own

Use only the README/guide (`qasida guide`) — no asking the author.

1. A string-processing program (parse something, transform it).
2. A data-structure program (struct + array, or enum + match).
3. Something deliberately wrong: a type error, an out-of-bounds
   index, an overflow, a broken contract. Judge the error message:
   did it tell you what to fix?

If you get stuck for more than a few minutes, that is a finding —
write down where.

## Minutes 20–30: answer five questions

1. What is the worst design decision you saw, and why?
2. Where did the documentation fail you first?
3. What broke, crashed, or behaved unexpectedly? Exact program
   and commands, please.
4. What would stop you using this for a real small tool today?
5. What one change would most increase your trust?

## Reporting

Open an issue with the external validation template
(`.github/ISSUE_TEMPLATE/external_validation.md`) and paste your
answers, platform, `qasida --version`, and kit output. Negative
results are explicitly welcome and will be credited. If you would
rather not be named, say so in the issue.
