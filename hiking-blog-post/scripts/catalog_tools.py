#!/usr/bin/env python3
r"""
Catalog Management & Validation CLI (`catalog_tools.py`) for the `hiking-blog-post` skill.

Provides four subcommands:
  1. `upsert <catalog_md_path> <entry_md_path>`:
     Reads a per-photo markdown analysis staging file (`<workspace>/scratch/<photo_stem>_entry.md`),
     validates and normalizes its `### Photo: \`<filename>\`` header and section dividers, and
     idempotently inserts or updates the matching entry in `<date>/catalog.md` in chronological
     photo order without loading `catalog.md` into the LLM context window.

  2. `placements <date_dir> [--json] [--full] [--out-file <path>] [--offset <int>] [--limit <int>]`:
     Parses `<date_dir>/catalog.md` and outputs a compact one-line-per-photo summary of
     `Date & Time`, `Elevation`, `Location`, `Features`, `Suggested Draft Placement`, and
     verbatim `Suggested Caption` for Phase 4 synthesis:
     `[idx] <photo_name> (<time_short>, <elev_short>) | Location: <location> | Features: <features> | Placement: <placement> | Caption: <caption>`

  3. `status <date_dir>`:
     Reports lightweight cataloging progress (`cataloged_photos`, `last_cataloged_photo`,
     `uncataloged_photos`) for post-compaction state recovery in Phase 3 without inspecting
     `transcript.jsonl` or running full Phase 4 `validate`.

  4. `validate <date_dir>`:
     Scans `<date_dir>/photos/` for `.jpg`/`.jpeg` files, parses `<date_dir>/catalog.md` for
     `### Photo: \`<filename>\`` entries, and parses `<date_dir>/post.md` for
     `[PHOTO: <filename>][CAPTION: ...]` placeholders. Reports a compact JSON summary covering
     photo counts, uncataloged/unplaced photos, duplicate entries, and formatting issues
     (forbidden em-dashes `—`, leaked degree symbols `°` in public descriptions/captions,
     non-canonical metadata bullets, or missing dual units / caption GPS coordinates).
"""

import argparse
import json
import os
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

if hasattr(sys.stdout, "reconfigure"):
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
if hasattr(sys.stderr, "reconfigure"):
    sys.stderr.reconfigure(encoding="utf-8", errors="replace")

CANONICAL_METADATA_BULLETS = [
    "Date & Time Taken",
    "GPS Coordinates",
    "Elevation",
    "Location",
]

PHOTO_HEADER_RE = re.compile(
    r"^(#{2,4})\s*(?:Photo(?:\s+\d+)?\s*:\s*`?([^`\n\r]+?)`?|(?:\[?\d+\]?\.?)\s*`?([^`\n\r]+?\.(?:jpg|jpeg|png))`?)\s*$",
    re.MULTILINE | re.IGNORECASE,
)

DMS_COORD_RE = re.compile(
    r"\d+\s*°\s*\d+\s*['’′]\s*(?:\d+(?:\.\d+)?\s*[\"”″]?\s*)?[NSEWnsew]?"
)
TEMP_DEG_RE = re.compile(r"[-+]?\d+(?:\.\d+)?\s*°\s*[FCfc]\b")

# Allow optional first-half imperial range ("9,500 ft to 11,500 ft / ..."),
# optional "~", optional decimals ("300 ft / 91.4 m"), and "–", "-", "to", "and" range connectors
SINGLE_FT_RE = re.compile(
    r"\b(\d{1,2},\d{3}|\d{3,5})\s*ft\b"
    r"(?!\s*(?:[–-]|to|and)\s*~?\s*[+-]?\s*[\d,]+\s*ft\b)"
    r"(?!\s*/\s*~?\s*[+-]?\s*[\d,]+(?:\.\d+)?(?:\s*(?:[–-]|to|and)\s*~?\s*[+-]?\s*[\d,]+(?:\.\d+)?)?\s*m\b)"
)

_MEAS_UNITS = (
    r"(?:ft|m|mi|km|in|cm|mm|miles|feet|meters|millimeters|"
    r"deg|degrees|s|sec|seconds|ms|min|minutes|hr|hrs|hours|"
    r"acres|acre|ha|hectares|°F|°C)"
)
BACKTICK_MEASUREMENT_RE = re.compile(
    rf"`((?:Peak\s+)?[~<>+-]?\s*\d[\d,./]*(?:\s*(?:[–-]|to|and)\s*[~<>+-]?\s*\d[\d,./]*)*\s*{_MEAS_UNITS}\b"
    rf"(?:\s*(?:/|to|and|[–-])\s*[~<>+-]?\s*\d[\d,./]*(?:\s*(?:[–-]|to|and)\s*[~<>+-]?\s*\d[\d,./]*)*\s*{_MEAS_UNITS}\b)*)`"
)
PARTIAL_BACKTICK_MEASUREMENT_RE = re.compile(
    rf"`([~<>+-]?\s*\d[\d,./]*(?:\s*(?:[–-]|to|and)\s*[~<>+-]?\s*\d[\d,./]*)*)`(?=\s*{_MEAS_UNITS}\b)"
)
INTERNAL_FOV_FLAG_PAREN_RE = re.compile(
    r"\s*\(\s*`?in_fov\s*:\s*(?:true|false)`?\s*\)",
    re.IGNORECASE,
)
INTERNAL_FOV_FLAG_INLINE_RE = re.compile(
    r"`?\bin_fov\s*:\s*(true|false)\b`?",
    re.IGNORECASE,
)
INTERNAL_FOV_KEY_VAL_RE = re.compile(
    r"(?:`(?:center_azimuth_deg|bearing_deg|azimuth_deg|left_edge_deg|right_edge_deg|target_vertical_angle_deg|clearance_deg)\s*[:=≈]\s*([~<>+-]?\s*\d+(?:\.\d+)?)\s*(?:deg|degrees|°)?`(?:\s*(?:deg|degrees|°))?|"
    r"\b(?:center_azimuth_deg|bearing_deg|azimuth_deg|left_edge_deg|right_edge_deg|target_vertical_angle_deg|clearance_deg)`?\s*[:=≈]\s*`?([~<>+-]?\s*\d+(?:\.\d+)?)\s*(?:deg|degrees|°)?`?(?:\s*(?:deg|degrees|°))?)",
    re.IGNORECASE,
)
INTERNAL_LOS_KV_RE = re.compile(
    r"`?\b(?:line_of_sight|visibility_class)\s*[:=]\s*\"?`?(VISIBLE|OCCLUDED|CLEARLY_VISIBLE|GRAZING_TIP_ONLY|CENTROID_OCCLUDED_BY_RIM_OR_FORESHORTENING)\"?`?",
    re.IGNORECASE,
)
INTERNAL_ENUM_TOKEN_RE = re.compile(
    r"`?\b(GRAZING_TIP_ONLY|POINT_SUMMIT|EXTENDED_LANDFORM_CENTROID|CENTROID_OCCLUDED_BY_RIM_OR_FORESHORTENING)\b`?"
)

LEAKED_IMAGE_COORD_RE = re.compile(
    r"\b(?:projected_x_fraction|observed_x_fraction|x_fraction|expected_x_px|projected_x_px|"
    r"in_fov|line_of_sight|visibility_class|clearance_deg|center_azimuth_deg|left_edge_deg|right_edge_deg|"
    r"GRAZING_TIP_ONLY|POINT_SUMMIT|EXTENDED_LANDFORM_CENTROID)\b"
    r"|\b[xy]\s*[=≈]\s*[-+]?[01]\.\d+\b"
)

MULTI_ELEV_HEADER_RE = re.compile(
    r"(?m)^\s*-\s+\*\*[^*\n]*(?<![\d,])\d[\d,]*(?:\.\d+)?\s*ft\s*/\s*~?\s*\d[\d,]*(?:\.\d+)?\s*m\b[^*\n]*(?<![\d,])\d[\d,]*(?:\.\d+)?\s*ft\s*/\s*~?\s*\d[\d,]*(?:\.\d+)?\s*m\b[^*\n]*\*\*\s*:"
)

