"""Build a standalone grammar source catalog from the pinned Takoboto SQLite release."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import tempfile

from content import ROOT, collect_rows, load_registry
from pinned_takoboto import open_pinned_takoboto, takoboto_source


def read_relationships(archive, entry_ids, *, evidence=False):
    columns = "entry_id, target_id, position"
    if evidence:
        columns += ", label, source_url"
    rows = archive.execute(
        f"SELECT {columns} FROM related_entries ORDER BY entry_id, position"
    ).fetchall()
    for row in rows:
        origin, target, position = row[:3]
        if origin not in entry_ids or target not in entry_ids:
            raise ValueError(f"Dangling Takoboto relationship {origin} → {target} at position {position}")
        if type(position) is not int or position < 0:
            raise ValueError(f"Invalid Takoboto relationship position for {origin} → {target}: {position}")
    return rows


def extract_graph_metadata(path, root=ROOT):
    """Extract only IDs, original positions, and the SHA-256 pin."""
    registry = load_registry(root / "references/registry.json")
    pin = takoboto_source(registry)["release"]["assets"]["grammar.sqlite"]
    with open_pinned_takoboto(path, pin) as archive:
        entry_ids = {entry_id for (entry_id,) in archive.execute("SELECT id FROM entries")}
        relationships = read_relationships(archive, entry_ids)
    return {
        "schemaVersion": 1,
        "archiveSHA256": pin,
        "relatedEntries": [
            {"originEntryID": origin, "targetEntryID": target, "position": position}
            for origin, target, position in relationships
        ],
    }


def source_header(archive, source):
    release = source["release"]
    archive_license = archive.execute(
        "SELECT license_id, license_url FROM sources WHERE id = 'takoboto'"
    ).fetchone()
    expected_license = ("CC-BY-SA-2.0", "https://creativecommons.org/licenses/by-sa/2.0/")
    if archive_license != expected_license or (source["licenseID"], source["licenseURL"]) != expected_license:
        raise ValueError("Takoboto must carry the pinned CC BY-SA 2.0 license")

    metadata = dict(archive.execute("SELECT key, value FROM metadata"))
    manifest = json.loads(metadata.get("build_manifest", "{}"))
    for key, value in {"release_tag": release["tag"], "source_commit": release["commit"]}.items():
        if metadata.get(key) != value or manifest.get(key) != value:
            raise ValueError(f"Takoboto archive {key} disagrees with the pinned release")
    if (manifest.get("repository") != release["repository"]
            or manifest.get("data_license") != {"id": source["licenseID"], "url": source["licenseURL"]}):
        raise ValueError("Takoboto manifest repository or license mismatch")
    for name in ("ATTRIBUTION.md", "LICENSE", "LICENSE-DATA.md", "PERMISSION.md"):
        if name not in metadata or hashlib.sha256(metadata[name].encode()).hexdigest() != release["assets"][name]:
            raise ValueError(f"Takoboto notice disagrees with the pinned release: {name}")

    return {
        **source,
        "attributionURL": f"{release['repository']}/releases/download/{release['tag']}/ATTRIBUTION.md",
    }


def exact_rule_bindings(registry, rows, references):
    rules = {data["ruleID"]: (target, data["ruleVersion"]) for target, _, _, data in rows}
    by_rule, by_reference = set(), {}
    for binding in registry["bindings"]:
        matches = references.keys() & set(binding["references"])
        if not matches:
            continue
        rule_id = binding["ruleID"]
        if len(matches) != 1 or rule_id in by_rule:
            raise ValueError(f"Expected exactly one Takoboto reference binding for {rule_id}")
        reference_id = next(iter(matches))
        reference = references[reference_id]
        if (
            rules.get(rule_id) != (reference["targetLanguage"], binding["ruleVersion"])
            or binding["readerLanguage"] != reference["contentLanguage"]
        ):
            raise ValueError(f"Stale or mismatched Takoboto rule binding for {rule_id}/{reference_id}")
        if reference_id in by_reference:
            raise ValueError(f"Expected exactly one current rule binding for {reference_id}")
        by_rule.add(rule_id)
        by_reference[reference_id] = binding

    missing = sorted(references.keys() - by_reference.keys())
    if missing:
        raise ValueError(f"Takoboto references need current rule bindings: {', '.join(missing[:10])}")
    return by_reference


def catalog_entries(archive, references, bindings):
    entries = {}
    for entry_id, source_id, source_url, title, level, meaning, credits in archive.execute(
        "SELECT id, source_id, source_url, title, jlpt_level, meaning, credits_raw FROM entries ORDER BY id"
    ):
        reference_id = f"takoboto:{entry_id}"
        reference = references.get(reference_id)
        if reference is None:
            raise ValueError(f"Takoboto archive entry {entry_id} has no exact registry reference")
        if (entry_id, source_id, source_url, title) != (
            reference["entryID"], reference["sourceID"], reference["sourceURL"], reference["title"]
        ):
            raise ValueError(f"Takoboto registry identity disagrees with archive entry {entry_id}")
        binding = bindings[reference_id]
        entries[entry_id] = {
            "entryID": entry_id,
            "referenceID": reference_id,
            "ruleID": binding["ruleID"],
            "ruleVersion": binding["ruleVersion"],
            "title": title,
            "sourceURL": source_url,
            "meaning": meaning,
            "meaningNotes": [],
            "formations": [],
            "sourceJLPTLevel": level,
            "credits": credits,
        }
        # These pointers document a sense selection. The source example text
        # remains in the pinned archive and never joins the learner examples.
        if "senseEvidence" in reference:
            for proof in reference["senseEvidence"]:
                records = archive.execute(
                    "SELECT japanese FROM examples WHERE entry_id=? AND source_id=? AND position=?",
                    (entry_id, proof["exampleID"], proof["examplePosition"]),
                ).fetchall()
                if (len(records) != 1 or not records[0][0] or
                        hashlib.sha256(records[0][0].encode("utf-8")).hexdigest() != proof["japaneseSHA256"]):
                    raise ValueError(f"JGram example evidence mismatch for {reference_id}/{proof['exampleID']}")
            entries[entry_id]["senseEvidence"] = reference["senseEvidence"]
    missing = sorted(reference["entryID"] for reference in references.values() if reference["entryID"] not in entries)
    if missing:
        raise ValueError(f"Takoboto registry references missing archive entries: {missing[:10]}")

    for entry_id, position, language, body in archive.execute(
        "SELECT entry_id, position, language, body_text FROM meaning_notes WHERE language = 'ja' "
        "ORDER BY entry_id, position"
    ):
        entries[entry_id]["meaningNotes"].append({"position": position, "language": language, "text": body})
    for entry_id, position, body in archive.execute(
        "SELECT entry_id, position, text FROM formations ORDER BY entry_id, position"
    ):
        entries[entry_id]["formations"].append({"position": position, "text": body})
    return entries


def catalog_relationships(archive, entries):
    links = []
    for origin, target, position, label, url in read_relationships(archive, entries.keys(), evidence=True):
        origin_entry, target_entry = entries[origin], entries[target]
        if url not in (target_entry["sourceURL"], target_entry["sourceURL"].removesuffix("/")):
            raise ValueError(f"Takoboto relationship URL disagrees with target {target} at {origin}/{position}")
        links.append({
            "originEntryID": origin,
            "targetEntryID": target,
            "originReferenceID": origin_entry["referenceID"],
            "targetReferenceID": target_entry["referenceID"],
            "originRuleID": origin_entry["ruleID"],
            "targetRuleID": target_entry["ruleID"],
            "position": position,
            "label": label,
            "sourceURL": url,
        })
    return links


def build_source_catalog(path, root=ROOT):
    registry = load_registry(root / "references/registry.json")
    source = takoboto_source(registry)
    pin = source["release"]["assets"]["grammar.sqlite"]
    references = {reference["id"]: reference for reference in registry["references"] if reference["sourceID"] == "takoboto"}
    with open_pinned_takoboto(path, pin) as archive:
        header = source_header(archive, source)
        bindings = exact_rule_bindings(registry, collect_rows(root, registry=registry), references)
        entries = catalog_entries(archive, references, bindings)
        relationships = catalog_relationships(archive, entries)
    return {"schemaVersion": 1, "source": header, "entries": list(entries.values()), "relatedEntries": relationships}


def level_snapshot(catalog):
    """Project the publisher's classifications and contributor credits without any lesson text."""
    source = catalog["source"]
    levels = {}
    for item in catalog["entries"]:
        level = item["sourceJLPTLevel"]
        if level is None:
            continue
        key = item["referenceID"]
        if (type(level) is not int or not 1 <= level <= 5 or key in levels
                or not isinstance(item["credits"], str) or not item["credits"].strip()):
            raise ValueError(f"Invalid Takoboto level or credit for {key}")
        levels[key] = {"sourceJLPTLevel": level, "credits": item["credits"]}
    return {"schemaVersion": 1, "archiveSHA256": source["release"]["assets"]["grammar.sqlite"],
            "source": source, "levels": levels}


def write_catalog(path, catalog):
    path = path.absolute()
    parent = path.parent.resolve()
    if parent != Path(os.path.abspath(path.parent)):
        raise ValueError(f"Output directory resolves through a symlink: {path.parent}")
    parent.mkdir(parents=True, exist_ok=True)
    output = parent / path.name
    with tempfile.TemporaryDirectory(prefix=".grammar-catalog-", dir=parent) as directory:
        stage = Path(directory).resolve(strict=True) / "catalog.json"
        with stage.open("x", encoding="utf-8", newline="\n") as file:
            json.dump(catalog, file, ensure_ascii=False, indent=2)
            file.write("\n")
        # Publish the completed file without replacing any existing path.
        os.link(stage, output)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path, help="local copy of the pinned grammar.sqlite")
    parser.add_argument("--output", type=Path, required=True, help="new UTF-8 JSON output path")
    parser.add_argument("--levels-only", action="store_true",
                        help="extract the public level and contributor snapshot without explanations")
    args = parser.parse_args()
    try:
        catalog = build_source_catalog(args.archive)
        write_catalog(args.output, level_snapshot(catalog) if args.levels_only else catalog)
    except (OSError, ValueError, sqlite3.Error) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
