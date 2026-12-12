"""Project the pinned Sentence DB TALPCo snapshot, keeping the original paired rows."""
import argparse
import hashlib
import json
from pathlib import Path
import re
import unicodedata

import yaml


REVISION = "eb4746249830e2c0a8b192a464a74616da3e0453"
SNAPSHOT = "e52c8e41465c1b579891e7cc8535c9151818a4c527c81dfdeed4989a1390b7af"
MANIFEST_SHA256 = "4dded94e53b4e788f282f2fed91bf7ce9e92dd65957326c7dc83a81ec05c291f"
PROJECT = "https://github.com/matbahasa/TALPCo"
EVIDENCE = "https://www.anlp.jp/proceedings/annual_meeting/2018/pdf_dir/C3-5.pdf"
CREDIT = "Nomoto, Hiroki, Kenji Okano, David Moeljadi and Hideo Sawada (2018). TUFS Asian Language Parallel Corpus (TALPCo)."
NOTICE = "Original British English. NFC normalization and edge whitespace trimming. Japanese bunsetsu annotation spaces removed."
CREDIT_PAGE = "https://github.com/ManabiIO/manabi-grammar-db/blob/main/docs/talpco.md"
LICENSE = {"id": "CC-BY-4.0", "url": "https://creativecommons.org/licenses/by/4.0/"}


def cited_pair(identifier, line, japanese, english):
    """The snapshot's two immutable text files use identical row IDs and order."""
    if not re.fullmatch(r"[1-9][0-9]*", identifier) or type(line) is not int or not 1 <= line <= 1372:
        raise ValueError("Invalid TALPCo publisher ID or line")

    def citation(language, text, code):
        return {
            "language": language, "sentenceID": identifier,
            "url": f"{PROJECT}/blob/{REVISION}/{code}/data_{code}.txt#L{line}",
            "publishedText": text,
            "publishedTextSHA256": hashlib.sha256(text.encode()).hexdigest(),
        }

    return {
        "sentence": unicodedata.normalize("NFC", japanese.replace(" ", "")).strip(),
        "translations": {"en": unicodedata.normalize("NFC", english).strip()},
        "translationOrigin": "human",
        "translationEvidence": EVIDENCE,
        "sourceUrl": CREDIT_PAGE,
        "provenance": {
            "provider": "TALPCo",
            "original": citation("ja", japanese, "jpn"),
            "translation": citation("en", english, "eng"),
            "translationRelation": "direct",
            "license": dict(LICENSE),
            "attribution": CREDIT, "modifications": NOTICE,
            "sentenceDB": {"snapshotID": SNAPSHOT, "line": line},
        },
    }


def validate_talpco(example, target, context):
    provenance = example["provenance"]
    original = provenance["original"]
    expected = cited_pair(original["sentenceID"], provenance["sentenceDB"]["line"],
                          original["publishedText"], provenance["translation"]["publishedText"])
    if target != "ja" or example != expected:
        raise ValueError(f"{context}: TALPCo wording, citation or human translation evidence mismatch")


def checked_bytes(snapshot, name, pin):
    path = (snapshot / name).resolve(strict=True)
    if path.parent != snapshot or not path.is_file():
        raise ValueError(f"Invalid TALPCo snapshot path: {name}")
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != pin:
        raise ValueError(f"{name}: TALPCo SHA-256 mismatch")
    return data


def read_pairs(snapshot):
    snapshot = Path(snapshot).resolve(strict=True)
    manifest = json.loads(checked_bytes(snapshot, "manifest.json", MANIFEST_SHA256))
    source = manifest["source"]
    if (manifest["snapshot_id"] != SNAPSHOT or source["id"] != "talpco-ja"
            or source["acquisition"]["version"] != REVISION or source["license"] != LICENSE):
        raise ValueError("Unexpected TALPCo source or license")
    files = {f["role"]: checked_bytes(snapshot, f["path"], f["sha256"]).decode().splitlines()
             for f in manifest["files"]}
    result = {}
    for line, (ja, en) in enumerate(zip(files["talpco-ja"], files["talpco-en"], strict=True), 1):
        identifier, japanese = ja.split("\t")
        en_id, english = en.split("\t")
        if identifier != en_id or identifier in result:
            raise ValueError(f"Misaligned TALPCo row at line {line}")
        result[identifier] = cited_pair(identifier, line, japanese, english)
    if len(result) != source["acquisition"]["pair_count"]:
        raise ValueError("TALPCo row count mismatch")
    return result


def verify_talpco(rows, snapshot):
    selected = [(data["ruleID"], example) for _, _, _, data in rows
                for example in data.get("exampleSentences", ())
                if example.get("provenance", {}).get("provider") == "TALPCo"]
    if not selected:
        return 0
    if snapshot is None:
        raise ValueError("TALPCo examples require --talpco-snapshot pointing to the pinned Sentence DB snapshot")
    pairs = read_pairs(snapshot)
    for rule, example in selected:
        identifier = example["provenance"]["original"]["sentenceID"]
        if pairs.get(identifier) != example:
            raise ValueError(f"{rule}: TALPCo pair {identifier} disagrees with the pinned snapshot")
    return len(selected)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("ids", nargs="+", help="exact publisher IDs selected for one grammar sense")
    args = parser.parse_args()
    try:
        pairs = read_pairs(args.snapshot)
        selected = [pairs[identifier] for identifier in args.ids]
    except (OSError, KeyError, ValueError) as error:
        parser.error(str(error))
    print(yaml.safe_dump(selected, sort_keys=False, allow_unicode=True, width=1000), end="")


if __name__ == "__main__":
    main()
