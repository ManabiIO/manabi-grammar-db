"""Select professional Japanese translations and original English from Sentence DB's AMI build."""
import argparse
import hashlib
import json
from pathlib import Path
import re

import yaml

from sentence_shards import document_lines

PROVIDER = "AMI Meeting Parallel Corpus"
PROJECT = "https://github.com/tsuruoka-lab/AMI-Meeting-Parallel-Corpus"
REVISION = "3f72877bf50b8ca83df79eb8d729e2dd5d79bea5"
SNAPSHOT = "e44396f500c867e61aa7a8c6f4d80fa09b67db4d5d3332a2e0d429d3c17e9b8b"
SHARD = "jsonl/ja/ami-meeting-ja/000000.jsonl"
SPEC = {"sha256": "176673f1cdc34363f42731386c699402bf57a0f1b83218d137253820f1cdf3bd", "documents": 40}
LICENSE = {"id": "CC-BY-4.0", "url": "https://creativecommons.org/licenses/by/4.0/"}
NOTICE = "Manabi selected paired turns, normalized NFC and trimmed edge whitespace."
CREDIT = (
    "AMI Meeting Parallel Corpus © 2020 The University of Tokyo. Matīss Rikters, Ryokan Ri, Tong Li "
    "and Toshiaki Nakazawa (2020), Document-aligned Japanese-English Conversation Parallel Corpus, WMT 2020. "
    "Original English transcripts by the AMI Meeting Corpus contributors (https://groups.inf.ed.ac.uk/ami/corpus/). "
    "CC BY 4.0. " + NOTICE
)


def cited_pair(split, line, meeting, turn, occurrence_id, translation_id, japanese, english):
    if (split not in {"train", "dev", "test"} or not re.fullmatch(r"[A-Z]{2}[0-9]{4}[a-z]?", meeting)
            or not re.fullmatch(r"[1-9][0-9]*", turn)):
        raise ValueError("Invalid AMI split, meeting or turn")
    url = f"{PROJECT}/blob/{REVISION}/{split}.json"

    def citation(language, text):
        return {
            "language": language, "sentenceID": turn, "url": url, "publishedText": text,
            "publishedTextSHA256": hashlib.sha256(text.encode()).hexdigest(),
        }

    return {
        "sentence": japanese, "translations": {"en": english}, "translationOrigin": "human-original",
        "translationEvidence": f"{PROJECT}/blob/{REVISION}/README.md",
        "sourceUrl": url,
        "provenance": {
            "provider": PROVIDER, "original": citation("en", english), "translation": citation("ja", japanese),
            "translationRelation": "english-original", "license": dict(LICENSE),
            "attribution": CREDIT, "modifications": NOTICE,
            "sentenceDB": {
                "snapshotID": SNAPSHOT, "shard": SHARD, "line": line, "split": split, "meetingID": meeting,
                "occurrenceID": occurrence_id, "translationID": translation_id, "reviewState": "unreviewed",
            },
        },
    }


def validate(example, target, context):
    provenance = example["provenance"]
    loc = provenance["sentenceDB"]
    expected = cited_pair(loc["split"], loc["line"], loc["meetingID"], provenance["original"]["sentenceID"],
                          loc["occurrenceID"], loc["translationID"], provenance["translation"]["publishedText"],
                          provenance["original"]["publishedText"])
    if target != "ja" or example != expected:
        raise ValueError(f"{context}: AMI wording, credits or translation direction mismatch")


def read_pairs(build):
    pairs = {}
    for number, line in enumerate(document_lines(Path(build).resolve(strict=True), SHARD, SPEC), 1):
        doc = json.loads(line)
        meeting = doc["native_id"]
        split, = [tag.removeprefix("split:") for tag in doc["tags"] if tag.startswith("split:")]
        if (doc["source_id"] != "ami-meeting-ja" or doc["snapshot_id"] != SNAPSHOT
                or doc["revision"]["id"] != REVISION or doc["language"] != "ja"
                or doc["authorship"] != "human" or doc["language_origin"] != "human_translation"
                or doc["license"] != LICENSE or doc["attribution"] != {
                    "text": CREDIT, "url": f"{PROJECT}/tree/{REVISION}"}):
            raise ValueError(f"{meeting}: unexpected AMI source or credit")
        for ja in doc["sentences"]:
            en, = ja["translations"]
            turn = ja["native_id"]
            key = f"{meeting}:{turn}"
            pair = cited_pair(split, number, meeting, turn, ja["id"], en["id"], ja["text"], en["text"])
            provenance = pair["provenance"]
            if (key in pairs or ja["generation"]["kind"] != "human" or ja["review_state"] != "unreviewed"
                    or "english:original-source" not in ja["tags"] or "translation:from-english" not in ja["tags"]
                    or en["native_id"] != f"{turn}:en-original" or en["language"] != "en" or en["alignment"] != "human"
                    or en["license"] != LICENSE or en["attribution"] != doc["attribution"]
                    or en["source_url"] != pair["sourceUrl"] or doc["url"] != pair["sourceUrl"]
                    or ja["text_sha256"] != provenance["translation"]["publishedTextSHA256"]
                    or en["text_sha256"] != provenance["original"]["publishedTextSHA256"]):
                raise ValueError(f"{key}: duplicate or inconsistent AMI pair")
            pairs[key] = pair
    return pairs


def verify(rows, build):
    selected = [(data["ruleID"], example) for *_, data in rows for example in data.get("exampleSentences", ())
                if example.get("provenance", {}).get("provider") == PROVIDER]
    if not selected:
        return 0
    pairs = read_pairs(build)
    for rule, example in selected:
        prov = example["provenance"]
        key = f'{prov["sentenceDB"]["meetingID"]}:{prov["original"]["sentenceID"]}'
        if pairs.get(key) != example:
            raise ValueError(f"{rule}: AMI pair {key} disagrees with the pinned Sentence DB build")
    return len(selected)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("turns", nargs="+", metavar="MEETING:TURN")
    args = parser.parse_args()
    try:
        pairs = read_pairs(args.build)
        selected = [pairs[key] for key in args.turns]
    except (KeyError, ValueError, OSError) as error:
        parser.error(str(error))
    print(yaml.safe_dump(selected, allow_unicode=True, sort_keys=False, width=1000), end="")
