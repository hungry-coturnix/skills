# Instagram Hashtags Skill Evals

Evaluation suite for `instagram-hashtags` (`../SKILL.md`), designed to run directly inside Antigravity via Dynamic Workflows (`run_workflow`).

## Contents

- `dataset/cases.json` — 30 frozen photo analyses randomly sampled (`seed=42`) across 6 `catalog.md` folders (`HikingBlogPost` and `PCTBlogPost`), annotated with:
  - `baseline_hashtags`: approved `v4` baseline output per photo
  - `must_include` / `must_exclude`: deterministic regression checks (visibility gate, cross-border states, wildlife vs. background flora, minor footnote filtering)
- `scripts/run_eval_workflow.py` — Antigravity `run_workflow` script that runs all 30 cases in parallel batches, checks all deterministic constraints (`<= 20` hard cap, format `^#[a-z0-9]+$`, deduplication, excluded generic/US/filler tags, paired trail abbreviations, per-case regressions), and computes Precision, Recall, F1, and Jaccard similarity against `baseline_hashtags` (or a named prior run).
- `scripts/sample_catalogs.py` — Helper script used to sample new catalog entries.
- `results/baseline_v4.json` & `results/baseline_v4.md` — Archived `v4` baseline run and human review sheet.

## Running the Eval Suite in Antigravity

Invoke via Antigravity's `run_workflow` tool (or ask Antigravity to run `/run-workflow`):

```text
/run-workflow C:\Users\Tilman\.gemini\config\skills\instagram-hashtags\evals\scripts\run_eval_workflow.py
```

Optional `Args` dictionary keys:
- `run_name` (default: `"candidate"`): label for output files `results/run_<name>.json` and `results/review_<name>.md`.
- `model` (default: `"inherit"`): model tier to test (`"inherit"`, `"flash"`, `"flash_lite"`, `"pro"`).
- `compare_to` (default: `null`): prior run name in `results/` to diff/score against; when omitted, scores against `baseline_hashtags` in `dataset/cases.json`.
- `max_hashtags` (default: `20`): hard cap enforced per photo.
- `batch_size` (default: `10`): number of concurrent agents per batch.
- `limit` (default: `null`): run only the first `N` cases for a quick smoke test.
