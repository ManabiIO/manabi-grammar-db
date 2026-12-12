"""Export complete crowdwritten verbal responses from a pinned Yahoo VFD snapshot."""
import argparse
from collections import Counter
import csv
import hashlib
import io
import json
from pathlib import Path
import unicodedata
import zipfile

import yaml

from local_translation import source_only
from sentence_shards import verified_bytes

PROVIDER = "Yahoo VFD"
SOURCE = "yahoo-vfd-ja"
SNAPSHOT = "a234a1a4f683e404e2ea35deb246bf6c248fa932624eba7c11dfbca014fa1ec8"
ARCHIVE = "d8f90ac159383813da5a79ead1883548356cc97f33fef0cd11a2cc0e737b17d3"
REVISION = "5cb774f44d8fa64e288cbb9b8e96c7aa5959ad62"
PUBLISHER = "https://github.com/yahoojapan/VFD-Dataset"
PAPER = "https://aclanthology.org/2020.emnlp-main.267/"
LICENSE = {"id": "CC-BY-4.0", "url": "https://creativecommons.org/licenses/by/4.0/"}
CREDIT = ("VFD Dataset: Hisashi Kamezawa, Noriki Nishida, Nobuyuki Shimizu, Takashi Miyazaki and "
          "Hideki Nakayama (EMNLP 2020), Yahoo Japan Corporation and contributing crowdworkers. "
          "Spoken Japanese selected and segmented by Manabi Sentence DB. Images, gaze annotations "
          "and non-verbal action descriptions are not included.")
CREDIT_PAGE = "https://github.com/ManabiIO/manabi-grammar-db/blob/main/docs/vfd.md"
HEADER = ["utterance", "image_path", "gf_id", "verbal_response", "non_verbal_response"]


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def response(number, line, text):
    if (type(number) is not int or not 1 <= number <= 314895 or type(line) is not int or line <= number
            or not text.strip() or text.strip().lower() == "x"):
        raise ValueError("Invalid VFD verbal response")
    occurrence = "sent_" + digest([SOURCE, f"row-{number}", "verbal_response"])[:32]
    return {
        "sentence": unicodedata.normalize("NFC", text.strip()), "sourceUrl": CREDIT_PAGE,
        "provenance": {
            "provider": PROVIDER,
            "original": {
                "language": "ja", "sentenceID": str(number),
                "url": f"{PUBLISHER}/blob/{REVISION}/vfd.tsv#L{line}",
                "publishedText": text, "publishedTextSHA256": hashlib.sha256(text.encode()).hexdigest(),
            },
            "license": dict(LICENSE), "attribution": CREDIT,
            "modifications": "Selected verbal response. NFC normalization and outer whitespace trimming.",
            "sentenceDB": {"snapshotID": SNAPSHOT, "line": line, "field": "verbal_response", "occurrenceID": occurrence},
        },
    }


def validate(item, language, context):
    p = item["provenance"]
    original = p["original"]
    expected = response(int(original["sentenceID"]), p["sentenceDB"]["line"], original["publishedText"])
    if language != "ja" or source_only(item) != expected:
        raise ValueError(f"{context}: VFD wording, response field or credit mismatch")


def selected_rows(stream, wanted):
    reader = csv.reader(stream, delimiter="\t", strict=True)
    if next(reader, None) != HEADER:
        raise ValueError("Unexpected VFD publisher columns")
    result = {}
    line = reader.line_num + 1
    for number, fields in enumerate(reader, 1):
        if number in wanted:
            if len(fields) != len(HEADER):
                raise ValueError(f"Invalid VFD row {number}")
            result[number] = response(number, line, fields[HEADER.index("verbal_response")])
        if len(result) == len(wanted):
            break
        line = reader.line_num + 1
    if result.keys() != wanted:
        raise ValueError("Missing VFD response")
    return result


def read_selected(snapshot, wanted):
    snapshot = snapshot.resolve(strict=True)
    manifest = json.loads((snapshot / "manifest.json").read_bytes())
    keys = ("schema_version", "source_id", "source_config_sha256", "mode", "upstream_date", "request", "files")
    if (manifest.get("snapshot_id") != SNAPSHOT or digest({k: manifest.get(k) for k in keys}) != SNAPSHOT
            or digest(manifest.get("source")) != manifest.get("source_config_sha256")):
        raise ValueError("Unexpected VFD snapshot")
    data = verified_bytes(snapshot, "yahoo-vfd.zip", ARCHIVE)
    with zipfile.ZipFile(io.BytesIO(data)) as archive:
        with archive.open(f"VFD-Dataset-{REVISION}/vfd.tsv") as file:
            return selected_rows(io.TextIOWrapper(file, encoding="utf-8", newline=""), wanted)


def verify(rows, snapshot):
    items = [e for _, _, _, data in rows for e in data.get("exampleSentences", ())
             if e.get("provenance", {}).get("provider") == PROVIDER]
    if items:
        keys = [int(e["provenance"]["original"]["sentenceID"]) for e in items]
        records = read_selected(snapshot, set(keys))
        if any(source_only(e) != records[key] for e, key in zip(items, keys, strict=True)):
            raise ValueError("VFD selection differs from the pinned publisher response")
    return len(items)


def select(snapshot, numbers):
    # Only the importer requires the sibling Sentence DB environment.
    from manabi_sentence_db.build import canonical_document
    from manabi_sentence_db.snapshot import verify_snapshot
    from manabi_sentence_db.vfd import iter_documents

    manifest = verify_snapshot(snapshot / "manifest.json")
    records = read_selected(snapshot, set(numbers))
    remaining = {f"row-{n}": n for n in numbers}
    stats = Counter()
    for raw in iter_documents(manifest, snapshot, stats=stats):
        if raw["native_id"] not in remaining:
            continue
        doc = canonical_document(raw, manifest, stats, {"sexual-content"})
        if not doc:
            continue
        item = records[remaining[raw["native_id"]]]
        p = item["provenance"]
        matches = [s for s in doc["sentences"] if s["id"] == p["sentenceDB"]["occurrenceID"]]
        if (doc["source_id"] != SOURCE or doc["snapshot_id"] != SNAPSHOT or doc["authorship"] != "human"
                or doc["language_origin"] != "original_japanese" or doc["url"] != p["original"]["url"]
                or doc["license"] != LICENSE or doc["attribution"] != {"text": CREDIT, "url": PAPER}
                or len(matches) != 1 or matches[0]["native_id"] != "verbal_response"
                or matches[0]["tags"] != ["role:verbal-response"] or matches[0]["content_flags"]
                or matches[0]["translations"] or matches[0]["text"] != item["sentence"]):
            raise ValueError(f"Expected one complete admitted VFD response at {raw['native_id']}")
        del remaining[raw["native_id"]]
        if not remaining:
            break
    if remaining:
        raise ValueError(f"Sentence DB excluded VFD rows {sorted(remaining)}")
    return [records[n] for n in numbers]


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("snapshot", type=Path)
    parser.add_argument("rows", type=int, nargs="+")
    args = parser.parse_args()
    try:
        records = select(args.snapshot.resolve(strict=True), args.rows)
    except (OSError, ValueError, ImportError) as error:
        parser.error(str(error))
    for record in records:
        print(yaml.safe_dump([record], allow_unicode=True, sort_keys=False, width=100000), end="")
