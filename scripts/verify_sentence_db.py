"""Check Tatoeba, TALPCo and NICT Kyoto examples against pinned local Sentence DB inputs."""

import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import re

from talpco_examples import verify_talpco
from kyoto_examples import credits, verify_kyoto
from content import ROOT, collect_rows, example_digest, validate_source_content


CATALOG_SHA256 = "d2aa5f7ad7c8cfb8c9f4e44738a4cbae61418c60f9991c54adf75b142ae47c4e"
SOURCE_ID = "tatoeba-ja"
LICENSE_ID = "CC-BY-2.0-FR"
LICENSE_URL = "https://creativecommons.org/licenses/by/2.0/fr/"
LICENSE = {"id": LICENSE_ID, "url": LICENSE_URL}


def verified_bytes(build, member, expected_sha256):
    path = (build / member).resolve(strict=True)
    if not path.is_relative_to(build) or not path.is_file():
        raise ValueError(f"{member}: expected a regular file inside the Sentence DB build")
    data = path.read_bytes()
    if hashlib.sha256(data).hexdigest() != expected_sha256:
        raise ValueError(f"{member}: Sentence DB SHA-256 mismatch")
    return data


def read_catalog(build):
    catalog = json.loads(verified_bytes(build, "catalog.json", CATALOG_SHA256))
    if catalog.get("schema_version") != 1 or catalog.get("scope") != "full":
        raise ValueError("Expected the full version 1 Sentence DB catalog")
    snapshots = [snapshot for snapshot in catalog["snapshots"] if snapshot["source_id"] == SOURCE_ID]
    if len(snapshots) != 1 or snapshots[0]["mode"] != "full":
        raise ValueError(f"Expected exactly one full {SOURCE_ID} snapshot in the Sentence DB catalog")
    snapshot = snapshots[0]
    snapshot_id = snapshot["snapshot_id"]
    manifest = json.loads(verified_bytes(build, snapshot["manifest"], snapshot["manifest_sha256"]))
    source = manifest["source"]
    if (
        manifest.get("snapshot_id") != snapshot_id or manifest.get("source_id") != SOURCE_ID
        or manifest.get("mode") != "full" or source.get("id") != SOURCE_ID
        or source.get("adapter") != "tatoeba" or source.get("language") != "ja"
        or source.get("license") != LICENSE
    ):
        raise ValueError(f"{snapshot['manifest']}: source, license or snapshot identity disagrees with the pinned build")
    shards = {
        item["path"]: item for item in catalog["shards"]
        if item["source_id"] == SOURCE_ID and item["language"] == "ja"
    }
    return snapshot_id, shards


def cited_pairs(rows, snapshot_id, shards):
    pairs = defaultdict(list)
    for language, _, _, data in rows:
        for index, example in enumerate(data.get("exampleSentences", ()), start=1):
            provenance = example.get("provenance", {})
            if provenance.get("provider") != "Tatoeba":
                continue
            context = f"{data['ruleID']} example {index}"
            locator = provenance.get("sentenceDB")
            if not locator:
                raise ValueError(f"{context}: Tatoeba citation requires a provenance.sentenceDB locator")
            if locator.get("snapshotID") != snapshot_id:
                raise ValueError(f"{context}: sentenceDB.snapshotID does not match the pinned snapshot")
            shard = locator.get("shard")
            if shard not in shards:
                raise ValueError(f"{context}: sentenceDB.shard is not listed for {SOURCE_ID} in the pinned catalog")
            line = locator.get("line")
            if type(line) is not int or not 1 <= line <= shards[shard]["documents"]:
                raise ValueError(f"{context}: sentenceDB.line must be a valid 1-based document line")
            for field, prefix in (("occurrenceID", "sent_"), ("translationID", "tr_")):
                if not re.fullmatch(f"{prefix}[0-9a-f]{{32}}", locator.get(field, "")):
                    raise ValueError(f"{context}: invalid sentenceDB.{field}")
            if (
                language != "ja" or provenance["original"]["language"] != "ja"
                or provenance["translation"]["language"] != "en" or provenance["translationRelation"] != "direct"
            ):
                raise ValueError(f"{context}: expected a direct Japanese–English Tatoeba pair")
            if example.get("translationOrigin", "source-unknown") != "source-unknown":
                raise ValueError(f"{context}: direct links only support translationOrigin source-unknown")
            declared_license = provenance["license"]
            if declared_license["id"] not in {LICENSE_ID, "CC BY 2.0 FR"} or declared_license["url"] != LICENSE_URL:
                raise ValueError(f"{context}: Tatoeba citations require the CC BY 2.0 France license")
            pairs[shard].append((line, context, example))
    return pairs


def select_record(records, record_id, context, field):
    matches = [record for record in records if record.get("id") == record_id]
    if len(matches) != 1:
        raise ValueError(f"{context}: sentenceDB.{field} does not identify one record at its cited line")
    return matches[0]


def verify_wording(row, citation, displayed_text, context, field):
    if row.get("native_id") != citation["sentenceID"]:
        raise ValueError(f"{context}: {field} native sentence ID disagrees with the citation")
    digest = hashlib.sha256(displayed_text.encode("utf-8")).hexdigest()
    if (
        row.get("text") != displayed_text or citation["publishedText"] != displayed_text
        or row.get("text_sha256") != digest or citation["publishedTextSHA256"] != digest
    ):
        raise ValueError(f"{context}: {field} wording or SHA-256 disagrees with the citation")