_DUAL_ELEV_SPAN_RE = re.compile(
    r"(?<![\d,])\d[\d,]*(?:\.\d+)?\s*ft\s*/\s*~?\s*\d[\d,]*(?:\.\d+)?\s*m\b"
)
_PAREN_DUAL_ELEV_RE = re.compile(
    r"\s*\(\s*(?:~?\s*(?<![\d,])\d[\d,]*(?:\.\d+)?\s*ft\s*/\s*~?\s*\d[\d,]*(?:\.\d+)?\s*m)\s*\)"
)

CAPTION_TRAILING_PERIOD_DMS_RE = re.compile(
    r"([^\s.])\s+(\(\d+\s*°\s*\d+\s*['’′]\s*[\d.]+\s*[\"”″]?\s*[NSns]\s+\d+\s*°\s*\d+\s*['’′]\s*[\d.]+\s*[\"”″]?\s*[EWew]\))\.(?=\s*$)",
    re.MULTILINE,
)

CAPTION_DUP_PERIOD_DMS_RE = re.compile(
    r"(\.\s+\(\d+\s*°\s*\d+\s*['’′]\s*[\d.]+\s*[\"”″]?\s*[NSns]\s+\d+\s*°\s*\d+\s*['’′]\s*[\d.]+\s*[\"”″]?\s*[EWew]\))\.(?=\s*$)",
    re.MULTILINE,
)


def natural_photo_key(filename: str) -> List[Tuple[int, Any]]:
    """
    Produces a type-safe natural sort key for photo filenames so that e.g.
    `281A6049.jpg` < `281A6142-Pano.jpg` < `281A6158.jpg`.
    """
    stem = Path(filename).stem
    tokens = re.split(r"(\d+)", stem)
    key: List[Tuple[int, Any]] = []
    for tok in tokens:
        if not tok:
            continue
        if tok.isdigit():
            key.append((0, int(tok)))
        else:
            key.append((1, tok.lower()))
    key.append((1, filename.lower()))
    return key


def strip_outer_fences_and_dividers(raw_text: str) -> str:
    """
    Removes optional outer ```markdown ... ``` code fences and leading/trailing
    `---` horizontal rule lines from a single photo catalog entry.
    """
    text = raw_text.strip()
    fence_match = re.match(
        r"^```(?:markdown|md)?\s*\r?\n(.*?)\r?\n```\s*$",
        text,
        re.DOTALL | re.IGNORECASE,
    )
    if fence_match:
        text = fence_match.group(1).strip()

    lines = text.splitlines()
    while lines and re.match(r"^\s*(?:---+|\*\*\*+)\s*$", lines[0]):
        lines.pop(0)
    while lines and re.match(r"^\s*(?:---+|\*\*\*+)\s*$", lines[-1]):
        lines.pop()

    return "\n".join(lines).strip()


def _normalize_multi_elev_headers(full_entry: str) -> str:
    """
    Ensures each bold feature header `- **...**:` under `### Identified Natural Features`
    contains at most one dual-unit elevation by keeping the first dual-unit elevation in
    the bold header and stripping subsequent parenthetical or inline secondary dual-unit
    elevations (re-inserting any stripped `(X,XXX ft / Y,YYY m)` after the first matching
    landmark name in the sub-bullets below if that elevation does not already appear).
    """
    lines = full_entry.splitlines()
    in_nat_features = False
    i = 0
    while i < len(lines):
        line = lines[i]
        if re.match(r"^###\s+", line):
            in_nat_features = "identified natural features" in line.lower()
            i += 1
            continue
        if in_nat_features and MULTI_ELEV_HEADER_RE.match(line):
            m_hdr = re.match(r"^(\s*-\s+\*\*)([^*]+?)(\*\*\s*:.*)$", line)
            if m_hdr:
                prefix, inner, suffix = m_hdr.group(1), m_hdr.group(2), m_hdr.group(3)
                elev_matches = list(_DUAL_ELEV_SPAN_RE.finditer(inner))
                if len(elev_matches) >= 2:
                    # Collect sub-bullet lines belonging to this feature block
                    j = i + 1
                    while j < len(lines) and not re.match(r"^(?:###\s+|\s*-\s+\*\*)", lines[j]):
                        j += 1
                    sub_block = "\n".join(lines[i + 1 : j])

                    # Strip 2nd+ dual-unit elevations from inner header text
                    first_end = elev_matches[0].end()
                    head_part = inner[:first_end]
                    tail_part = inner[first_end:]
                    # Find any LandmarkName (X,XXX ft / Y,YYY m) in tail_part to preserve in sub_block if missing
                    for m_extra in re.finditer(
                        r"([A-Z][A-Za-z0-9'’\s.-]{1,40}?)\s*(?:\(\s*)?(~?\s*(?<![\d,])\d[\d,]*(?:\.\d+)?\s*ft\s*/\s*~?\s*\d[\d,]*(?:\.\d+)?\s*m)(?:\s*\))?",
                        tail_part,
                    ):
                        lm_name = m_extra.group(1).strip(" ,;–—&-")
                        lm_elev = m_extra.group(2).strip()
                        if lm_elev not in sub_block and lm_name and lm_name in sub_block:
                            sub_block = re.sub(
                                rf"\b({re.escape(lm_name)})\b(?!\s*\()",
                                rf"\1 ({lm_elev})",
                                sub_block,
                                count=1,
                            )
                    cleaned_tail = _PAREN_DUAL_ELEV_RE.sub("", tail_part)
                    if _DUAL_ELEV_SPAN_RE.search(cleaned_tail):
                        cleaned_tail = re.sub(
                            r"\s*(?:[–—-]|to|;|,)\s*(?:[^(),;–—&-]*?\s+)?~?\s*(?<![\d,])\d[\d,]*(?:\.\d+)?\s*ft\s*/\s*~?\s*\d[\d,]*(?:\.\d+)?\s*m\b",
                            "",
                            cleaned_tail,
                        )
                        cleaned_tail = re.sub(
                            r"\s*~?\s*(?<![\d,])\d[\d,]*(?:\.\d+)?\s*ft\s*/\s*~?\s*\d[\d,]*(?:\.\d+)?\s*m\b",
                            "",
                            cleaned_tail,
                        )
                        cleaned_tail = re.sub(r"\(\s*\)", "", cleaned_tail)
                    cleaned_tail = re.sub(r"\s{2,}", " ", cleaned_tail)
                    cleaned_tail = re.sub(r"\s+([),;:])", r"\1", cleaned_tail)
                    cleaned_tail = cleaned_tail.rstrip(" ,;–—&-")
                    lines[i] = f"{prefix}{head_part}{cleaned_tail}{suffix}"
                    if j > i + 1:
                        lines[i + 1 : j] = sub_block.splitlines()
        i += 1
    return "\n".join(lines)


