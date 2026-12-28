"""Cross-check current grammar examples against Sentence DB review and release evidence."""
import argparse
import csv
import hashlib
import io
import json
from pathlib import Path
from zipfile import ZipFile

from content import public_catalog
import kyoto_examples as kyoto
import storybook_examples as storybooks
from select_kyoto import check_admission

# Sentence DB c11552e, tools/coverage-20261212.json and tools/review-holds-20261212.tsv.
RELEASE_SHA256 = "0329b2d3ab8cee8e4b98d872fb69492b692fda8d013305feed874c3589870ebe"
HOLDS_SHA256 = "cba0a9b5f02cd6ccf7088ea7a1adc7d99826b726ea4b03f81c5f0cbc7eae7271"
SOURCES = {
    "AMI Meeting Parallel Corpus": "ami-meeting-ja",
    "NICT Kyoto": "wikipedia-kyoto-ja", "Japanese Wikipedia": "wikipedia-ja",
    "Tatoeba": "tatoeba-ja", "TALPCo": "talpco-ja",
    "RealPersonaChat": "realpersonachat-ja", "Yahoo VFD": "yahoo-vfd-ja",
}


def sha(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def load_holds(path):
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != HOLDS_SHA256:
        raise ValueError("Unexpected Sentence DB review list SHA-256")
    reader = csv.DictReader(io.StringIO(raw.decode("utf-8")), delimiter="\t")
    return {(r["source_id"], r["ja_sha256"], r["en_sha256"]): f"{r['sample']}/{r['index']}" for r in reader}


def review_matches(rows, holds):
    """A pair hold applies only to the corresponding published English rendering."""
    matches = []
    checked = pairs = 0
    for *_, data in rows:
        for index, example in enumerate(data.get("exampleSentences", [])):
            provenance = example["provenance"]
            provider = provenance["provider"]
            source = (provenance["sentenceDB"]["sourceID"] if provider == storybooks.PROVIDER
                      else SOURCES[provider])
            japanese = sha(example["sentence"])
            checked += 1
            fields = {"japanese": "-"}
            if "translation" in provenance and example.get("translationOrigin") != "ai":
                fields["pair"] = sha(example["translations"]["en"])
                pairs += 1
            for scope, english in fields.items():
                hold = holds.get((source, japanese, english))
                if hold:
                    matches.append({"ruleID": data["ruleID"], "exampleIndex": index,
                                    "sourceID": source, "scope": scope, "hold": hold})
    return {"japanesePlacements": checked, "publishedPairs": pairs, "holds": matches}


def read_rows(archive, table, ids):
    selected = {}
    with archive.open(table + ".jsonl") as stream:
        for line in stream:
            row = json.loads(line)
            key = row["id"]
            if key in ids:
                if key in selected:
                    raise ValueError(f"Duplicate Kyoto {table} record: {key}")
                selected[key] = row
    if selected.keys() != ids:
        raise ValueError(f"Missing Kyoto {table} records: {sorted(ids - selected.keys())[:5]}")
    return selected


def verify_release(rows, path):
    """Check normalized occurrences and final translations, including excluded renderings."""
    examples = [example for _, _, example in kyoto.selections(rows)
                if "publisherXML" not in example["provenance"]]
    locations = [e["provenance"]["sentenceDB"] for e in examples]
    ids = [kyoto.translation_id(loc["occurrenceID"], e["provenance"]["original"]["sentenceID"])
           for e, loc in zip(examples, locations)]
    with path.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != RELEASE_SHA256:
            raise ValueError("Unexpected normalized Kyoto archive SHA-256")
        stream.seek(0)
        with ZipFile(stream) as archive:
            occurrences = read_rows(archive, "occurrences", {loc["occurrenceID"] for loc in locations})
            translations = read_rows(archive, "translations", set(ids))
            works = read_rows(archive, "works", {o["work_id"] for o in occurrences.values()})
            sentences = read_rows(archive, "sentences", {o["sentence_id"] for o in occurrences.values()})
    for example, loc, translation_id in zip(examples, locations, ids):
        occurrence = occurrences[loc["occurrenceID"]]
        translation = translations[translation_id]
        work = works[occurrence["work_id"]]
        sentence = sentences[occurrence["sentence_id"]]
        if (translation["occurrence_id"] != occurrence["id"] or translation["sentence_id"] != sentence["id"]
                or sentence["language"] != "ja" or sentence["text_sha256"] != sha(sentence["text"])
                or translation["text_sha256"] != sha(translation["text"])
                or translation["attribution"] != {"text": kyoto.NOTICE, "url": kyoto.HOME}
                or translation["source_url"] != kyoto.HOME or occurrence["tags"] != ["translation:final-checked"]):
            raise ValueError(f"Invalid Kyoto translation link: {occurrence['id']}")
        p = example["provenance"]
        key = p["article"]["member"], p["original"]["sentenceID"]
        if key in kyoto.EXCLUSIONS or p["translationRelation"] == "original-only":
            published = kyoto.pair(p["article"], key[1], p["original"]["publishedText"], translation["text"])
            if not kyoto.check_selection(key, published, example):
                raise ValueError(f"Invalid Kyoto exclusion: {key}")
            example = published
        check_admission(work, {**occurrence, "text": sentence["text"], "translations": [translation]}, example)
    return len(examples)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("holds", type=Path, help="Sentence DB tools/review-holds-20261212.tsv")
    parser.add_argument("--kyoto-reviews", type=Path, help="pinned Sentence DB kyoto_reviewed_links.json")
    parser.add_argument("--kyoto-release", type=Path, help="also check the pinned normalized Kyoto ZIP")
    args = parser.parse_args()
    try:
        holds = load_holds(args.holds)
        rows, _ = public_catalog()
        result = review_matches(rows, holds)
        decisions = kyoto.reviewed_links(args.kyoto_reviews or args.holds.resolve().parent.parent / kyoto.REVIEW_FILE)
        result["kyotoLinkDecisions"] = len(decisions)
        result["holds"].extend(kyoto.review_matches(rows, decisions))
        result["kyotoPublisherXMLPlacements"] = kyoto.publisher_xml_count(rows)
        if args.kyoto_release:
            result["verifiedKyotoPlacements"] = verify_release(rows, args.kyoto_release)
    except (OSError, ValueError, KeyError) as error:
        parser.error(str(error))
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 1 if result["holds"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
