"""Dynamic workflow (run_workflow) to evaluate the instagram-hashtags skill against the baseline suite."""

import json
import pathlib
import re

DEFAULT_SKILL_DIR = (
    pathlib.Path(__file__).resolve().parents[2]
    if "__file__" in globals()
    else pathlib.Path(r"C:\Users\Tilman\.gemini\config\skills\instagram-hashtags")
)
SKILL_DIR = pathlib.Path(args.get("skill_dir", DEFAULT_SKILL_DIR))
SKILL_PATH = pathlib.Path(args.get("skill_path", SKILL_DIR / "SKILL.md"))
DATASET_PATH = pathlib.Path(args.get("dataset_path", SKILL_DIR / "evals" / "dataset" / "cases.json"))
OUT_DIR = pathlib.Path(args.get("out_dir", SKILL_DIR / "evals" / "results"))

RUN_NAME = args.get("run_name", "candidate")
COMPARE_TO = args.get("compare_to")  # Optional prior run name; defaults to comparing against baseline_hashtags in cases.json
MODEL = args.get("model", "inherit")
BATCH_SIZE = int(args.get("batch_size", 10))
MAX_HASHTAGS = int(args.get("max_hashtags", 20))
LIMIT = args.get("limit")

HASHTAG_RE = re.compile(r"^#[a-z0-9]+$")
FORBIDDEN_US_TAGS = {"#usa", "#unitedstates", "#unitedstatesofamerica", "#us"}
FORBIDDEN_GENERIC_TAGS = {
    "#mountain",
    "#mountains",
    "#forest",
    "#forests",
    "#ridge",
    "#ridges",
    "#valley",
    "#valleys",
    "#trail",
    "#trails",
    "#basin",
    "#basins",
    "#cliff",
    "#cliffs",
    "#plateau",
    "#plateaus",
}
FORBIDDEN_FILLER_TAGS = {
    "#clouds",
    "#cirrusclouds",
    "#orographicclouds",
    "#sky",
    "#reflection",
    "#autumn",
    "#fall",
    "#autumnfoliage",
    "#fallfoliage",
    "#outcrop",
    "#overlook",
    "#retainingwall",
    "#boulder",
    "#grassland",
}
PAIRED_TRAILS = [
    ("#pacificcresttrail", "#pct"),
    ("#johnmuirtrail", "#jmt"),
    ("#appalachiantrail", "#at"),
    ("#continentaldividetrail", "#cdt"),
]

dataset = json.loads(DATASET_PATH.read_text(encoding="utf-8"))
cases = dataset["cases"]
if LIMIT:
    cases = cases[: int(LIMIT)]

skill_text = SKILL_PATH.read_text(encoding="utf-8")

compare_label = "baseline"
prev_by_id = {
    c["id"]: c["baseline_hashtags"]
    for c in cases
    if isinstance(c.get("baseline_hashtags"), list)
}
if COMPARE_TO:
    prev_path = OUT_DIR / f"run_{COMPARE_TO}.json"
    if not prev_path.exists():
        prev_path = OUT_DIR / f"{COMPARE_TO}.json"
    if prev_path.exists():
        prev_data = json.loads(prev_path.read_text(encoding="utf-8"))
        prev_by_id = {r["id"]: r["hashtags"] for r in prev_data.get("results", [])}
        compare_label = COMPARE_TO

HASHTAG_SCHEMA = {
    "type": "array",
    "items": {"type": "string"},
    "description": f"Ordered, deduplicated list of at most {MAX_HASHTAGS} lowercase Instagram hashtags matching ^#[a-z0-9]+$.",
}


def compute_set_metrics(predicted: list[str], reference: list[str]) -> dict:
    pred_set = set(predicted)
    ref_set = set(reference)
    inter = len(pred_set & ref_set)
    union = len(pred_set | ref_set)
    precision = inter / len(pred_set) if pred_set else (1.0 if not ref_set else 0.0)
    recall = inter / len(ref_set) if ref_set else (1.0 if not pred_set else 0.0)
    f1 = (2 * precision * recall / (precision + recall)) if (precision + recall) else 0.0
    jaccard = inter / union if union else 1.0
    return {
        "precision": round(precision, 4),
        "recall": round(recall, 4),
        "f1": round(f1, 4),
        "jaccard": round(jaccard, 4),
    }


