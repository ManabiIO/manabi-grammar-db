#!/usr/bin/env python3
"""Resolve reviewed external explanations from verified, immutable source assets.

Only metadata and selectors are maintained in Git. This module is also used by
the web build; its optional CLI writes a standalone portable source snapshot.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
import urllib.request


SOURCE_IDS = {"openjlpt", "ninjal"}
SELECTED_ENTRY_FIELDS = {
    "id", "sourceID", "title", "targetLanguage", "contentLanguage", "aliases",
    "excerpt", "sourceURL", "revision", "observedAt", "credits", "examples",
    "sourceSHA256", "nativeEntryID", "locator",
}
NOTICE_FILES = {
    "openjlpt": ("LICENSE", "NOTICE.md", "grammar-README.md"),
    "ninjal": ("readme.txt",),
}
MAX_ASSET_BYTES = 16 * 1024 * 1024
OPENJLPT_PATHS = {
    **{f"n{level}.json": f"data/json/grammar/n{level}.json" for level in range(1, 6)},
    "LICENSE": "LICENSE",
    "NOTICE.md": "NOTICE.md",
    "grammar-README.md": "sources/grammar/README.md",
}
NINJAL_BASE = "https://repository.ninjal.ac.jp/record/2000610/files/"


def encode(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()


def asset_urls(source):
    """Only the reviewed publisher/repository paths may supply these adapters."""
    revision = source["snapshot"]["revision"]
    if source["id"] == "openjlpt" and re.fullmatch(r"[0-9a-f]{40}", revision):
        base = f"https://raw.githubusercontent.com/evanclan/OpenJLPT/{revision}/"
        return {name: base + path for name, path in OPENJLPT_PATHS.items()}
    if source["id"] == "ninjal" and revision == "2026.01.26":
        return {
            "archive.zip": NINJAL_BASE + "nihongo_bunkei_database20260126.zip",
            "readme.txt": NINJAL_BASE + "readme.txt",
        }
    raise ValueError(f"Unsupported source revision: {source['id']}/{revision}")


def validate_snapshot_source(source):
    urls = asset_urls(source)
    assets = source["snapshot"]["assets"]
    if set(assets) != set(urls):
        raise ValueError(f"Incomplete pinned source assets: {source['id']}")
    for name, url in urls.items():
        asset = assets[name]
        if asset.get("url") != url or not re.fullmatch(r"[0-9a-f]{64}", asset.get("sha256", "")):
            raise ValueError(f"Invalid pinned publisher asset: {source['id']}/{name}")


def project_source_metadata(source):
    """Keep attribution and pinned notice identities in every portable catalog."""
    metadata = {key: value for key, value in source.items() if key not in {"release", "snapshot"}}
    if source["id"] in NOTICE_FILES:
        assets = source["snapshot"]["assets"]
        metadata["noticeSHA256"] = {
            name: assets[name]["sha256"] for name in NOTICE_FILES[source["id"]]
        }
    return metadata


def validate_source_notices(sources, notices):
    """A publication must retain the exact notices named by its catalog."""
    expected = {
        f"{source['id']}-{name}": digest
        for source in sources for name, digest in source.get("noticeSHA256", {}).items()
    }
    if set(notices) != set(expected):
        raise ValueError("Missing or unexpected selected-source notice files")
    for name, digest in expected.items():
        if hashlib.sha256(notices[name]).hexdigest() != digest:
            raise ValueError(f"Selected-source notice checksum mismatch: {name}")


def validate_source_entries(registry, entries):
    """Reject incomplete or mixed source selections before snapshot publication.

    Adapters own extraction of the selected text. This boundary ensures their
    records still describe the exact registry supplied to the publisher; a
    stale resolved object must not silently drop bindings or acquire new pins.
    """
    expected = {reference["id"]: reference for reference in registry["references"]
                if reference["sourceID"] in SOURCE_IDS}
    sources = {source["id"]: source for source in registry["sources"]}
    if not isinstance(entries, list):
        raise ValueError("Selected-source entries must be an array")
    by_id = {}
    for entry in entries:
        identifier = entry.get("id") if isinstance(entry, dict) else None
        if (not isinstance(identifier, str) or identifier not in expected
                or identifier in by_id):
            raise ValueError(f"Unexpected or duplicate selected-source entry: {identifier}")
        if set(entry) != SELECTED_ENTRY_FIELDS:
            raise ValueError(f"Unexpected selected-source fields: {identifier}")
        by_id[identifier] = entry
    if set(by_id) != set(expected):
        raise ValueError("Missing selected-source entries")
    for identifier, reference in expected.items():
        entry = by_id[identifier]
        source_id = reference["sourceID"]
        source = sources.get(source_id)
        if source is None:
            raise ValueError(f"Missing selected-source metadata: {source_id}")
        asset = reference["asset"] if source_id == "openjlpt" else "archive.zip"
        native_key = "entryID" if source_id == "openjlpt" else "entry"
        locator = {"asset": asset, native_key: reference["entryID"], **reference["selector"]}
        resolved_locator = entry.get("locator")
        if source_id == "ninjal" and (
                not isinstance(resolved_locator, dict)
                or type(resolved_locator.get("sense")) is not int
                or not isinstance(resolved_locator.get("connections"), list)
                or any(type(index) is not int for index in resolved_locator["connections"])):
            raise ValueError(f"Mismatched canonical source selection: {identifier}")
        pin = source["snapshot"]
        if (any(entry.get(key) != reference[key] for key in (
                "sourceID", "targetLanguage", "contentLanguage", "title", "aliases", "sourceURL"))
                or entry.get("sourceSHA256") != pin["assets"][asset]["sha256"]
                or entry.get("revision") != pin["revision"]
                or entry.get("observedAt") != reference["reviewedAt"]
                or entry.get("nativeEntryID") != reference["entryID"]
                or resolved_locator != locator
                or entry.get("credits") != [source["attribution"]]
                or entry.get("examples") != []
                or not isinstance(entry.get("excerpt"), str) or not entry["excerpt"].strip()):
            raise ValueError(f"Mismatched canonical source selection: {identifier}")


def checked_path(path):
    path = Path(os.path.abspath(path))
    if path.resolve() != path:
        raise ValueError(f"Refusing symlink target: {path}")
    return path


def atomic_write(path, blob):
    path = checked_path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    checked_path(path.parent)
    temporary = None
    try:
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".source-", delete=False) as stream:
            temporary = Path(stream.name)
            stream.write(blob)
        checked_path(path)
        temporary.replace(path)
    finally:
        if temporary is not None and temporary.exists():
            temporary.unlink()


def read_asset(cache, source, name, *, offline):
    pin = source["snapshot"]
    asset = pin["assets"][name]
    path = checked_path(cache / source["id"] / pin["revision"] / name)
    cached = path.exists()
    if cached:
        with path.open("rb") as stream:
            blob = stream.read(MAX_ASSET_BYTES + 1)
    elif offline:
        raise ValueError(f"Missing pinned source cache: {path}")
    else:
        request = urllib.request.Request(asset["url"], headers={
            "User-Agent": "ManabiGrammarReferenceBuild/1.0 (https://manabi.io)",
        })
        with urllib.request.urlopen(request, timeout=60) as response:
            blob = response.read(MAX_ASSET_BYTES + 1)
    if len(blob) > MAX_ASSET_BYTES or hashlib.sha256(blob).hexdigest() != asset["sha256"]:
        raise ValueError(f"Pinned source checksum or size mismatch: {source['id']}/{name}")
    if not cached:
        atomic_write(path, blob)
    return blob


def resolve_sources(registry, cache, offline=False):
    """Return selected summaries and original license/credit notices, never rules.

    Callers pass a registry validated by content.load_registry. Every source
    asset, including its original licensing notices, is verified again on every
    build, including offline builds. Cache presence never substitutes for a hash.
    """
    from reference_ninjal import resolve_ninjal
    from reference_openjlpt import resolve_openjlpt

    cache = checked_path(cache)
    entries, notices = [], {}
    adapters = {"ninjal": resolve_ninjal, "openjlpt": resolve_openjlpt}
    for source in registry["sources"]:
        source_id = source["id"]
        if source_id not in SOURCE_IDS:
            continue
        validate_snapshot_source(source)
        blobs = {name: read_asset(cache, source, name, offline=offline)
                 for name in source["snapshot"]["assets"]}
        references = [ref for ref in registry["references"] if ref["sourceID"] == source_id]
        entries.extend(adapters[source_id](source, references, blobs))
        for name in NOTICE_FILES[source_id]:
            notices[f"{source_id}-{name}"] = blobs[name]
    return {"entries": entries, "notices": notices}


def build_snapshot(registry, resolved, output):
    """Publish a complete standalone catalog; the manifest is replaced last."""
    output = checked_path(output)
    entries = resolved["entries"]
    validate_source_entries(registry, entries)
    ids = {entry["id"] for entry in entries}
    links = []
    for binding in registry["bindings"]:
        selected = [reference for reference in binding["references"] if reference in ids]
        if selected:
            links.append({**binding, "references": selected})
    sources = [source for source in registry["sources"] if source["id"] in SOURCE_IDS]
    source_metadata = [project_source_metadata(source) for source in sources]
    validate_source_notices(source_metadata, resolved["notices"])
    upstream = {
        "registrySHA256": hashlib.sha256(encode(registry)).hexdigest(),
        "sources": [{"sourceID": source["id"], "snapshot": source["snapshot"]} for source in sources],
    }
    catalog = {
        "schemaVersion": 2,
        "sources": source_metadata,
        "entries": entries, "ruleLinks": links, "upstream": upstream,
    }
    catalog["identity"] = hashlib.sha256(encode(catalog)).hexdigest()
    details = encode({"schemaVersion": 2, "catalogIdentity": catalog["identity"], "entries": []})
    detail_sha = hashlib.sha256(details).hexdigest()
    catalog_name = f"catalog-{catalog['identity']}.json"
    detail_name = f"details-{detail_sha}.json"
    catalog_bytes = encode(catalog)
    atomic_write(output / catalog_name, catalog_bytes)
    atomic_write(output / detail_name, details)
    notices = {}
    for name, blob in resolved["notices"].items():
        digest = hashlib.sha256(blob).hexdigest()
        notice_path = f"notices/{digest}-{name}"
        atomic_write(output / notice_path, blob)
        notices[notice_path] = digest
    manifest = {
        "schemaVersion": 2, "identity": catalog["identity"],
        "catalog": catalog_name, "sha256": hashlib.sha256(catalog_bytes).hexdigest(),
        "details": detail_name, "detailsSHA256": detail_sha, "upstream": upstream,
        "notices": notices,
    }
    atomic_write(output / "manifest.json", encode(manifest))
    return manifest


def main():
    from content import ROOT, collect_rows, load_registry

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, default=ROOT / ".cache/open-grammar-sources")
    parser.add_argument("--output", type=Path, default=ROOT / "dist/open-grammar-references")
    parser.add_argument("--offline", action="store_true", help="Require previously verified cached assets")
    args = parser.parse_args()
    registry = load_registry(ROOT / "references/registry.json")
    collect_rows(ROOT, registry=registry)  # Check current content identities and versions before resolution.
    resolved = resolve_sources(registry, args.cache, offline=args.offline)
    manifest = build_snapshot(registry, resolved, args.output)
    print(f"Resolved {len(resolved['entries'])} reviewed references; catalog {manifest['identity']}")


if __name__ == "__main__":
    main()
