"""Export human Japanese dialogue excerpts without inventing a translation."""
import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import re

import yaml

from sentence_shards import document_lines, verified_bytes

PROVIDER = "RealPersonaChat"
SOURCE = "realpersonachat-ja"
PROJECT = "https://github.com/nu-dialogue/real-persona-chat"
REVISION = "28d0b6b3865b29cabc26c230a2db37cdf315e937"
SNAPSHOT = "aa82827d3d2428ef5992610b7f653ee7942d22a1238df1a366dd04e9b0f8f165"
CATALOG = "6693e40d699efbd254b613694f89fa3eb37b144fad849dfa94c5036d575b9ca4"
CREDIT = ("Sanae Yamashita, Koji Inoue, Ao Guo, Shota Mochizuki, Tatsuya Kawahara, "
          "and Ryuichiro Higashinaka. RealPersonaChat (2023).")
LICENSE = {"id": "CC-BY-SA-4.0", "url": "https://creativecommons.org/licenses/by-sa/4.0/"}
NOTICE = "Selected Japanese dialogue excerpt. Sentence segmentation, NFC normalization and outer whitespace trimming."
AI_PREFIX = "AI translation: "
CREDIT_PAGE = "https://github.com/ManabiIO/manabi-grammar-db/blob/main/docs/realpersonachat.md"


def url(dialogue):
    return f"{PROJECT}/blob/{REVISION}/real_persona_chat/dialogues/{dialogue}.json"


def example(identifier, text, shard, line, occurrence):
    if not re.fullmatch(r"[0-9]{5}:[0-9]+(?::segment:[0-9]+:[0-9]+)?", identifier):
        raise ValueError(f"Invalid RealPersonaChat sentence ID {identifier}")
    dialogue = identifier.split(":")[0]
    return {
        "sentence": text, "sourceUrl": CREDIT_PAGE + "#dialogue-" + dialogue,
        "provenance": {
            "provider": PROVIDER,
            "original": {
                "language": "ja", "sentenceID": identifier, "url": url(dialogue),
                "publishedText": text, "publishedTextSHA256": hashlib.sha256(text.encode()).hexdigest(),
            },
            "license": dict(LICENSE), "attribution": CREDIT, "modifications": NOTICE,
            "sentenceDB": {"snapshotID": SNAPSHOT, "shard": shard, "line": line, "occurrenceID": occurrence},
        },
    }


def source_only(item):
    """Exclude only explicitly labeled local English from the publisher comparison."""
    if "translations" not in item and "translationOrigin" not in item:
        return item
    translations = item.get("translations", {})
    english = translations.get("en")
    if (item.get("translationOrigin") != "ai" or set(translations) != {"en"}
            or not isinstance(english, str) or not english.startswith(AI_PREFIX)
            or not english.removeprefix(AI_PREFIX).strip()):
        raise ValueError("RealPersonaChat English requires an explicit AI translation label and origin")
    return {key: value for key, value in item.items() if key not in {"translations", "translationOrigin"}}


def validate(example_row, target, context):
    p = example_row["provenance"]
    original, loc = p["original"], p["sentenceDB"]
    expected = example(original["sentenceID"], original["publishedText"],
                       loc["shard"], loc["line"], loc["occurrenceID"])
    if target != "ja" or source_only(example_row) != expected:
        raise ValueError(f"{context}: expected a credited RealPersonaChat excerpt")


def admitted(doc, shard, line, occurrence):
    dialogue = doc["native_id"]
    if not (doc["kind"] == "document" and doc["source_id"] == SOURCE and doc["snapshot_id"] == SNAPSHOT
            and doc["authorship"] == "human" and doc["language_origin"] == "original_japanese"
            and doc["content_type"] == "dialogue" and doc["language"] == "ja"
            and doc["license"] == LICENSE and doc["attribution"] == {"text": CREDIT, "url": PROJECT}
            and doc["url"] == url(dialogue) and doc["revision"] == {"id": REVISION, "url": doc["url"]}
            and doc["tags"] == ["conversation"] and not doc.get("content_flags")):
        raise ValueError(f"{shard}:{line}: expected a human, original Japanese conversation with publisher credits")
    matches = [s for s in doc["sentences"] if s["id"] == occurrence]
    if len(matches) != 1:
        raise ValueError(f"{shard}:{line}: expected a unique conversation occurrence")
    row = matches[0]
    result = example(f"{dialogue}:{row['native_id']}", row["text"], shard, line, occurrence)
    if (row["content_flags"] != [] or row["tags"] != [] or row["translations"] != []
            or row["text_sha256"] != result["provenance"]["original"]["publishedTextSHA256"]):
        raise ValueError(f"{occurrence}: flagged, tagged, translated or changed dialogue")
    return result


