"""Export directly linked, credited Tatoeba records from the pinned Sentence DB build."""
import argparse
from collections import defaultdict
import json
from pathlib import Path
import re

import yaml

import tanaka

from local_translation import AI_PREFIX
from sentence_shards import document_lines
from tatoeba_reviews import review_metadata
from verify_sentence_db import LICENSE_URL, cited_pairs, read_catalog, verify_pair


def citation(row, credit, language):
    match = re.fullmatch(r"Tatoeba contributors, sentence \d+ \(current owner: (.+)\)",
                         credit["attribution"]["text"])
    if match:
        attribution = {"currentOwner": match[1]}
    elif (language == "ja" and row["native_id"] in tanaka.PAIRS and "Tanaka Corpus" in row.get("tags", [])
          and credit["attribution"]["text"] == tanaka.credit(row["native_id"])["attribution"]):
        attribution = tanaka.credit(row["native_id"])
    else:
        raise ValueError(f"No current owner for Tatoeba sentence {row['native_id']}")
    return {
        "language": language, "sentenceID": row["native_id"], **attribution,
        "url": credit["attribution"]["url"], "publishedText": row["text"],
        "publishedTextSHA256": row["text_sha256"],
    }


def pair(document, occurrence, english, snapshot, shard, line):
    example = {
        "sentence": occurrence["text"], "translations": {"en": english["text"]},
        "translationOrigin": "source-unknown",
        "provenance": {
            "provider": "Tatoeba",
            "original": citation(occurrence, document, "ja"),
            "translation": citation(english, english, "en"),
            "translationRelation": "direct",
            "license": {"id": "CC BY 2.0 FR", "url": LICENSE_URL},
            "sentenceDB": {
                "snapshotID": snapshot, "shard": shard, "line": line,
                "occurrenceID": occurrence["id"], "translationID": english["id"],
            },
        },
    }
    if review := review_metadata(example["provenance"], f"{shard}:{line}"):
        example.update(translationOrigin="human-reviewed", translationEvidence=review["evidence"])
        example["provenance"]["attribution"] = review["attribution"]
    verify_pair(document, example, snapshot, f"{shard}:{line}")
    return example


def original(document, occurrence, snapshot, shard, line, english):
    """An AI translation is local. Only the Japanese sentence has a publisher record."""
    item = {
        "sentence": occurrence["text"], "translations": {"en": AI_PREFIX + english},
        "translationOrigin": "ai",
        "provenance": {
            "provider": "Tatoeba", "original": citation(occurrence, document, "ja"),
            "translationRelation": "original-only",
            "license": {"id": "CC BY 2.0 FR", "url": LICENSE_URL},
            "sentenceDB": {
                "snapshotID": snapshot, "shard": shard, "line": line, "occurrenceID": occurrence["id"],
            },
        },
    }
    verify_pair(document, item, snapshot, f"{shard}:{line}")
    return item


def select(build, keys, *, ai_english=None):
    build = build.resolve(strict=True)
    snapshot, shards = read_catalog(build)
    by_shard = defaultdict(list)
    for key in keys:
        shard, line, ja, en = key
        if shard not in shards or not 1 <= line <= shards[shard]["documents"]:
            raise ValueError(f"Unknown Tatoeba shard or document line: {shard}:{line}")
        by_shard[shard].append(key)
    selected = {}
    for shard, requests in by_shard.items():
        lines = document_lines(build, shard, shards[shard])
        for key in requests:
            _, line, ja, en = key
            document = json.loads(lines[line - 1])
            if en is None:
                matches = [occ for occ in document["sentences"] if occ["native_id"] == ja]
                if len(matches) != 1 or not ai_english or not ai_english.strip() or len(keys) != 1:
                    raise ValueError("Supply one Japanese ID and its AI English wording")
                selected[key] = original(document, matches[0], snapshot, shard, line, ai_english)
                continue
            matches = [(occ, tr) for occ in document["sentences"] if occ["native_id"] == ja
                       for tr in occ["translations"] if tr["native_id"] == en and tr["language"] == "en"]
            if len(matches) != 1:
                raise ValueError(f"Expected one Japanese–English pair for {key}")
            selected[key] = pair(document, *matches[0], snapshot, shard, line)
    examples = [selected[key] for key in keys]
    cited_pairs([("ja", "", 1, {"ruleID": "selection", "exampleSentences": examples})], snapshot, shards)
    return examples


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("ids", nargs="+", metavar="SHARD:LINE:JA_ID:EN_ID")
    parser.add_argument("--ai-english", help="local English for one SHARD:LINE:JA_ID with no linked translation")
    args = parser.parse_args()
    try:
        if args.ai_english is not None:
            keys = [(shard, int(line), ja, None) for shard, line, ja in
                    (value.rsplit(":", 2) for value in args.ids)]
        else:
            keys = [(shard, int(line), ja, en) for shard, line, ja, en in
                    (value.rsplit(":", 3) for value in args.ids)]
        if len(set(keys)) != len(keys):
            parser.error("Provide unique selections")
        examples = select(args.build, keys, ai_english=args.ai_english)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    for example in examples:
        print(yaml.safe_dump([example], allow_unicode=True, sort_keys=False, width=1000000), end="")


if __name__ == "__main__":
    main()