def normalize_entry_block(raw_text: str) -> Tuple[str, str]:
    r"""
    Validates that `raw_text` contains a `### Photo: <filename>` header, strips any
    conversational text preceding the header, normalizes the header line to
    `### Photo: \`<filename>\``, and returns `(filename, normalized_entry_text)`.
    """
    cleaned = strip_outer_fences_and_dividers(raw_text)
    match = PHOTO_HEADER_RE.search(cleaned)
    if not match:
        raise ValueError(
            "Entry file does not contain a valid '### Photo: `<filename>`' header."
        )

    raw_filename = (match.group(2) or match.group(3) or "").strip()
    filename = os.path.basename(raw_filename)
    if not filename:
        raise ValueError(f"Could not parse photo filename from header: {match.group(0)!r}")

    body_after_header = cleaned[match.end():]
    normalized_header = f"### Photo: `{filename}`"
    full_entry = strip_outer_fences_and_dividers(normalized_header + body_after_header)

    # Auto-normalize forbidden em-dashes, measurement backticks, malformed bold spacing,
    # missing space after nested bullet hyphens, trailing periods after DMS GPS coordinates,
    # and multi-elevation bold feature headers
    full_entry = re.sub(r"[ \t]*—[ \t]*", " – ", full_entry)
    full_entry = BACKTICK_MEASUREMENT_RE.sub(r"\1", full_entry)
    full_entry = PARTIAL_BACKTICK_MEASUREMENT_RE.sub(r"\1", full_entry)
    full_entry = INTERNAL_FOV_FLAG_PAREN_RE.sub("", full_entry)
    full_entry = INTERNAL_FOV_FLAG_INLINE_RE.sub(
        lambda m: "in frame" if m.group(1).lower() == "true" else "out of frame",
        full_entry,
    )
    full_entry = INTERNAL_FOV_KEY_VAL_RE.sub(
        lambda m: f"{(m.group(1) or m.group(2)).strip()} deg",
        full_entry,
    )
    full_entry = INTERNAL_LOS_KV_RE.sub(
        lambda m: m.group(1).lower().replace("_", " "),
        full_entry,
    )
    full_entry = INTERNAL_ENUM_TOKEN_RE.sub(
        lambda m: m.group(1).lower().replace("_", " "),
        full_entry,
    )
    full_entry = re.sub(r"(?<=\s)\*\*[ \t]+([^\n*]+?)\*\*", r"**\1**", full_entry)
    full_entry = re.sub(r"(?m)^([ \t]*)-(?=\*\*|[A-Za-z~\"'])", r"\1- ", full_entry)
    full_entry = CAPTION_TRAILING_PERIOD_DMS_RE.sub(r"\1. \2", full_entry)
    full_entry = CAPTION_DUP_PERIOD_DMS_RE.sub(r"\1", full_entry)
    full_entry = _normalize_multi_elev_headers(full_entry)

    return filename, full_entry


def parse_catalog_file(catalog_path: Path) -> Tuple[str, List[Tuple[str, str, str]]]:
    """
    Parses an existing `catalog.md` into:
      - `preamble`: markdown header before the first photo section (default `# Photo Catalog`)
      - `entries`: list of `(filename, normalized_entry_text, raw_header_line)`
    """
    if not catalog_path.exists():
        return "# Photo Catalog", []

    content = catalog_path.read_text(encoding="utf-8", errors="replace")
    if not content.strip():
        return "# Photo Catalog", []

    matches = list(PHOTO_HEADER_RE.finditer(content))
    if not matches:
        preamble = strip_outer_fences_and_dividers(content) or "# Photo Catalog"
        return preamble, []

    preamble_raw = content[: matches[0].start()]
    preamble = strip_outer_fences_and_dividers(preamble_raw) or "# Photo Catalog"

    entries: List[Tuple[str, str, str]] = []
    for i, m in enumerate(matches):
        start = m.start()
        end = matches[i + 1].start() if (i + 1) < len(matches) else len(content)
        raw_chunk = content[start:end]
        raw_header_line = m.group(0).strip()
        fn, norm_chunk = normalize_entry_block(raw_chunk)
        entries.append((fn, norm_chunk, raw_header_line))

    return preamble, entries


def find_leaked_degree_symbols(text: str) -> List[str]:
    """
    Detects degree symbols (`°`) that are NOT part of DMS GPS coordinates
    (e.g. `36°13'31.95" N`) and NOT part of temperature values (`45°F / 7°C`).
    Returns a list of short context snippets around any leaked `°`.
    """
    if "°" not in text:
        return []
    scrubbed = DMS_COORD_RE.sub("<DMS>", text)
    scrubbed = TEMP_DEG_RE.sub("<TEMP>", scrubbed)
    if "°" not in scrubbed:
        return []
    snippets = []
    for m in re.finditer(r".{0,30}°.{0,30}", scrubbed):
        snippet = re.sub(r"\s+", " ", m.group(0)).strip()
        snippets.append(snippet)
    return snippets


def inspect_entry_formatting(filename: str, entry_text: str, raw_header_line: Optional[str] = None) -> List[Dict[str, str]]:
    r"""
    Checks a single catalog entry for:
      - Non-canonical `### Photo: \`<filename>\`` header
      - Forbidden em-dashes (`—`)
      - Extra or missing metadata bullets beyond the 4 canonical bullets
      - Single-unit `ft` elevations missing `/ YYY m` across the `- **Elevation**:`
        metadata bullet, `### Identified Natural Features`, `### Identified Fauna & Flora`,
        and `### Suggested Caption` (excluding `### Suggested Draft Placement`)
      - Leaked degree symbols (`°`) in `Identified Natural Features`, `Identified Fauna & Flora`,
        or `Suggested Caption`
      - Missing trailing GPS coordinates in `Suggested Caption`
    """
    issues: List[Dict[str, str]] = []
    expected_header = f"### Photo: `{filename}`"
    if raw_header_line is not None and raw_header_line.strip() != expected_header:
        issues.append({
            "source": f"catalog.md ({filename})",
            "type": "non_canonical_photo_header",
            "detail": f"Header is '{raw_header_line.strip()}', expected '{expected_header}'.",
        })

    if "—" in entry_text:
        issues.append({
            "source": f"catalog.md ({filename})",
            "type": "forbidden_em_dash",
            "detail": "Contains forbidden em-dash ('—'); use spaced en-dash (' – ') instead.",
        })

    # Split entry into subsections by `### `
    parts = re.split(r"(?m)^###\s+", entry_text)
    # parts[0] is empty (before `### Photo:`), parts[1] is `Photo: ...` metadata block
    if len(parts) >= 2:
        meta_block = parts[1]
        bullet_labels = re.findall(r"(?m)^\s*-\s*\*\*([^*]+?)\*\*\s*:", meta_block)
        extra_bullets = [b for b in bullet_labels if b not in CANONICAL_METADATA_BULLETS]
        missing_bullets = [b for b in CANONICAL_METADATA_BULLETS if b not in bullet_labels]
        if extra_bullets:
            issues.append({
                "source": f"catalog.md ({filename})",
                "type": "extra_metadata_bullets",
                "detail": (
                    f"Found non-standard metadata bullet(s) {extra_bullets}. "
                    f"Only the 4 canonical bullets {CANONICAL_METADATA_BULLETS} are permitted."
                ),
            })
        if missing_bullets:
            issues.append({
                "source": f"catalog.md ({filename})",
                "type": "missing_metadata_bullets",
                "detail": f"Missing required metadata bullet(s): {missing_bullets}.",
            })

        # Enforce dual-unit elevation check on the `- **Elevation**:` metadata bullet
        for m_elev in re.finditer(r"(?m)^\s*-\s*\*\*Elevation\*\*\s*:(.*)$", meta_block):
            elev_val = m_elev.group(1)
            for m_ft in SINGLE_FT_RE.finditer(elev_val):
                snippet = re.sub(
                    r"\s+",
                    " ",
                    elev_val[max(0, m_ft.start() - 20): min(len(elev_val), m_ft.end() + 25)],
                ).strip()
                issues.append({
                    "source": f"catalog.md ({filename} -> Elevation)",
                    "type": "missing_dual_elevation_units",
                    "detail": f"Elevation in feet missing '/ YYY m' conversion near: '{snippet}'",
                })

        bt_meta = [m.group(0) for m in BACKTICK_MEASUREMENT_RE.finditer(meta_block)]
        if bt_meta:
            issues.append({
                "source": f"catalog.md ({filename} -> Metadata)",
                "type": "code_backtick_measurement",
                "detail": f"Code backticks around measurement(s) are forbidden; use plain text: {bt_meta}",
            })
        coord_meta = [m.group(0) for m in LEAKED_IMAGE_COORD_RE.finditer(meta_block)]
        if coord_meta:
            issues.append({
                "source": f"catalog.md ({filename} -> Metadata)",
                "type": "leaked_image_coordinate",
                "detail": f"Leaked internal image coordinate in Metadata: {coord_meta}",
            })

    for part in parts[2:]:
        lines = part.splitlines()
        if not lines:
            continue
        sec_title = lines[0].strip()
        sec_body = "\n".join(lines[1:]).strip("\r\n")
        sec_lower = sec_title.lower()

        is_draft_placement = "suggested draft placement" in sec_lower
        is_checked_section = not is_draft_placement and (
            "identified natural features" in sec_lower
            or "identified fauna" in sec_lower
            or "suggested caption" in sec_lower
        )

        bt_matches = [m.group(0) for m in BACKTICK_MEASUREMENT_RE.finditer(sec_body)]
        if bt_matches:
            issues.append({
                "source": f"catalog.md ({filename} -> {sec_title})",
                "type": "code_backtick_measurement",
                "detail": f"Code backticks around measurement(s) are forbidden; use plain text: {bt_matches}",
            })

        coord_matches = [m.group(0) for m in LEAKED_IMAGE_COORD_RE.finditer(sec_body)]
        if coord_matches:
            issues.append({
                "source": f"catalog.md ({filename} -> {sec_title})",
                "type": "leaked_image_coordinate",
                "detail": f"Leaked internal image coordinate in '{sec_title}': {coord_matches}",
            })

        if "identified natural features" in sec_lower:
            multi_elev_matches = [m.group(0).strip() for m in MULTI_ELEV_HEADER_RE.finditer(sec_body)]
            if multi_elev_matches:
                issues.append({
                    "source": f"catalog.md ({filename} -> {sec_title})",
                    "type": "multiple_elevations_in_feature_header",
                    "detail": (
                        "Bold feature header contains multiple dual-unit elevations "
                        f"(keep only one elevation in the bold header and move secondary benchmarks into prose): {multi_elev_matches}"
                    ),
                })

        if is_checked_section:
            for m_ft in SINGLE_FT_RE.finditer(sec_body):
                snippet = re.sub(
                    r"\s+",
                    " ",
                    sec_body[max(0, m_ft.start() - 20): min(len(sec_body), m_ft.end() + 25)],
                ).strip()
                issues.append({
                    "source": f"catalog.md ({filename} -> {sec_title})",
                    "type": "missing_dual_elevation_units",
                    "detail": f"Elevation in feet missing '/ YYY m' conversion near: '{snippet}'",
                })

        if "identified natural features" in sec_lower or "identified fauna" in sec_lower or "suggested caption" in sec_lower:
            leaked = find_leaked_degree_symbols(sec_body)
            if leaked:
                issues.append({
                    "source": f"catalog.md ({filename} -> {sec_title})",
                    "type": "leaked_degree_symbol",
                    "detail": (
                        f"Leaked degree symbol (°) in '{sec_title}' "
                        f"(use cardinal directions and distances only): {leaked}"
                    ),
                })

        if "suggested caption" in sec_lower and sec_body:
            if not re.search(r"\([^()]*\d+\s*°\s*\d+\s*['’′][^()]*\)\s*\.?\s*$", sec_body):
                issues.append({
                    "source": f"catalog.md ({filename} -> Suggested Caption)",
                    "type": "missing_caption_gps_coords",
                    "detail": "Suggested Caption does not end with DMS GPS coordinates in parentheses.",
                })

    return issues


