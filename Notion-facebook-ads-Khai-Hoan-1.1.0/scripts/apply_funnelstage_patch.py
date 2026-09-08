"""Apply a human-approved funnelStage patch without reformatting the catalog."""

from __future__ import annotations

import argparse
import json
import re
import sys
from collections import Counter
from pathlib import Path
from typing import Any


APP_DIR = Path(__file__).resolve().parent.parent
DEFAULT_PATCH_PATH = APP_DIR / "config" / "funnelstage-patch.json"
DEFAULT_CATALOG_PATH = APP_DIR / "config" / "planner_bundles.json"
ALLOWED_STAGES = {"cold", "warm", "hot"}
PATCH_SECTIONS = ("adSetBundles", "audiencePresets")
CODE_LINE = re.compile(r'^(?P<indent>\s*)"code":\s*"(?P<code>[^"]+)"\s*,(?P<newline>\r?\n)?$')
STAGE_LINE = re.compile(r'^(?P<indent>\s*)"funnelStage":\s*"(?P<stage>[^"]+)"\s*,?(?P<newline>\r?\n)?$')


class PatchValidationError(ValueError):
    """Raised before any write when the approved patch and catalog differ."""


def _load_json(path: Path) -> dict[str, Any]:
    try:
        value = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise PatchValidationError(f"Không đọc được JSON: {path}") from exc
    if not isinstance(value, dict):
        raise PatchValidationError(f"JSON phải là object: {path}")
    return value


def _catalog_codes(catalog: dict[str, Any], section: str) -> list[str]:
    items = catalog.get(section)
    if not isinstance(items, list):
        raise PatchValidationError(f"Catalog thiếu mảng {section}.")
    codes: list[str] = []
    for item in items:
        if not isinstance(item, dict) or not isinstance(item.get("code"), str):
            raise PatchValidationError(f"Phần tử không hợp lệ trong catalog.{section}.")
        codes.append(item["code"])
    duplicates = sorted(code for code, count in Counter(codes).items() if count > 1)
    if duplicates:
        raise PatchValidationError(f"Catalog.{section} trùng mã: {', '.join(duplicates)}")
    return codes


def validate_patch(patch: dict[str, Any], catalog: dict[str, Any]) -> None:
    errors: list[str] = []
    for section in PATCH_SECTIONS:
        mapping = patch.get(section)
        if not isinstance(mapping, dict):
            errors.append(f"Patch thiếu object {section}.")
            continue
        invalid_values = sorted(
            f"{code}={stage}" for code, stage in mapping.items() if stage not in ALLOWED_STAGES
        )
        if invalid_values:
            errors.append(f"{section} có tầng không hợp lệ: {', '.join(invalid_values)}")

        catalog_codes = set(_catalog_codes(catalog, section))
        patch_codes = set(mapping)
        unknown_codes = sorted(patch_codes - catalog_codes)
        missing_codes = sorted(catalog_codes - patch_codes)
        if unknown_codes:
            errors.append(f"{section} có mã không tồn tại trong catalog: {', '.join(unknown_codes)}")
        if missing_codes:
            errors.append(f"{section} còn mã catalog không có trong patch: {', '.join(missing_codes)}")

    if errors:
        raise PatchValidationError("\n".join(errors))


def _stage_counts(data: dict[str, Any]) -> dict[str, Counter[str]]:
    return {
        section: Counter(str(item.get("funnelStage") or "<missing>") for item in data[section])
        for section in PATCH_SECTIONS
    }


def _print_counts(title: str, counts: dict[str, Counter[str]]) -> None:
    print(title)
    for section in PATCH_SECTIONS:
        values = counts[section]
        rendered = ", ".join(f"{stage}={values.get(stage, 0)}" for stage in ("cold", "warm", "hot", "<missing>"))
        print(f"  {section}: {rendered}; total={sum(values.values())}")


def apply_patch_text(catalog_path: Path, patch: dict[str, Any]) -> None:
    # newline="" keeps the catalog's existing CRLF/LF bytes unchanged.
    with catalog_path.open("r", encoding="utf-8", newline="") as stream:
        lines = stream.readlines()

    section: str | None = None
    inserted: dict[str, set[str]] = {name: set() for name in PATCH_SECTIONS}
    output: list[str] = []
    index = 0
    while index < len(lines):
        line = lines[index]
        section_match = re.match(r'^  "(adSetBundles|audiencePresets)":\s*\[', line)
        if section_match:
            section = section_match.group(1)
        elif section and re.match(r'^  \](?:,)?\s*$', line.rstrip("\r\n")):
            section = None

        output.append(line)
        code_match = CODE_LINE.match(line) if section else None
        if code_match:
            code = code_match.group("code")
            mapping = patch[section]
            if code in mapping:
                newline = code_match.group("newline") or ("\r\n" if "\r\n" in line else "\n")
                stage_line = f'{code_match.group("indent")}"funnelStage": "{mapping[code]}",{newline}'
                next_line = lines[index + 1] if index + 1 < len(lines) else ""
                existing_match = STAGE_LINE.match(next_line)
                if existing_match:
                    output.append(stage_line)
                    index += 1
                else:
                    output.append(stage_line)
                inserted[section].add(code)
        index += 1

    for section in PATCH_SECTIONS:
        missed = sorted(set(patch[section]) - inserted[section])
        if missed:
            raise PatchValidationError(
                f"Không tìm thấy vị trí văn bản để ghi {section}: {', '.join(missed)}"
            )

    temporary = catalog_path.with_suffix(catalog_path.suffix + ".tmp")
    with temporary.open("w", encoding="utf-8", newline="") as stream:
        stream.writelines(output)
    temporary.replace(catalog_path)


def main() -> int:
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
        sys.stderr.reconfigure(encoding="utf-8", errors="replace")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--patch", type=Path, default=DEFAULT_PATCH_PATH)
    parser.add_argument("--catalog", type=Path, default=DEFAULT_CATALOG_PATH)
    args = parser.parse_args()

    try:
        patch = _load_json(args.patch)
        catalog = _load_json(args.catalog)
        validate_patch(patch, catalog)
        _print_counts("TRƯỚC KHI GHI", _stage_counts(catalog))
        apply_patch_text(args.catalog, patch)
        updated = _load_json(args.catalog)
        validate_patch(patch, updated)
        for section in PATCH_SECTIONS:
            mismatches = [
                item["code"]
                for item in updated[section]
                if item.get("funnelStage") != patch[section][item["code"]]
            ]
            if mismatches:
                raise PatchValidationError(
                    f"Đối chiếu sau ghi sai tại {section}: {', '.join(mismatches)}"
                )
        _print_counts("SAU KHI GHI", _stage_counts(updated))
        combined = Counter(
            item["funnelStage"]
            for section in PATCH_SECTIONS
            for item in updated[section]
        )
        print(
            "TỔNG TOÀN CATALOG: "
            + ", ".join(f"{stage}={combined[stage]}" for stage in ("cold", "warm", "hot"))
        )
        return 0
    except PatchValidationError as exc:
        print(f"DỪNG, KHÔNG GHI: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
