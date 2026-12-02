#!/usr/bin/env python3
"""Check source links and review-state coverage for English Meaning sections."""
from __future__ import annotations

import hashlib
import json
import re
import sys
from pathlib import Path

from content import ROOT

MANIFEST = ROOT / "docs/meaning-evidence.json"
DISCLAIMER = (
    "The source/origin of individual Japanese examples and English translations "
    "is not recorded here. Do not label them original, quoted, or source-translated "
    "without separate verification."
)


def meaning_section(text: str) -> str | None:
    match = re.search(r"(?ms)^## Meaning\s*\n(.*?)(?=^## |\Z)", text)
    return match.group(1).strip() if match else None


def validate(
    root: Path = ROOT,
    manifest_path: Path = MANIFEST,
    manifest_data: dict | None = None,
) -> list[str]:
    manifest = manifest_data if manifest_data is not None else json.loads(
        manifest_path.read_text(encoding="utf-8")
    )
    registry = json.loads((root / "references/registry.json").read_text(encoding="utf-8"))
    reference_ids = {item["id"]: item for item in registry["references"]}
    errors: list[str] = []
    if manifest.get("schemaVersion") != 1:
        errors.append("meaning evidence inventory must use schemaVersion 1")
    records = manifest.get("entries")
    if not isinstance(records, list):
        return errors + ["meaning evidence inventory entries must be a list"]

    indexed: dict[str, dict] = {}
    for record in records:
        path = record.get("path")
        if not isinstance(path, str) or path in indexed:
            errors.append(f"invalid or duplicate evidence path: {path!r}")
            continue
        indexed[path] = record

    current: set[str] = set()
    for path in sorted((root / "grammar-ja").glob("*.en.md")):
        text = path.read_text(encoding="utf-8")
        section = meaning_section(text)
        if section is None:
            continue
        relative = path.relative_to(root).as_posix()
        current.add(relative)
        record = indexed.get(relative)
        if record is None:
            errors.append(f"{relative}: missing evidence inventory record")
            continue
        digest = hashlib.sha256(section.encode("utf-8")).hexdigest()
        if record.get("meaningSHA256") != digest:
            errors.append(f"{relative}: Meaning changed; review evidence and update its inventory hash")
        if record.get("status") not in {"partial", "verified"}:
            errors.append(f"{relative}: evidence status must be partial or verified")
        if record.get("status") == "partial" and not record.get("uncovered"):
            errors.append(f"{relative}: partial evidence must describe its uncovered claims")
        sources = record.get("sources")
        if not isinstance(sources, list) or not sources:
            errors.append(f"{relative}: at least one scoped source is required")
            continue
        if DISCLAIMER not in section:
            errors.append(f"{relative}: missing example-origin disclosure")
        links = set(re.findall(r"\]\((https?://[^)]+)\)", section))
        for source in sources:
            source_id = source.get("id")
            url = source.get("url")
            scope = source.get("scope")
            label = source.get("label")
            if not all(isinstance(value, str) and value.strip() for value in (source_id, url, scope, label)):
                errors.append(f"{relative}: source records need id, label, URL, and scope")
                continue
            if url not in links:
                errors.append(f"{relative}: source URL is not linked in Meaning: {source_id}")
            if scope not in section:
                errors.append(f"{relative}: source scope is not shown beside its citation: {source_id}")
            reference = reference_ids.get(source_id)
            if reference:
                registered_url = reference.get("sourceURL")
                if reference.get("sourceID") == "wiktionary":
                    registered_url = (
                        "https://en.wiktionary.org/w/index.php?title="
                        + reference["pageTitle"].replace(" ", "_")
                        + "&oldid="
                        + str(reference["revision"])
                    )
                if registered_url and url != registered_url:
                    errors.append(f"{relative}: source URL disagrees with registry: {source_id}")

    for path in sorted(set(indexed) - current):
        errors.append(f"{path}: stale evidence inventory record; no English Meaning section")
    if len(current) != 50:
        errors.append(f"expected 50 English Meaning sections, found {len(current)}")
    return errors


def main() -> int:
    try:
        errors = validate()
    except (OSError, json.JSONDecodeError, ValueError) as error:
        print(f"::error::{error}")
        return 1
    if errors:
        for error in errors:
            print(f"::error::{error}")
        return 1
    print("Validated scoped source links and evidence review state for 50 English Meaning sections.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