validate_entry_block = inspect_entry_formatting

_NEGATED_DISCREPANCY_RE = re.compile(
    r"\b(?:no|zero|without|none)\b[^.!?\n]{0,85}?\bdiscrepanc\w*|\bconsistent\s+with\b|\bmatch(?:es)?\b[^.!?\n]{0,50}?\bwithout\s+discrepanc\w*",
    re.IGNORECASE,
)
_DISCREPANCY_SIGNAL_RE = re.compile(
    r"\b(?:discrepanc\w*|reconcil\w*|mismatch\w*|inaccura\w*|erroneous\w*|incorrect\w*|clarif(?:y|ication)\w*|"
    r"off\s+by\s+>?\s*[\d,]+|should\s+be\s+corrected|exceed(?:s|ing)?\s+the\s+[<>]?\s*[\d,]+\s*ft|"
    r"(?:higher|lower)\s+than\s+the\s+(?:official|authoritative|USGS|3DEP)|hallucinat\w*|wrong\b|error\b)\b|"
    r"\bonly\s+(?:its|the)\s+(?:[^.]{0,45}?\s+)?(?:shoulder|flank|spur|ridge|slope|rim)\s+(?:enters|is\s+visible|appears)\b|"
    r"\b(?:true\s+summit|summit\s+proper)\b[^.]{0,80}?\b(?:lies\s+(?:just\s+)?outside|is\s+(?:outside|out\s+of\s+frame|occluded|foreshortened))\b|"
    r"\b(?:lies\s+(?:just\s+)?outside|is\s+outside)\s+the\s+(?:left|right|camera|photo)?\s*(?:frame|fov|field\s+of\s+view)\b|"
    r"\bpost\.md`?(?:\s*\([^)]*\))?\s*(?:states|mentions|remarks|notes|describes)\b[^.]{0,180}?\b(?:outside\s+the\s+(?:left|right|camera)?\s*(?:frame|fov|field\s+of\s+view)|out\s+of\s+frame|in_fov\s*:\s*false|occluded|foreshortened|partially\s+screened)\b",
    re.IGNORECASE,
)
_NOTE_BLOCK_START_RE = re.compile(
    r"^\s*(?:[-*]\s+)?(?:\*+)?(?:"
    r"Geometric|Chronological|Placement\s+Rationale|Context\s*(?:&\s*Placement)?\s*Rationale|"
    r"Placement\s*&\s*Geometric|Draft\s+Alignment|Draft\s+Cross-Check|"
    r"Narrative\s*&\s*Geometric|Geometric\s*&\s*Narrative|Geometric\s*&\s*Landmark|"
    r"Why\s+It\s+Fits|Context\s*&|Chronological\s*&|"
    r"Alternative\s+Placement|Option\s+2|Secondary\s+Option|"
    r"Out-of-Frame|Line-of-Sight|Narrative\s+Cross-Check|Elevation\s+Verification|"
    r"Verification\s+Note|Note\s+for\s+`?post\.md`?\s+context"
    r")[^:\n]*?(?:\*+)?\s*:",
    re.IGNORECASE,
)
_INLINE_NOTE_TAIL_RE = re.compile(
    r"(?:\s+[-*]\s+\*\*|\s+\*\*)(?:"
    r"Geometric|Chronological|Placement\s+Rationale|Context\s*(?:&\s*Placement)?\s*Rationale|"
    r"Placement\s*&\s*Geometric|Draft\s+Alignment|Draft\s+Cross-Check|"
    r"Narrative\s*&\s*Geometric|Geometric\s*&\s*Narrative|Geometric\s*&\s*Landmark|"
    r"Why\s+It\s+Fits|Context\s*&|Chronological\s*&|"
    r"Alternative\s+Placement|Option\s+2|Secondary\s+Option|"
    r"Out-of-Frame|Line-of-Sight|Narrative\s+Cross-Check|Elevation\s+Verification"
    r")[^:*]*?\*\*\s*:.*$",
    re.IGNORECASE,
)
_UNBOLDED_NOTE_TAIL_RE = re.compile(
    r"\s+(?:Geometric\s+(?:cross-check\s+)?note(?:\s+for\s+draft\s+context)?|"
    r"Note\s+for\s+`?post\.md`?\s+context)\s*:.*$",
    re.IGNORECASE,
)
_PAREN_NOTE_RE = re.compile(
    r"\s*\*?\((?:Geometric\s+note|Note\s*:\s*All\s+peak|Note\s*:\s*(?:[^()]|\([^()]*\))*?\bare\s+still\s+topographically\s+occluded)(?:[^()]|\([^()]*\))*\)\*?",
    re.IGNORECASE,
)
_NO_DISCREPANCY_SENTENCE_RE = re.compile(
    r"\s*No\s+(?:geographic|geometric|elevation|narrative|draft)"
    r"(?:\s+(?:or|and)\s+(?:geographic|geometric|elevation|narrative|draft))*"
    r"\s+discrepancies\s+exist(?:`[^`]*`|[^.])*\.\s*",
    re.IGNORECASE,
)


def _has_discrepancy_flag(text: str) -> bool:
    body = re.sub(r"^\s*(?:[-*]\s+)?\*\*[^*]+?\*\*\s*:\s*", "", text)
    scrubbed = _NEGATED_DISCREPANCY_RE.sub(" ", body)
    return bool(_DISCREPANCY_SIGNAL_RE.search(scrubbed))


