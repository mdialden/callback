# Search benchmark

Real public postings, labelled by hand, used to measure two things: how many good openings the search keeps, and how many of its picks are good.

- `postings.jsonl`: one posting per line. Collected on 2026-12-21 from Indeed, We Work Remotely, Himalayas, Jobicy and Remotive for the six synthetic people in `examples/`. Each search used the person's own titles and some wide words ("store", "maintenance", "marketing"), so the set has plenty of wrong answers in it.
- Contact details, links and phone numbers are stripped. `notes` holds only a few lines about hours, licences, experience and place, not the whole posting.
- `want`: 2 is the job they asked for, 1 is close enough to be worth seeing, 0 is not for them.
- `open`: `yes` when it is within the distance they gave (or is a remote role open to their country), `no` when it is not, `edge` when it is a coin toss. Edge rows are left out of the scores.
- `split`: `tune` rows (about 60%) may be looked at while changing the matcher. `held` rows (about 40%) are only scored. The split comes from a hash of the title and employer.

The labels were written before the matcher was changed (see the git history), by one reader, from the title, employer, place and notes. If you disagree with a label, change it in its own commit and say why. Do not change a label to make a score go up.

Run it: `python3 tests/benchmark/run.py` (add `--split tune --misses` to see what went wrong; do not do that with `held`).
