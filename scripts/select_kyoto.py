"""Export reviewed IDs checked against NICT XML and the applicable Sentence DB records."""
import argparse
from collections import Counter
from pathlib import Path

import yaml

from kyoto_examples import EXCLUSIONS, REVIEW_FILE, read_selected, reviewed_links


def check_admission(document, occurrence, pair):
    p = pair["provenance"]
    loc = p["sentenceDB"]
    article = p["article"]
    translations = occurrence["translations"]
    if len(translations) != 1:
        raise ValueError("Expected one aligned Kyoto translation")
    english = translations[0]
    if not (
        document["source_id"] == "wikipedia-kyoto-ja"
        and document["snapshot_id"] == loc["snapshotID"]
        and document["source_text_hash"] == article["sha256"]
        and document["native_id"] == article["member"]
        and document["revision"]["id"] == "2.01:" + article["dump"]
        and document["title"] == article["title"]
        and "kyoto:primary-translator:" + article["primaryTranslatorID"] in document["tags"]
        and document["attribution"] == {"text": p["attribution"], "url": p["historyURL"]}
        and document["license"] == english["license"] == p["license"]
        and document["url"] == p["original"]["url"]
        and not occurrence["content_flags"]
        and occurrence["id"] == loc["occurrenceID"]
        and occurrence["native_id"] == p["original"]["sentenceID"]
        and occurrence["text"] == pair["sentence"]
        and english["id"] == loc["translationID"]
        and english["native_id"] == occurrence["native_id"] + ":check:1"
        and english["language"] == "en" and english["text"] == pair["translations"]["en"]
        and english["generation"] == {"kind": "human", "agent": "NICT"} and english["alignment"] == "human"
    ):
        raise ValueError(f"Kyoto source mismatch for {loc['occurrenceID']}")


def verify_admission(snapshot, pairs):
    # Only this optional importer needs the Sentence DB environment.
    from manabi_sentence_db.build import canonical_document
    from manabi_sentence_db.kyoto_wikipedia import iter_documents
    from manabi_sentence_db.snapshot import verify_snapshot

    manifest = verify_snapshot(snapshot / "manifest.json")
    wanted = {name for name, _ in pairs}
    stats = Counter()
    found = set()
    for raw in iter_documents(manifest, snapshot, stats=stats):
        if raw["native_id"] not in wanted:
            continue
        document = canonical_document(raw, manifest, stats, {"sexual-content"})
        if document is None:
            continue
        for occurrence in document["sentences"]:
            key = document["native_id"], occurrence["native_id"]
            if key in pairs:
                check_admission(document, occurrence, pairs[key])
                found.add(key)
    if found != pairs.keys():
        raise ValueError(f"Sentence DB did not admit the requested IDs: {sorted(pairs.keys() - found)}")


def select(snapshot, keys):
    if blocked := set(keys).intersection(EXCLUSIONS):
        raise ValueError(f"Excluded Kyoto translations: {sorted(blocked)}")
    pairs = read_selected(snapshot, keys)
    normalized = {key: example for key, example in pairs.items() if "sentenceDB" in example["provenance"]}
    if publisher_xml := pairs.keys() - normalized.keys():
        from manabi_sentence_db import kyoto_wikipedia

        decisions = reviewed_links(Path(kyoto_wikipedia.__file__).with_name(REVIEW_FILE.name))
        if blocked := publisher_xml & decisions.keys():
            raise ValueError(f"Withheld Kyoto translations: {sorted(blocked)}")
    if normalized:
        verify_admission(snapshot, normalized)
    return [pairs[key] for key in keys]


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("ids", nargs="+", metavar="CLT/CLT01308.xml:7")
    args = parser.parse_args()
    keys = [tuple(item.rsplit(":", 1)) for item in args.ids]
    if any(len(key) != 2 for key in keys) or len(set(keys)) != len(keys):
        parser.error("Provide unique member:sentence IDs")
    try:
        examples = select(args.snapshot.resolve(strict=True), keys)
    except (OSError, ValueError, ImportError) as error:
        parser.error(str(error))
    # Dump each entry independently to avoid YAML aliases for shared article credits.
    for example in examples:
        print(yaml.safe_dump([example], allow_unicode=True, sort_keys=False, width=1000000), end="")


if __name__ == "__main__":
    main()
