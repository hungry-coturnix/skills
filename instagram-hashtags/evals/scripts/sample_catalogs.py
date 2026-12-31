"""Sample random catalog.md folders across HikingBlogPost and PCTBlogPost and random photos from each."""

from __future__ import annotations

import argparse
import json
import pathlib
import random
import re


ROOTS = [
    pathlib.Path(r"C:\Users\Tilman\Antigravity\HikingBlogPost"),
    pathlib.Path(r"C:\Users\Tilman\Antigravity\PCTBlogPost"),
]

PHOTO_HEADER_RE = re.compile(r"^##+\s+Photo(?:\s+\d+)?:\s*`?([^`\r\n]+?)`?\s*$", re.MULTILINE)
DEFAULT_OUT = pathlib.Path(__file__).resolve().parents[1] / "dataset" / "cases.json"


def parse_catalog(catalog_path: pathlib.Path) -> list[dict]:
    text = catalog_path.read_text(encoding="utf-8")
    matches = list(PHOTO_HEADER_RE.finditer(text))
    entries: list[dict] = []
    for idx, m in enumerate(matches):
        start = m.start()
        end = matches[idx + 1].start() if idx + 1 < len(matches) else len(text)
        chunk = text[start:end].strip()
        chunk = re.sub(r"\n+---\s*$", "", chunk).strip()
        filename = m.group(1).strip()
        entries.append(
            {
                "photo_filename": filename,
                "photo_analysis": chunk,
            }
        )
    return entries


def discover_catalogs(min_photos: int = 5) -> list[dict]:
    catalogs = []
    for root in ROOTS:
        if not root.exists():
            continue
        for cat in sorted(root.glob("*/catalog.md")):
            entries = parse_catalog(cat)
            if len(entries) >= min_photos:
                catalogs.append(
                    {
                        "source": root.name,
                        "date": cat.parent.name,
                        "catalog_relpath": f"{root.name}/{cat.parent.name}/catalog.md",
                        "entries": entries,
                    }
                )
    return catalogs


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--seed", type=int, default=42)
    parser.add_argument("--num-folders", type=int, default=6)
    parser.add_argument("--photos-per-folder", type=int, default=5)
    parser.add_argument("--out", type=pathlib.Path, default=DEFAULT_OUT)
    args = parser.parse_args()

    rng = random.Random(args.seed)
    catalogs = discover_catalogs(min_photos=args.photos_per_folder)
    selected_folders = rng.sample(catalogs, k=min(args.num_folders, len(catalogs)))
    selected_folders.sort(key=lambda c: (c["source"], c["date"]))

    cases = []
    for folder in selected_folders:
        picked = rng.sample(folder["entries"], k=args.photos_per_folder)
        for entry in picked:
            case_id = f"{folder['source']}_{folder['date']}_{pathlib.Path(entry['photo_filename']).stem}"
            loc_m = re.search(r"-\s+\*\*Location\*\*:\s*(.+)", entry["photo_analysis"])
            cap_m = re.search(r"###\s+Suggested Caption\s*\n+(.+?)(?:\n\n|\n###|\Z)", entry["photo_analysis"], re.S)
            loc = loc_m.group(1).strip() if loc_m else ""
            cap = re.sub(r"\s+", " ", cap_m.group(1)).strip() if cap_m else ""
            cases.append(
                {
                    "id": case_id,
                    "source": folder["source"],
                    "date": folder["date"],
                    "catalog_relpath": folder["catalog_relpath"],
                    "photo_filename": entry["photo_filename"],
                    "location": loc,
                    "suggested_caption": cap,
                    "photo_analysis": entry["photo_analysis"],
                    "baseline_hashtags": [],
                    "must_include": [],
                    "must_exclude": [],
                    "notes": "",
                }
            )

    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps({"seed": args.seed, "cases": cases}, indent=2, ensure_ascii=False), encoding="utf-8")
    print(f"Wrote {len(cases)} cases to {args.out}")


if __name__ == "__main__":
    main()