def _strip_note_label_prefix(text: str) -> str:
    return re.sub(
        r"^\s*(?:[-*]\s+)?(?:\*\*[^*]+?\*\*|[A-Za-z0-9\s&/`.-]+Note)\s*:\s*",
        "",
        text,
        flags=re.IGNORECASE,
    ).strip()


def _compact_placement_summary(sec_lines: List[str]) -> str:
    """
    Strips verbose non-discrepancy `- **Geometric & Chronological Note**:` bullets
    and redundant post-quote commentary from `Suggested Draft Placement` while
    preserving the placement target/quote (`<= 220 chars`) separately from any true
    Discrepancy / Reconciliation flag (`[DISCREPANCY: ...]` `<= 180 chars`).
    """
    blocks: List[Tuple[bool, List[str]]] = []
    for raw_line in sec_lines:
        stripped = raw_line.strip()
        if not stripped:
            continue
        is_subbullet = bool(re.match(r"^\s{2,}[-*]\s+", raw_line))
        is_note_start = bool(
            _NOTE_BLOCK_START_RE.match(stripped)
            or re.match(
                r"^\s*(?:[-*]\s+)?\*\*[^*]*?(?:Discrepancy|Reconciliation)[^*]*?\*\*\s*:",
                stripped,
                re.IGNORECASE,
            )
            or re.match(
                r"^\*?\((?:Geometric\s+note|Note\s*:|Elevation\s+note|Note\s+for\s+draft)",
                stripped,
                re.IGNORECASE,
            )
            or re.match(r"^(?:Taken|Captured)\s+(?:at\s+`?\d|~`?\d)", stripped)
        )
        is_top_bullet = bool(re.match(r"^\s{0,1}[-*]\s+", raw_line)) and not is_subbullet

        if is_subbullet and blocks and blocks[-1][0]:
            blocks[-1][1].append(stripped)
        elif is_note_start:
            blocks.append((True, [stripped]))
        elif is_top_bullet or not blocks or blocks[-1][0]:
            blocks.append((False, [stripped]))
        else:
            blocks[-1][1].append(stripped)

    target_parts: List[str] = []
    disc_parts: List[str] = []

    for is_note, blk_lines in blocks:
        blk_text = re.sub(r"\s+", " ", " ".join(blk_lines)).strip()
        blk_text = _NO_DISCREPANCY_SENTENCE_RE.sub(" ", blk_text).strip()
        if not blk_text:
            continue
        if is_note:
            if _has_discrepancy_flag(blk_text):
                disc_parts.append(_strip_note_label_prefix(blk_text))
            continue

        # Check inline note tails on non-note blocks
        for tail_re in (_INLINE_NOTE_TAIL_RE, _UNBOLDED_NOTE_TAIL_RE):
            m_tail = tail_re.search(blk_text)
            if m_tail:
                tail_str = m_tail.group(0).strip()
                if _has_discrepancy_flag(tail_str):
                    disc_parts.append(_strip_note_label_prefix(tail_str))
                blk_text = blk_text[: m_tail.start()].strip()

        for m_paren in list(_PAREN_NOTE_RE.finditer(blk_text)):
            paren_str = m_paren.group(0).strip()
            if _has_discrepancy_flag(paren_str):
                disc_parts.append(_strip_note_label_prefix(paren_str.strip("*() ")))
            blk_text = (blk_text[: m_paren.start()] + " " + blk_text[m_paren.end() :]).strip()

        # Strip trailing commentary sentences after the verbatim quote
        m_post_quote = re.search(
            r'([*"”\'`\)]\.?\s+)((?:Taken|Captured)\s+(?:at\s+`?\d|~`?\d|directly\s+on\b).*|'
            r'This\s+photo\s+(?:was\s+captured|directly\s+(?:illustrates|captures)|illustrates|captures)\b.*|'
            r'Note\s+that\s+\*\*.*)$',
            blk_text,
        )
        if m_post_quote:
            post_q_tail = m_post_quote.group(2).strip()
            if _has_discrepancy_flag(post_q_tail):
                disc_parts.append(_strip_note_label_prefix(post_q_tail))
            blk_text = blk_text[: m_post_quote.start(2)].strip()

        if blk_text:
            target_parts.append(blk_text)

    non_note_text = re.sub(r"\s+", " ", " ".join(target_parts)).strip()
    if not non_note_text:
        non_note_text = re.sub(r"\s+", " ", "\n".join(sec_lines)).strip()
        non_note_text = _NO_DISCREPANCY_SENTENCE_RE.sub(" ", non_note_text).strip()

    # Compact verbatim post.md quotes (> 90 chars) to first 45 + ... + last 35 chars
    def _shorten_quote(m: re.Match) -> str:
        open_q, body, close_q = m.group(1), m.group(2), m.group(3)
        if len(body) <= 90 or _has_discrepancy_flag(body):
            return m.group(0)
        return f"{open_q}{body[:45].rstrip()} ... {body[-35:].lstrip()}{close_q}"

    non_note_text = re.sub(
        r'(\*"|`"|“|")(.{91,}?)("\*|"`|”|")',
        _shorten_quote,
        non_note_text,
    )
    non_note_text = re.sub(r"\*\*", "", non_note_text)
    non_note_text = re.sub(
        r"^\s*(?:[-*]\s*)?(?:(?:Placement|Target\s+Section|Recommended\s+(?:Section|Placement)|Primary\s+(?:Section|Placement))\s*:\s*)?"
        r"(?:(?:Best\s+placed|Place|Insert)\s+(?:in|after|at|near)\s+)?"
        r"(?:the\s+(?:end|middle|start|beginning)\s+of\s+)?"
        r"(?:narrative\s+(?:prose\s+)?)?paragraph\s+(\d+)"
        r"(?:\s*(?:,|\()\s*lines?\s+(\d+(?:[–-]\d+)?)(?:\s+of\s+`?post\.md`?)?\s*\)?)?"
        r"(?:\s+of\s+`?post\.md`?)?"
        r"(?:\s*[:,]\s*(?:>\s*)?|\s+)",
        lambda m: f"P{m.group(1)} (L{m.group(2)}): " if m.group(2) else f"P{m.group(1)}: ",
        non_note_text,
        flags=re.IGNORECASE,
    )
    non_note_text = re.sub(
        r"^(P\d+(?:\s*\(L[\d–-]+\))?:\s*)(?:(?:Place|Insert)\s+)?(?:(?:immediately|directly|right)\s+)?(?:after|following|illustrating|at\s+the\s+(?:end|close|start)\s+of)\s+(?:[^:\"'“”`]{0,55}?[:]\s*|(?:the\s+(?:sentence|clause|line|passage|quote|paragraph|opening\s+sentence)\s*)?(?=[*\"'“”`]))",
        r"\1",
        non_note_text,
        flags=re.IGNORECASE,
    )
    non_note_text = re.sub(
        r"^\s*(?:[-*]\s*)?(?:Placement|Target\s+Section|Recommended\s+(?:Section|Placement)|Primary\s+(?:Section|Placement))\s*:\s*",
        "",
        non_note_text,
        flags=re.IGNORECASE,
    )
    non_note_text = re.sub(r"\s+", " ", non_note_text).strip()

    if len(non_note_text) > 220:
        non_note_text = non_note_text[:217].rstrip() + "..."

    if disc_parts:
        disc_str = re.sub(r"\s+", " ", "; ".join(disc_parts)).strip()
        if len(disc_str) > 180:
            disc_str = disc_str[:177].rstrip() + "..."
        return f"{non_note_text} [DISCREPANCY: {disc_str}]".strip()

    return non_note_text