def check_deterministic(hashtags: list[str], case: dict) -> list[str]:
    issues = []
    if not hashtags:
        issues.append("empty_output")
    if len(hashtags) > MAX_HASHTAGS:
        issues.append(f"exceeds_max_tags:{len(hashtags)}>{MAX_HASHTAGS}")
    seen = set()
    for tag in hashtags:
        if not HASHTAG_RE.match(tag):
            issues.append(f"invalid_format:{tag}")
        if tag in seen:
            issues.append(f"duplicate:{tag}")
        seen.add(tag)
        if tag in FORBIDDEN_US_TAGS:
            issues.append(f"forbidden_us_tag:{tag}")
        if tag in FORBIDDEN_GENERIC_TAGS:
            issues.append(f"forbidden_generic_tag:{tag}")
        if tag in FORBIDDEN_FILLER_TAGS:
            issues.append(f"forbidden_filler_tag:{tag}")
    for long_tag, short_tag in PAIRED_TRAILS:
        if (long_tag in seen) ^ (short_tag in seen):
            issues.append(f"unpaired_trail_tag:{long_tag}/{short_tag}")

    must_inc = set(case.get("must_include") or [])
    must_exc = set(case.get("must_exclude") or [])
    for t in sorted(must_inc - seen):
        issues.append(f"missing_required:{t}")
    for t in sorted(must_exc & seen):
        issues.append(f"forbidden_regression_tag:{t}")

    return issues


async def eval_single_case(case: dict) -> dict:
    prompt = (
        "Follow the skill specification below strictly to produce the recommended Instagram "
        "hashtags for the given photo analysis. Do not call any external tools or read any files; "
        "all required information is included below. Return ONLY the ordered list of hashtags "
        "via the finish tool.\n\n"
        "=== SKILL SPECIFICATION ===\n"
        f"{skill_text}\n\n"
        "=== PHOTO ANALYSIS ===\n"
        f"{case['photo_analysis']}\n"
    )
    runner = agent(
        prompt,
        schema=HASHTAG_SCHEMA,
        role=f"Hashtags ({RUN_NAME}): {case['date']}/{case['photo_filename']}",
        model=MODEL,
    )
    hashtags = await runner
    usage = tokens_used(runner)
    issues = check_deterministic(hashtags, case)

    diff = None
    metrics = None
    if case["id"] in prev_by_id:
        ref_tags = prev_by_id[case["id"]]
        ref_set = set(ref_tags)
        curr_set = set(hashtags)
        diff = {
            "added": [t for t in hashtags if t not in ref_set],
            "removed": [t for t in ref_tags if t not in curr_set],
        }
        metrics = compute_set_metrics(hashtags, ref_tags)

    return {
        "id": case["id"],
        "source": case["source"],
        "date": case["date"],
        "photo_filename": case["photo_filename"],
        "location": case["location"],
        "suggested_caption": case["suggested_caption"],
        "hashtags": hashtags,
        "diff_from_ref": diff,
        "metrics_vs_ref": metrics,
        "deterministic_issues": issues,
        "conversation_id": runner.conversation_id,
        "tokens": usage,
    }


async def run_all(scope):
    batches = [cases[i : i + BATCH_SIZE] for i in range(0, len(cases), BATCH_SIZE)]
    all_results = []
    for idx, batch in enumerate(batches, start=1):
        phase(f"Batch {idx}/{len(batches)} ({len(batch)} photos)")
        batch_results = await parallel(batch, eval_single_case)
        all_results.extend(batch_results)
        log(f"Completed batch {idx}/{len(batches)} | total tokens so far: {tokens_used(scope)['total_tokens']}")
    return all_results


results = await with_budget(
    run_all,
    max_tokens=3_000_000,
    max_agents=len(cases) + 2,
    max_seconds=900,
)

OUT_DIR.mkdir(parents=True, exist_ok=True)
json_path = OUT_DIR / f"run_{RUN_NAME}.json"
md_path = OUT_DIR / f"review_{RUN_NAME}.md"