def verify_credit(row, row_url, citation, context, field):
    native_id = citation["sentenceID"]
    url = f"https://tatoeba.org/en/sentences/show/{native_id}"
    owner = citation.get("currentOwner")
    if not owner or not owner.strip():
        raise ValueError(f"{context}: {field} current owner must be stated in the citation")
    expected = {"text": f"Tatoeba contributors, sentence {native_id} (current owner: {owner})", "url": url}
    if row.get("attribution") != expected or citation["url"] != url or row_url != url:
        raise ValueError(f"{context}: {field} current owner attestation or source URL disagrees with the citation")
    if row.get("license") != LICENSE:
        raise ValueError(f"{context}: {field} source record must carry the CC BY 2.0 France license and URL")


# Tatoeba community tags are separate from the importer’s content flags.
# Unknown tags require review before they can enter the public selection.
REVIEWED_TAGS = frozenset({
    "Tanaka Corpus", "OK", "male", "female", "colloquial", "Classical Japanese (Bungo)",
    "style:classical-construction",
})


def verify_pair(document, example, snapshot_id, context):
    provenance = example["provenance"]
    locator = provenance["sentenceDB"]
    original, translation = provenance["original"], provenance["translation"]
    if (
        document.get("kind") != "document" or document.get("source_id") != SOURCE_ID
        or document.get("language") != "ja" or document.get("snapshot_id") != snapshot_id
        or document.get("native_id") != original["sentenceID"]
    ):
        raise ValueError(f"{context}: cited line does not identify the expected Japanese source document")
    occurrence = select_record(document["sentences"], locator["occurrenceID"], context, "occurrenceID")
    linked = select_record(occurrence["translations"], locator["translationID"], context, "translationID")
    if linked.get("language") != "en" or linked.get("alignment") != "direct-link":
        raise ValueError(f"{context}: cited translation must be an English direct-link on the Japanese occurrence")
    if occurrence.get("content_flags") != [] or document.get("content_flags", []) != [] or linked.get("content_flags", []) != []:
        raise ValueError(f"{context}: cited Sentence DB pair has content flags or lacks an occurrence flag record")

    for record in (document, occurrence, linked):
        tags = record.get("tags", [])
        if not isinstance(tags, list) or any(not isinstance(tag, str) or tag not in REVIEWED_TAGS for tag in tags):
            raise ValueError(f"{context}: unreviewed Sentence DB tags {tags!r}")

    verify_wording(occurrence, original, example["sentence"], context, "Japanese")
    verify_wording(linked, translation, example["translations"]["en"], context, "English")
    verify_credit(document, document.get("url"), original, context, "Japanese")
    verify_credit(linked, linked.get("source_url"), translation, context, "English")


def verify_sentence_db(build, root=ROOT, *, rows=None):
    build = Path(build).resolve(strict=True)
    snapshot_id, shards = read_catalog(build)
    pairs = cited_pairs(collect_rows(root) if rows is None else rows, snapshot_id, shards)
    for shard, citations in sorted(pairs.items()):
        spec = shards[shard]
        contents = verified_bytes(build, shard, spec["sha256"])
        lines = contents.removesuffix(b"\n").split(b"\n")
        if len(lines) != spec["documents"]:
            raise ValueError(f"{shard}: document count disagrees with the pinned catalog")
        for line, context, example in citations:
            verify_pair(json.loads(lines[line - 1]), example, snapshot_id, f"{context} ({shard}:{line})")
    return {"snapshotID": snapshot_id, "pairs": sum(map(len, pairs.values())), "shards": len(pairs)}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path, help="local Sentence DB build directory with the pinned catalog.json")
    parser.add_argument("--talpco-snapshot", type=Path, default=None,
                        help="TALPCo snapshot directory (defaults to the sibling Sentence DB data tree)")
    parser.add_argument("--kyoto-snapshot", type=Path, help="full wikipedia-kyoto-ja Sentence DB snapshot")
    output = parser.add_mutually_exclusive_group()
    output.add_argument("--print-kyoto-credits", action="store_true", help="emit the verified Kyoto attribution page")
    output.add_argument("--print-lock", action="store_true", help="print just the verified example digest for offline builds")
    args = parser.parse_args()
    try:
        rows = validate_source_content(collect_rows(ROOT))
        result = verify_sentence_db(args.build, rows=rows)
        snapshot = args.talpco_snapshot or args.build.resolve().parent.parent / "snapshots/talpco-eb474624-20261031"
        talpco_count = verify_talpco(rows, snapshot)
        kyoto = args.kyoto_snapshot or args.build.resolve().parent.parent / "snapshots/wikipedia-kyoto-ja"
        kyoto_count = verify_kyoto(rows, kyoto)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    if args.print_kyoto_credits:
        print(credits(rows), end="")
        return
    if args.print_lock:
        print(example_digest(rows))
        return
    print(f"Verified {kyoto_count} Kyoto pairs against the pinned NICT final translations and article credits.")
    print(f"Verified {talpco_count} TALPCo pairs against the pinned Japanese and British English files.")
    print(f"Verified {result['pairs']} Tatoeba pairs across {result['shards']} shards in snapshot {result['snapshotID']}.")


if __name__ == "__main__":
    main()