def extract_entry_summary_fields(entry_text: str) -> Dict[str, str]:
    """
    Extracts single-line `time_short`, `elev_short`, `location`, `features`,
    `placement`, and `caption` fields from a normalized catalog entry block
    for Phase 4 synthesis (`placements`).
    """
    time_short = ""
    elev_short = ""
    location = ""
    features_list: List[str] = []
    placement = ""
    caption = ""

    parts = re.split(r"(?m)^###\s+", entry_text)
    if len(parts) >= 2:
        meta_block = parts[1]
        m_time = re.search(
            r"(?m)^\s*-\s*\*\*Date\s*&\s*Time(?:\s+Taken)?\*\*\s*:\s*(.+)$",
            meta_block,
        )
        if m_time:
            raw_dt = m_time.group(1).strip()
            m_hms = re.search(r"\b(\d{1,2}:\d{2}(?::\d{2})?)\b", raw_dt)
            time_short = m_hms.group(1) if m_hms else raw_dt

        m_elev = re.search(r"(?m)^\s*-\s*\*\*Elevation\*\*\s*:\s*(.+)$", meta_block)
        if m_elev:
            raw_el = m_elev.group(1).strip()
            m_dual = re.search(
                r"(~?\s*[\d,]+(?:\.\d+)?\s*ft\s*/\s*~?\s*[\d,]+(?:\.\d+)?\s*m)\b",
                raw_el,
            )
            elev_short = (
                re.sub(r"\s+", " ", m_dual.group(1)).strip()
                if m_dual
                else re.sub(r"\s+", " ", raw_el).strip()
            )

        m_loc = re.search(r"(?m)^\s*-\s*\*\*Location\*\*\s*:\s*(.+)$", meta_block)
        if m_loc:
            location = re.sub(r"\s+", " ", m_loc.group(1)).strip()

    for part in parts[2:]:
        lines = part.splitlines()
        if not lines:
            continue
        sec_title = lines[0].strip().lower()
        if "identified natural features" in sec_title or "identified fauna" in sec_title:
            for m_hdr in re.finditer(r"(?m)^\s*-\s*\*\*([^\n:]+?)\*\*\s*:", "\n".join(lines[1:])):
                hdr_str = re.sub(r"\s+", " ", m_hdr.group(1)).strip()
                if hdr_str and hdr_str.lower() not in ("none", "n/a", "none visible", "none identified"):
                    features_list.append(hdr_str)
        elif "suggested draft placement" in sec_title:
            placement = _compact_placement_summary(lines[1:])
        elif "suggested caption" in sec_title:
            caption = re.sub(r"\s+", " ", "\n".join(lines[1:])).strip()

    return {
        "time_short": time_short,
        "elev_short": elev_short,
        "location": location,
        "features": "; ".join(features_list),
        "placement": placement,
        "caption": caption,
    }


def _resolve_date_dir_and_catalog(path_arg: str) -> Tuple[Path, Path]:
    p = Path(path_arg)
    if p.is_file() or p.name.lower().endswith(".md"):
        return p.parent, p
    return p, p / "catalog.md"


def cmd_upsert(args: argparse.Namespace) -> None:
    catalog_path = Path(args.catalog_md_path)
    entry_path = Path(args.entry_md_path)

    if not entry_path.exists():
        print(
            json.dumps({
                "status": "error",
                "error": f"Entry file not found: {entry_path}",
            }),
            file=sys.stderr,
        )
        sys.exit(1)

    raw_entry = entry_path.read_text(encoding="utf-8", errors="replace")
    try:
        target_fn, normalized_entry = normalize_entry_block(raw_entry)
    except ValueError as exc:
        print(
            json.dumps({
                "status": "error",
                "error": str(exc),
                "entry_path": str(entry_path),
            }),
            file=sys.stderr,
        )
        sys.exit(1)

    preamble, raw_entries = parse_catalog_file(catalog_path)

    # Deduplicate existing entries while preserving order
    dedup_entries: List[Tuple[str, str]] = []
    seen_indices: Dict[str, int] = {}
    for fn, text, _ in raw_entries:
        if fn in seen_indices:
            dedup_entries[seen_indices[fn]] = (fn, text)
        else:
            seen_indices[fn] = len(dedup_entries)
            dedup_entries.append((fn, text))

    if target_fn in seen_indices:
        idx = seen_indices[target_fn]
        dedup_entries[idx] = (target_fn, normalized_entry)
        status = "updated"
    else:
        status = "inserted"
        target_key = natural_photo_key(target_fn)
        insert_idx = len(dedup_entries)
        for i, (existing_fn, _) in enumerate(dedup_entries):
            if natural_photo_key(existing_fn) > target_key:
                insert_idx = i
                break
        dedup_entries.insert(insert_idx, (target_fn, normalized_entry))

    catalog_path.parent.mkdir(parents=True, exist_ok=True)
    body_str = "\n\n---\n\n".join(text for _, text in dedup_entries)
    final_catalog_text = f"{preamble.strip()}\n\n{body_str}\n"
    catalog_path.write_text(final_catalog_text, encoding="utf-8", newline="\n")

    # Also normalize the staging file in place so it always has the canonical header and LF line endings
    entry_path.write_text(normalized_entry + "\n", encoding="utf-8", newline="\n")

    entry_issues = inspect_entry_formatting(target_fn, normalized_entry)
    result: Dict[str, Any] = {
        "status": status,
        "photo": target_fn,
        "catalog_path": str(catalog_path),
        "total_cataloged_photos": len(dedup_entries),
        "next_step_reminder": (
            "Present the entry to the user now. Do NOT read/edit the staging file "
            "or run 'validate' until all photos are cataloged and placed in post.md (Phase 4)."
        ),
        "normalized_entry": normalized_entry,
    }
    if entry_issues:
        result["formatting_issues"] = entry_issues

    print(json.dumps(result, ensure_ascii=False))


def _compact_location_for_stdout(loc: str, max_len: int = 45) -> str:
    if max_len <= 0:
        return ""
    short = re.split(
        r",\s*(?:[^,]*?\b(?:Wilderness|National\s+Park|National\s+Forest|State\s+Park|County)\b)",
        loc,
        maxsplit=1,
        flags=re.IGNORECASE,
    )[0].strip()
    if len(short) > max_len:
        short = short[: max_len - 3].rstrip() + "..."
    return short


def _compact_features_for_stdout(feat: str, max_len: int = 110) -> str:
    if max_len <= 0 or not feat:
        return ""
    if len(feat) > max_len:
        feat = re.sub(r"\s*\(\*[A-Z][a-z]+[^)]*\*\)", "", feat)
    if len(feat) > max_len:
        return feat[: max_len - 3].rstrip() + "..."
    return feat


def _compact_placement_for_stdout(
    place: str, max_target_len: int = 115, max_disc_len: int = 180
) -> str:
    disc_marker = " [DISCREPANCY: "
    if disc_marker in place:
        target_part, disc_part = place.split(disc_marker, 1)
        disc_inner = disc_part[:-1] if disc_part.endswith("]") else disc_part
        if max_disc_len > 0 and len(disc_inner) > max_disc_len:
            disc_inner = disc_inner[: max_disc_len - 3].rstrip() + "..."
        disc_suffix = f"{disc_marker}{disc_inner}]" if max_disc_len > 0 else ""
    else:
        target_part = place
        disc_suffix = ""
    target_part = re.sub(
        r"^\s*(?:[-*]\s*)?\*\*(?:Recommended|Primary)\s+(?:Section|Placement)[^*]*\*\*\s*:\s*",
        "",
        target_part,
        flags=re.IGNORECASE,
    ).strip()
    if len(target_part) > max_target_len:
        target_part = target_part[: max_target_len - 3].rstrip() + "..."
    return f"{target_part}{disc_suffix}".strip()


def _compact_caption_for_stdout(cap: str, max_body_len: Optional[int] = None) -> str:
    if max_body_len is None:
        return cap.strip()
    m_dms = re.search(r"(\(\d+\s*°[^()]+\))\s*\.?\s*$", cap)
    dms_str = m_dms.group(1) if m_dms else ""
    body = cap[: m_dms.start()].strip() if m_dms else cap.strip()
    if max_body_len <= 0:
        return dms_str
    if len(body) > max_body_len:
        body = body[: max_body_len - 3].rstrip() + "..."
    return f"{body} {dms_str}".strip() if dms_str else body