counts = [len(r["hashtags"]) for r in results]
scored = [r["metrics_vs_ref"] for r in results if r["metrics_vs_ref"] is not None]
agg_metrics = None
if scored:
    agg_metrics = {
        "reference": compare_label,
        "avg_precision": round(sum(m["precision"] for m in scored) / len(scored), 4),
        "avg_recall": round(sum(m["recall"] for m in scored) / len(scored), 4),
        "avg_f1": round(sum(m["f1"] for m in scored) / len(scored), 4),
        "avg_jaccard": round(sum(m["jaccard"] for m in scored) / len(scored), 4),
    }

summary = {
    "run_name": RUN_NAME,
    "compared_against": compare_label if scored else None,
    "skill_path": str(SKILL_PATH),
    "dataset_path": str(DATASET_PATH),
    "model": MODEL,
    "max_hashtags": MAX_HASHTAGS,
    "total_cases": len(results),
    "cases_with_deterministic_issues": sum(1 for r in results if r["deterministic_issues"]),
    "avg_hashtags": round(sum(counts) / max(len(counts), 1), 2),
    "min_hashtags": min(counts) if counts else 0,
    "max_observed_hashtags": max(counts) if counts else 0,
    "aggregate_metrics": agg_metrics,
    "total_tokens": tokens_used(),
    "results": results,
}
json_path.write_text(json.dumps(summary, indent=2, ensure_ascii=False), encoding="utf-8")

# Render human-friendly review sheet grouped by folder
lines = [
    f"# Instagram Hashtags Eval Review (`{RUN_NAME}`)",
    "",
    f"- **Skill**: `{SKILL_PATH}`",
    f"- **Model**: `{MODEL}` | **Photos**: {len(results)} | **Avg Hashtags/Photo**: {summary['avg_hashtags']} (min {summary['min_hashtags']}, max {summary['max_observed_hashtags']}/{MAX_HASHTAGS}) | **Deterministic Issues**: {summary['cases_with_deterministic_issues']}",
]
if agg_metrics:
    lines.append(
        f"- **Score vs `{compare_label}`**: Precision **{agg_metrics['avg_precision']:.3f}** | "
        f"Recall **{agg_metrics['avg_recall']:.3f}** | F1 **{agg_metrics['avg_f1']:.3f}** | "
        f"Jaccard **{agg_metrics['avg_jaccard']:.3f}**"
    )
lines.append("")

by_folder: dict[str, list[dict]] = {}
for r in results:
    key = f"{r['source']}/{r['date']}"
    by_folder.setdefault(key, []).append(r)

photo_num = 0
for folder_key, items in by_folder.items():
    lines.append(f"## {folder_key}")
    lines.append("")
    for r in items:
        photo_num += 1
        lines.append(f"### {photo_num}. `{r['photo_filename']}`")
        lines.append(f"- **Location**: {r['location']}")
        lines.append(f"- **Caption**: {r['suggested_caption']}")
        lines.append(f"- **Proposed Hashtags ({len(r['hashtags'])})**: `{' '.join(r['hashtags'])}`")
        if r["diff_from_ref"] is not None:
            added = r["diff_from_ref"]["added"]
            removed = r["diff_from_ref"]["removed"]
            add_str = " ".join(added) if added else "(none)"
            rem_str = " ".join(removed) if removed else "(none)"
            m = r["metrics_vs_ref"]
            lines.append(
                f"- **Diff vs `{compare_label}`** (F1={m['f1']:.2f}, J={m['jaccard']:.2f}): "
                f"**+** `{add_str}` | **-** `{rem_str}`"
            )
        if r["deterministic_issues"]:
            lines.append(f"- **Deterministic Issues**: `{', '.join(r['deterministic_issues'])}`")
        lines.append("")

md_path.write_text("\n".join(lines), encoding="utf-8")

log(f"Saved JSON: {json_path}")
log(f"Saved Review MD: {md_path}")
log(
    f"Avg hashtags/photo: {summary['avg_hashtags']} (max {summary['max_observed_hashtags']}/{MAX_HASHTAGS}) | "
    f"Deterministic issues: {summary['cases_with_deterministic_issues']}"
)
if agg_metrics:
    log(
        f"Score vs {compare_label}: P={agg_metrics['avg_precision']:.3f} R={agg_metrics['avg_recall']:.3f} "
        f"F1={agg_metrics['avg_f1']:.3f} Jaccard={agg_metrics['avg_jaccard']:.3f}"
    )
