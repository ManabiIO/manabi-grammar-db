"""Report Japanese example overlaps with a local, pinned Takoboto release."""

import argparse
from collections import defaultdict
from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
import unicodedata

from content import ROOT, collect_rows, load_registry


def overlap_key(sentence):
    return "".join(
        character for character in unicodedata.normalize("NFKC", sentence)
        if not character.isspace() and not unicodedata.category(character).startswith("P")
    )


def read_archive_examples(path, expected_sha256):
    path = path.resolve()
    if not path.is_file():
        raise ValueError(f"{path}: expected a local copy of the pinned Takoboto grammar.sqlite")
    with path.open("rb") as archive:
        actual_sha256 = hashlib.file_digest(archive, "sha256").hexdigest()
    if actual_sha256 != expected_sha256:
        raise ValueError(f"{path}: SHA-256 mismatch for the pinned Takoboto grammar.sqlite")

    # Inspect only the verified database file, without journal or WAL sidecars.
    uri = f"{path.as_uri()}?mode=ro&immutable=1"
    with closing(sqlite3.connect(uri, uri=True)) as archive:
        return archive.execute(
            "SELECT entry_id, source_id, japanese FROM examples "
            "ORDER BY entry_id, source_id, japanese"
        ).fetchall()


def find_overlaps(rows, archive_examples):
    by_key = defaultdict(list)
    for entry_id, example_id, sentence in archive_examples:
        key = overlap_key(sentence or "")
        if key:
            by_key[key].append((entry_id, example_id, sentence))

    japanese_rows = sorted(
        (data for target, _, _, data in rows if target == "ja"),
        key=lambda data: data["ruleID"],
    )
    matches = []
    for data in japanese_rows:
        for index, example in enumerate(data.get("exampleSentences", []), start=1):
            sentence = example["sentence"]
            for entry_id, example_id, archive_sentence in by_key.get(overlap_key(sentence), ()):
                matches.append({
                    "ruleID": data["ruleID"],
                    "exampleIndex": index,
                    "archiveEntryID": entry_id,
                    "archiveExampleID": example_id,
                    "match": "exact" if sentence == archive_sentence else "normalized",
                    "hasRecordedSource": "provenance" in example or "sourceUrl" in example,
                })
    return matches


def audit_example_overlap(path, root=ROOT):
    registry = load_registry(root / "references/registry.json")
    takoboto = next((source for source in registry["sources"] if source["id"] == "takoboto"), None)
    if takoboto is None:
        raise ValueError("The reference registry has no Takoboto grammar.sqlite SHA-256 pin")
    pin = takoboto["release"]["assets"]["grammar.sqlite"]
    archive_examples = read_archive_examples(path, pin)
    return {"matches": find_overlaps(collect_rows(root, registry=registry), archive_examples)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path, help="local copy of the pinned grammar.sqlite")
    args = parser.parse_args()
    try:
        report = audit_example_overlap(args.archive)
    except (OSError, ValueError, sqlite3.Error) as error:
        parser.error(str(error))
    print(json.dumps(report, indent=2))


if __name__ == "__main__":
    main()