def cmd_placements(args: argparse.Namespace) -> None:
    date_dir, catalog_path = _resolve_date_dir_and_catalog(args.date_dir)
    if not catalog_path.exists():
        print(
            json.dumps({
                "status": "error",
                "error": f"Catalog file not found at {catalog_path}",
            }),
            file=sys.stderr,
        )
        sys.exit(1)

    _, parsed_entries = parse_catalog_file(catalog_path)
    all_items: List[Dict[str, Any]] = []
    full_lines_all: List[str] = []
    for idx, (fn, norm_text, _) in enumerate(parsed_entries, 1):
        fields = extract_entry_summary_fields(norm_text)
        time_short = fields["time_short"]
        elev_short = fields["elev_short"]
        loc = fields["location"]
        feat = fields["features"]
        place = fields["placement"]
        cap = fields["caption"]
        all_items.append({
            "index": idx,
            "photo": fn,
            "time": time_short,
            "elevation": elev_short,
            "location": loc,
            "features": feat,
            "placement": place,
            "caption": cap,
        })
        meta_parts = [p for p in (time_short, elev_short) if p]
        meta_str = f" ({', '.join(meta_parts)})" if meta_parts else ""
        full_lines_all.append(
            f"[{idx}] {fn}{meta_str} | Location: {loc} | Features: {feat} | Placement: {place} | Caption: {cap}"
        )

    full_all_str = (
        json.dumps(all_items, ensure_ascii=False, indent=2)
        if getattr(args, "json", False)
        else "\n".join(full_lines_all)
    )

    # Apply optional --offset and --limit slicing for stdout / --out-file
    offset = max(0, int(getattr(args, "offset", 0) or 0))
    limit = getattr(args, "limit", None)
    if limit is not None and int(limit) >= 0:
        items = all_items[offset : offset + int(limit)]
        full_lines_out = full_lines_all[offset : offset + int(limit)]
    else:
        items = all_items[offset:]
        full_lines_out = full_lines_all[offset:]

    full_output_str = (
        json.dumps(items, ensure_ascii=False, indent=2)
        if getattr(args, "json", False)
        else "\n".join(full_lines_out)
    )
    if getattr(args, "out_file", None):
        out_path = Path(args.out_file)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(full_output_str + "\n", encoding="utf-8", newline="\n")

    if len(all_items) > 22 or len(full_all_str.encode("utf-8")) > 9500:
        auto_scratch_path = date_dir.resolve().parent / "scratch" / "placements_full.txt"
        try:
            auto_scratch_path.parent.mkdir(parents=True, exist_ok=True)
            auto_scratch_path.write_text(full_all_str + "\n", encoding="utf-8", newline="\n")
        except OSError:
            pass

    stdout_str = full_output_str
    if not getattr(args, "json", False) and not getattr(args, "full", False):
        if len(stdout_str.encode("utf-8")) > 9000:
            for loc_cap, feat_cap, pl_cap, disc_cap in (
                (45, 110, 130, 180),
                (32, 85, 110, 150),
                (22, 60, 95, 135),
                (0, 45, 95, 125),
                (0, 0, 90, 110),
                (0, 0, 65, 95),
            ):
                compact_lines: List[str] = []
                for it in items:
                    meta_parts = [p for p in (it["time"], it["elevation"]) if p]
                    meta_str = f" ({', '.join(meta_parts)})" if meta_parts else ""
                    loc_s = _compact_location_for_stdout(it["location"], loc_cap)
                    feat_s = _compact_features_for_stdout(it["features"], feat_cap)
                    pl_s = _compact_placement_for_stdout(it["placement"], pl_cap, disc_cap)
                    cap_s = it["caption"]
                    segs = [f"[{it['index']}] {it['photo']}{meta_str}"]
                    if loc_cap > 0 and loc_s:
                        segs.append(f"Location: {loc_s}")
                    if feat_cap > 0 and feat_s:
                        segs.append(f"Features: {feat_s}")
                    segs.append(f"Placement: {pl_s}")
                    segs.append(f"Caption: {cap_s}")
                    compact_lines.append(" | ".join(segs))
                stdout_str = "\n".join(compact_lines)
                if len(stdout_str.encode("utf-8")) <= 9000:
                    break

    print(stdout_str)


def cmd_status(args: argparse.Namespace) -> None:
    date_dir, catalog_path = _resolve_date_dir_and_catalog(args.date_dir)
    photos_dir = date_dir / "photos"
    post_path = date_dir / "post.md"

    folder_photos: List[str] = []
    if photos_dir.exists() and photos_dir.is_dir():
        for p in photos_dir.iterdir():
            if p.is_file() and p.suffix.lower() in (".jpg", ".jpeg"):
                folder_photos.append(p.name)
        folder_photos.sort(key=natural_photo_key)

    cataloged_photos: List[str] = []
    if catalog_path.exists():
        _, parsed_entries = parse_catalog_file(catalog_path)
        cataloged_photos = [fn for fn, _, _ in parsed_entries]

    cataloged_set = set(cataloged_photos)
    uncataloged_photos = [fn for fn in folder_photos if fn not in cataloged_set]

    placed_photos: List[str] = []
    if post_path.exists():
        post_text = post_path.read_text(encoding="utf-8", errors="replace")
        for m in re.finditer(r"\[PHOTO:\s*`?([^\]`\s]+?)`?\s*\]", post_text):
            placed_photos.append(os.path.basename(m.group(1).strip()))

    status_payload = {
        "date_dir": str(date_dir),
        "catalog_path": str(catalog_path),
        "total_photos_in_folder": len(folder_photos),
        "cataloged_count": len(cataloged_photos),
        "last_cataloged_photo": cataloged_photos[-1] if cataloged_photos else None,
        "cataloged_photos": cataloged_photos,
        "uncataloged_photos": uncataloged_photos,
        "placed_in_post_count": len(set(placed_photos)),
    }
    print(json.dumps(status_payload, ensure_ascii=False, indent=2))