def select(build, keys):
    build = build.resolve(strict=True)
    catalog = json.loads(verified_bytes(build, "catalog.json", CATALOG))
    snapshots = [s for s in catalog["snapshots"] if s["source_id"] == SOURCE]
    if catalog["scope"] != "full" or len(snapshots) != 1 or snapshots[0]["snapshot_id"] != SNAPSHOT:
        raise ValueError("Unexpected RealPersonaChat snapshot")
    spec = snapshots[0]
    manifest = json.loads(verified_bytes(build, spec["manifest"], spec["manifest_sha256"]))
    source = manifest["source"]
    if not (manifest["mode"] == "full" and manifest["snapshot_id"] == SNAPSHOT
            and source["id"] == SOURCE and source["license"] == LICENSE
            and source["acquisition"]["revision"] == REVISION):
        raise ValueError("Unexpected RealPersonaChat manifest or license")
    shards = {s["path"]: s for s in catalog["shards"] if s["source_id"] == SOURCE and s["language"] == "ja"}
    grouped = defaultdict(list)
    for shard, line, occurrence in keys:
        if shard not in shards or type(line) is not int or not 1 <= line <= shards[shard]["documents"]:
            raise ValueError(f"Unknown RealPersonaChat shard or document line: {shard}:{line}")
        grouped[shard].append((line, occurrence))
    selected = {}
    for shard, requests in grouped.items():
        lines = document_lines(build, shard, shards[shard])
        for line, occurrence in requests:
            selected[shard, line, occurrence] = admitted(json.loads(lines[line - 1]), shard, line, occurrence)
    return [selected[key] for key in keys]


def examples(rows):
    return [e for _, _, _, d in rows for e in d.get("exampleSentences", ())
            if e.get("provenance", {}).get("provider") == PROVIDER]


def verify(rows, build):
    entries = examples(rows)
    if entries:
        locators = [e["provenance"]["sentenceDB"] for e in entries]
        keys = [(loc["shard"], loc["line"], loc["occurrenceID"]) for loc in locators]
        if [source_only(item) for item in entries] != select(build, keys):
            raise ValueError("RealPersonaChat selection disagrees with the pinned Sentence DB records")
    return len(entries)


def credits(rows):
    lines = ["# RealPersonaChat", "", CREDIT, "",
             f"The [publisher]({PROJECT}/tree/{REVISION}) licenses these conversations under "
             f"[CC BY-SA 4.0]({LICENSE['url']}). The excerpts retain that license.", "",
             NOTICE, "Only human conversations are included. The publisher supplies Japanese only.", "",
             "Manabi added the English translations using AI. They are marked as AI translations "
             "and shared under the same [CC BY-SA 4.0](https://creativecommons.org/licenses/by-sa/4.0/) license.", "",
             "Each ID starts with the dialogue number and zero-based utterance index. "
             "Optional segment offsets identify a sentence within the utterance.", ""]
    grouped = defaultdict(set)
    for item in examples(rows):
        identifier = item["provenance"]["original"]["sentenceID"]
        grouped[identifier.split(":")[0]].add(identifier)
    for dialogue, identifiers in sorted(grouped.items()):
        lines += [f"## Dialogue {dialogue}", "", f"[Original dialogue]({url(dialogue)})", ""]
        lines += [f"- `{identifier}`" for identifier in sorted(identifiers)] + [""]
    return "\n".join(lines)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path)
    parser.add_argument("ids", nargs="+", metavar="SHARD:LINE:OCCURRENCE")
    args = parser.parse_args()
    try:
        keys = [(shard, int(line), occurrence) for shard, line, occurrence in
                (item.rsplit(":", 2) for item in args.ids)]
        results = select(args.build, keys)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    for item in results:
        print(yaml.safe_dump([item], allow_unicode=True, sort_keys=False, width=1000000), end="")


if __name__ == "__main__":
    main()