def cmd_validate(args: argparse.Namespace) -> None:
    date_dir = Path(args.date_dir)
    photos_dir = date_dir / "photos"
    catalog_path = date_dir / "catalog.md"
    post_path = date_dir / "post.md"

    # 1. Scan photos directory
    folder_photos: List[str] = []
    if photos_dir.exists() and photos_dir.is_dir():
        for p in photos_dir.iterdir():
            if p.is_file() and p.suffix.lower() in (".jpg", ".jpeg"):
                folder_photos.append(p.name)
        folder_photos.sort(key=natural_photo_key)

    # 2. Parse catalog.md
    formatting_issues: List[Dict[str, str]] = []
    catalog_photo_occurrences: List[str] = []
    if catalog_path.exists():
        catalog_raw = catalog_path.read_text(encoding="utf-8", errors="replace")
        preamble, parsed_entries = parse_catalog_file(catalog_path)
        if "—" in preamble:
            formatting_issues.append({
                "source": "catalog.md (preamble)",
                "type": "forbidden_em_dash",
                "detail": "Catalog preamble contains forbidden em-dash ('—').",
            })
        for fn, norm_text, raw_header in parsed_entries:
            catalog_photo_occurrences.append(fn)
            formatting_issues.extend(inspect_entry_formatting(fn, norm_text, raw_header))
    else:
        formatting_issues.append({
            "source": "catalog.md",
            "type": "missing_file",
            "detail": f"Catalog file not found at {catalog_path}",
        })

    catalog_counts = Counter(catalog_photo_occurrences)
    duplicate_catalog_entries = [fn for fn, cnt in catalog_counts.items() if cnt > 1]
    cataloged_set = set(catalog_photo_occurrences)

    # 3. Parse post.md
    placed_photo_occurrences: List[str] = []
    if post_path.exists():
        post_text = post_path.read_text(encoding="utf-8", errors="replace")

        # Check for forbidden em-dashes, backticked measurements, and leaked image coordinates in post.md
        for line_num, line in enumerate(post_text.splitlines(), 1):
            if "—" in line:
                snippets = [s.strip() for s in re.findall(r".{0,25}—.{0,25}", line)]
                formatting_issues.append({
                    "source": f"post.md (line {line_num})",
                    "type": "forbidden_em_dash",
                    "detail": f"Contains forbidden em-dash ('—'); use ' – ' instead: {snippets}",
                })
            bt_line_matches = [m.group(0) for m in BACKTICK_MEASUREMENT_RE.finditer(line)]
            if bt_line_matches:
                formatting_issues.append({
                    "source": f"post.md (line {line_num})",
                    "type": "code_backtick_measurement",
                    "detail": f"Code backticks around measurement(s) are forbidden; use plain text: {bt_line_matches}",
                })
            coord_line_matches = [m.group(0) for m in LEAKED_IMAGE_COORD_RE.finditer(line)]
            if coord_line_matches:
                formatting_issues.append({
                    "source": f"post.md (line {line_num})",
                    "type": "leaked_image_coordinate",
                    "detail": f"Leaked internal image coordinate in post.md: {coord_line_matches}",
                })

        # Match [PHOTO: <filename>][CAPTION: <caption>]
        full_placeholder_re = re.compile(
            r"\[PHOTO:\s*`?([^\]`\s]+?)`?\s*\]\s*\[CAPTION:\s*(.*?)\]",
            re.DOTALL,
        )
        matched_spans: List[Tuple[int, int]] = []
        for m in full_placeholder_re.finditer(post_text):
            fn = os.path.basename(m.group(1).strip())
            caption = m.group(2).strip()
            placed_photo_occurrences.append(fn)
            matched_spans.append((m.start(), m.end()))

            leaked = find_leaked_degree_symbols(caption)
            if leaked:
                formatting_issues.append({
                    "source": f"post.md ([PHOTO: {fn}] caption)",
                    "type": "leaked_degree_symbol",
                    "detail": f"Leaked degree symbol (°) in caption: {leaked}",
                })

            if not re.search(r"\([^()]*\d+\s*°\s*\d+\s*['’′][^()]*\)\s*\.?\s*$", caption):
                formatting_issues.append({
                    "source": f"post.md ([PHOTO: {fn}] caption)",
                    "type": "missing_caption_gps_coords",
                    "detail": "Photo caption in post.md does not end with DMS GPS coordinates in parentheses.",
                })

        # Check for any bare [PHOTO: <filename>] missing [CAPTION: ...]
        for m in re.finditer(r"\[PHOTO:\s*`?([^\]`\s]+?)`?\s*\]", post_text):
            if not any(start <= m.start() < end for start, end in matched_spans):
                fn = os.path.basename(m.group(1).strip())
                placed_photo_occurrences.append(fn)
                formatting_issues.append({
                    "source": f"post.md ([PHOTO: {fn}])",
                    "type": "missing_caption_block",
                    "detail": f"[PHOTO: {fn}] placeholder is not followed by [CAPTION: ...].",
                })

        # Check for single-unit elevations (e.g. `11,425 ft` not followed by `/ ... m`)
        for m in SINGLE_FT_RE.finditer(post_text):
            snippet = re.sub(r"\s+", " ", post_text[max(0, m.start() - 20): min(len(post_text), m.end() + 25)]).strip()
            formatting_issues.append({
                "source": "post.md",
                "type": "missing_dual_elevation_units",
                "detail": f"Elevation in feet missing '/ YYY m' conversion near: '{snippet}'",
            })

        # Check for single-unit temperatures (e.g. `45°F` not followed by `/ ...°C`)
        for m in re.finditer(r"[-+]?\d+(?:\.\d+)?\s*°F\b(?!\s*/\s*[-+]?\d+(?:\.\d+)?\s*°C\b)", post_text):
            snippet = re.sub(r"\s+", " ", post_text[max(0, m.start() - 20): min(len(post_text), m.end() + 25)]).strip()
            formatting_issues.append({
                "source": "post.md",
                "type": "missing_dual_temperature_units",
                "detail": f"Temperature in °F missing '/ YY°C' conversion near: '{snippet}'",
            })
    else:
        formatting_issues.append({
            "source": "post.md",
            "type": "missing_file",
            "detail": f"Blog post draft not found at {post_path}",
        })

    placed_counts = Counter(placed_photo_occurrences)
    duplicate_post_placements = [fn for fn, cnt in placed_counts.items() if cnt > 1]
    placed_set = set(placed_photo_occurrences)

    out_of_order_post_placements: List[Dict[str, str]] = []
    for idx in range(1, len(placed_photo_occurrences)):
        prev_fn = placed_photo_occurrences[idx - 1]
        curr_fn = placed_photo_occurrences[idx]
        if natural_photo_key(curr_fn) < natural_photo_key(prev_fn):
            out_of_order_post_placements.append({
                "previous_photo": prev_fn,
                "out_of_order_photo": curr_fn,
                "detail": f"'{curr_fn}' is placed after '{prev_fn}' in post.md, violating chronological photo sequence.",
            })

    all_expected_photos = sorted(
        set(folder_photos) | cataloged_set,
        key=natural_photo_key,
    )
    uncataloged_photos = [fn for fn in folder_photos if fn not in cataloged_set]
    unplaced_photos = [fn for fn in all_expected_photos if fn not in placed_set]

    is_valid = (
        len(uncataloged_photos) == 0
        and len(unplaced_photos) == 0
        and len(duplicate_catalog_entries) == 0
        and len(duplicate_post_placements) == 0
        and len(out_of_order_post_placements) == 0
        and len(formatting_issues) == 0
    )

    summary = {
        "date_dir": str(date_dir),
        "valid": is_valid,
        "total_photos_in_folder": len(folder_photos),
        "cataloged_count": len(cataloged_set),
        "placed_in_post_count": len(placed_set),
        "uncataloged_photos": uncataloged_photos,
        "unplaced_photos": unplaced_photos,
        "duplicate_catalog_entries": duplicate_catalog_entries,
        "duplicate_post_placements": duplicate_post_placements,
        "out_of_order_post_placements": out_of_order_post_placements,
        "formatting_issues": formatting_issues,
    }
    print(json.dumps(summary, ensure_ascii=False, indent=2))


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Idempotent catalog.md upsert and post/catalog validation utility for hiking-blog-post."
    )
    subparsers = parser.add_subparsers(dest="subcommand", required=True)

    p_upsert = subparsers.add_parser(
        "upsert",
        help="Insert or update a single photo analysis entry in catalog.md.",
    )
    p_upsert.add_argument("catalog_md_path", help="Path to <date>/catalog.md")
    p_upsert.add_argument("entry_md_path", help="Path to <workspace>/scratch/<photo_stem>_entry.md")

    p_place = subparsers.add_parser(
        "placements",
        help="Output a compact summary of Location, Features, Suggested Draft Placement, and verbatim Suggested Caption for Phase 4 synthesis.",
    )
    p_place.add_argument("date_dir", help="Path to <date> directory (or <date>/catalog.md)")
    p_place.add_argument("--json", action="store_true", help="Output structured JSON instead of compact lines")
    p_place.add_argument("--full", action="store_true", help="Output uncompacted Location, Features, Placement, and Caption on stdout")
    p_place.add_argument("--out-file", default=None, help="Optional file path to also save the full placements summary to disk")
    p_place.add_argument("--offset", type=int, default=0, help="0-based photo index offset for slicing placements output")
    p_place.add_argument("--limit", type=int, default=None, help="Maximum number of photo entries to return from --offset")

    p_status = subparsers.add_parser(
        "status",
        help="Report lightweight cataloging progress for post-compaction state recovery in Phase 3.",
    )
    p_status.add_argument("date_dir", help="Path to <date> directory (or <date>/catalog.md)")

    p_val = subparsers.add_parser(
        "validate",
        help="Validate 1:1 photo coverage and formatting across <date>/photos, catalog.md, and post.md.",
    )
    p_val.add_argument("date_dir", help="Path to <date> directory (containing photos/, catalog.md, post.md)")

    args = parser.parse_args()
    if args.subcommand == "upsert":
        cmd_upsert(args)
    elif args.subcommand == "placements":
        cmd_placements(args)
    elif args.subcommand == "status":
        cmd_status(args)
    elif args.subcommand == "validate":
        cmd_validate(args)


if __name__ == "__main__":
    main()
