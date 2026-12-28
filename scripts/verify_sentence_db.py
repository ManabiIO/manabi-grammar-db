"""Check examples against pinned local Sentence DB inputs."""

import argparse
from collections import defaultdict
import hashlib
import json
from pathlib import Path
import re

from local_translation import AI_PREFIX
import ami_examples as ami
import storybook_examples as storybooks
import tanaka
import realpersonachat as chat
import vfd_examples as vfd
import wikipedia_examples as wikipedia
from sentence_shards import document_lines, verified_bytes
from talpco_examples import verify_talpco
from tatoeba_reviews import validate_direct_translation
import kyoto_examples
from content import ROOT, collect_rows, example_digest, validate_source_content, validate_tatoeba_original


CATALOG_SHA256 = "d2aa5f7ad7c8cfb8c9f4e44738a4cbae61418c60f9991c54adf75b142ae47c4e"
SOURCE_ID = "tatoeba-ja"
LICENSE_ID = "CC-BY-2.0-FR"
LICENSE_URL = "https://creativecommons.org/licenses/by/2.0/fr/"
LICENSE = {"id": LICENSE_ID, "url": LICENSE_URL}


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
            if provenance.get("translationRelation") == "original-only":
                validate_tatoeba_original(example, language, context)
                if "translationID" in locator or not re.fullmatch("sent_[0-9a-f]{32}", locator.get("occurrenceID", "")):
                    raise ValueError(f"{context}: expected only the Japanese occurrence locator")
                pairs[shard].append((line, context, example))
                continue
            for field, prefix in (("occurrenceID", "sent_"), ("translationID", "tr_")):
                if not re.fullmatch(f"{prefix}[0-9a-f]{{32}}", locator.get(field, "")):
                    raise ValueError(f"{context}: invalid sentenceDB.{field}")
            if (
                language != "ja" or provenance["original"]["language"] != "ja"
                or provenance["translation"]["language"] != "en" or provenance["translationRelation"] != "direct"
            ):
                raise ValueError(f"{context}: expected a direct Japanese–English Tatoeba pair")
            validate_direct_translation(example, context)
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


# Both links for 9679009 omit the inference signaled by のことだから.
# Require re-review if the Japanese sentence or any part of the link set changes.
TATOEBA_EXCLUSIONS = {
    "9679009": ("0cfbc2d35b3f4168cdc719367e0e521eafca8c5bc13e5dea92f6ee2d12da13d2", {
        "6233986": "896f0da0f335be84afca6b42d966e87a047220baaffc4822c323ac7e4a123b82",
        "7167891": "d4d40de73c517803744990280dada3bc8e52bdfebf49353968a8e8ab0a796e1b",
    }),
}


def verify_excluded_links(occurrence, example, context):
    review = TATOEBA_EXCLUSIONS.get(occurrence["native_id"])
    links = occurrence["translations"]
    if review is None:
        if links != []:
            raise ValueError(f"{context}: expected a Japanese occurrence without published translations")
        return
    japanese, english = review
    if (occurrence["text_sha256"] != japanese or len(links) != len(english)
            or {link["native_id"] for link in links} != english.keys()):
        raise ValueError(f"{context}: Tatoeba exclusion needs review")
    for link in links:
        if (link["language"] != "en" or link["alignment"] != "direct-link"
                or link["text_sha256"] != english[link["native_id"]]
                or hashlib.sha256(link["text"].encode()).hexdigest() != link["text_sha256"]):
            raise ValueError(f"{context}: Tatoeba exclusion text mismatch")
        if example["translations"]["en"].removeprefix(AI_PREFIX).strip() == link["text"]:
            raise ValueError(f"{context}: excluded English cannot be relabeled as AI")


def verify_pair(document, example, snapshot_id, context):
    provenance = example["provenance"]
    locator = provenance["sentenceDB"]
    original = provenance["original"]
    if (
        document.get("kind") != "document" or document.get("source_id") != SOURCE_ID
        or document.get("language") != "ja" or document.get("snapshot_id") != snapshot_id
        or document.get("native_id") != original["sentenceID"]
    ):
        raise ValueError(f"{context}: cited line does not identify the expected Japanese source document")
    occurrence = select_record(document["sentences"], locator["occurrenceID"], context, "occurrenceID")
    records = [document, occurrence]
    if provenance["translationRelation"] == "original-only":
        verify_excluded_links(occurrence, example, context)
        records.extend(occurrence["translations"])
    else:
        if occurrence["native_id"] in TATOEBA_EXCLUSIONS:
            raise ValueError(f"{context}: excluded Tatoeba translation")
        linked = select_record(occurrence["translations"], locator["translationID"], context, "translationID")
        if linked.get("language") != "en" or linked.get("alignment") != "direct-link":
            raise ValueError(f"{context}: cited translation must be an English direct-link on the Japanese occurrence")
        records.append(linked)
    if occurrence.get("content_flags") != [] or any(record.get("content_flags", []) != [] for record in records):
        raise ValueError(f"{context}: cited Sentence DB pair has content flags or lacks an occurrence flag record")

    for record in records:
        tags = record.get("tags", [])
        if not isinstance(tags, list) or any(not isinstance(tag, str) or tag not in REVIEWED_TAGS for tag in tags):
            raise ValueError(f"{context}: unreviewed Sentence DB tags {tags!r}")

    verify_wording(occurrence, original, example["sentence"], context, "Japanese")
    if "corpusID" in original:
        if provenance["translationRelation"] != "direct" or "Tanaka Corpus" not in occurrence.get("tags", []):
            raise ValueError(f"{context}: expected a tagged Tanaka Corpus pair")
        tanaka.validate_pair(provenance)
        url = f"https://tatoeba.org/en/sentences/show/{original['sentenceID']}"
        if (document.get("attribution") != {"text": original["attribution"], "url": url}
                or document.get("url") != url or original["url"] != url or document.get("license") != LICENSE):
            raise ValueError(f"{context}: Tanaka Corpus credit, URL or license mismatch")
    else:
        verify_credit(document, document.get("url"), original, context, "Japanese")
    if provenance["translationRelation"] != "original-only":
        translation = provenance["translation"]
        verify_wording(linked, translation, example["translations"]["en"], context, "English")
        verify_credit(linked, linked.get("source_url"), translation, context, "English")


def verify_sentence_db(build, root=ROOT, *, rows=None):
    build = Path(build).resolve(strict=True)
    snapshot_id, shards = read_catalog(build)
    pairs = cited_pairs(collect_rows(root) if rows is None else rows, snapshot_id, shards)
    for shard, citations in sorted(pairs.items()):
        lines = document_lines(build, shard, shards[shard])
        for line, context, example in citations:
            verify_pair(json.loads(lines[line - 1]), example, snapshot_id, f"{context} ({shard}:{line})")
    originals = sum(item["provenance"]["translationRelation"] == "original-only"
                    for group in pairs.values() for _, _, item in group)
    result = {"snapshotID": snapshot_id, "pairs": sum(map(len, pairs.values())) - originals, "shards": len(pairs)}
    if originals:
        result["originals"] = originals
    return result


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("build", type=Path, help="local Sentence DB build directory with the pinned catalog.json")
    parser.add_argument("--tanaka-archive", type=Path, help="also compare reviewed pairs with EDRDG examples_pd.gz")
    parser.add_argument("--storybooks-root", type=Path, help="Storybooks Japan snapshots, builds and paired/ cache")
    parser.add_argument("--ami-build", type=Path, help="standalone uncompressed AMI Sentence DB build")
    parser.add_argument("--talpco-snapshot", type=Path, default=None,
                        help="TALPCo snapshot directory (defaults to the sibling Sentence DB data tree)")
    parser.add_argument("--kyoto-reviews", type=Path, help="pinned Sentence DB kyoto_reviewed_links.json")
    parser.add_argument("--kyoto-snapshot", type=Path, help="full wikipedia-kyoto-ja Sentence DB snapshot")
    parser.add_argument("--vfd-snapshot", type=Path, help="full Yahoo VFD Sentence DB snapshot")
    parser.add_argument("--chat-build", type=Path, help="Sentence DB build with human RealPersonaChat dialogues")
    parser.add_argument("--wikipedia-release", type=Path, help="Sentence DB Further Wikipedia prose release")
    parser.add_argument("--wikipedia-expanded-release", type=Path, help="Sentence DB Japanese Wikipedia expansion")
    parser.add_argument("--wikipedia-research", type=Path, help="parent of wiki-exact/archives")
    parser.add_argument("--check-wikipedia-history", action="store_true",
                        help="also check verbatim Japanese against the earlier revisions online")
    output = parser.add_mutually_exclusive_group()
    output.add_argument("--print-chat-credits", action="store_true", help="emit the verified dialogue attribution page")
    output.add_argument("--print-kyoto-credits", action="store_true", help="emit the verified Kyoto attribution page")
    output.add_argument("--print-lock", action="store_true", help="print just the verified example digest for offline builds")
    args = parser.parse_args()
    try:
        rows = validate_source_content(collect_rows(ROOT))
        result = verify_sentence_db(args.build, rows=rows)
        if args.tanaka_archive:
            tanaka.verify_archive(args.tanaka_archive)
        snapshot = args.talpco_snapshot or args.build.resolve().parent.parent / "snapshots/talpco-eb474624-20261031"
        talpco_count = verify_talpco(rows, snapshot)
        story_count = storybooks.verify(rows, args.storybooks_root or args.build.resolve().parent / "storybooks")
        ami_count = ami.verify(rows, args.ami_build or args.build.resolve().parent / "ami-meeting-ja")
        kyoto = args.kyoto_snapshot or args.build.resolve().parent.parent / "snapshots/wikipedia-kyoto-ja"
        kyoto_count = kyoto_examples.verify_kyoto(rows, kyoto)
        if kyoto_count:
            decisions = kyoto_examples.reviewed_links(
                args.kyoto_reviews or args.build.resolve().parents[2] / kyoto_examples.REVIEW_FILE)
            withheld = kyoto_examples.review_matches(rows, decisions)
            if withheld:
                raise ValueError(f"Sentence DB withheld {len(withheld)} Kyoto placements: {withheld[0]}")
        vfd_count = vfd.verify(rows, args.vfd_snapshot or args.build.resolve().parent.parent / "snapshots/yahoo-vfd-ja")
        chat_count = chat.verify(rows, args.chat_build or args.build.resolve().parent / "qualified-expanded-20261023")
        releases = args.build.resolve().parent.parent / "releases"
        research = args.wikipedia_research or releases.parent / "research"
        wiki_count = wikipedia.verify(rows, {
            wikipedia.EXACT: research / "wiki-exact/archives",
            wikipedia.FURTHER: args.wikipedia_release or releases / "wikipedia-further-20261104",
            wikipedia.EXPANDED: args.wikipedia_expanded_release or releases / "wikipedia-expanded-20261104",
        }, online=args.check_wikipedia_history)
    except (OSError, ValueError) as error:
        parser.error(str(error))
    if args.print_chat_credits:
        print(chat.credits(rows), end="")
        return
    if args.print_kyoto_credits:
        print(kyoto_examples.credits(rows), end="")
        return
    if args.print_lock:
        print(example_digest(rows))
        return
    print(f"Verified {wiki_count} Japanese Wikipedia sentences against pinned Sentence DB releases and builds.")
    print(f"Verified {vfd_count} crowdwritten Japanese responses in Yahoo VFD.")
    print(f"Verified {chat_count} human Japanese RealPersonaChat excerpts.")
    print(f"Verified {kyoto_count} Kyoto selections against pinned NICT records, exclusions and article credits.")
    if publisher_xml := kyoto_examples.publisher_xml_count(rows):
        print(f"Verified {publisher_xml} of those Kyoto selections using the publisher XML locator.")
    print(f"Verified {story_count} Storybooks Japan pairs against both publisher editions.")
    print(f"Verified {ami_count} AMI Japanese translations paired with their original English transcripts.")
    print(f"Verified {talpco_count} TALPCo pairs against the pinned Japanese and British English files.")
    print(f"Verified {result['pairs']} Tatoeba pairs and {result.get('originals', 0)} Japanese originals "
          f"across {result['shards']} shards in snapshot {result['snapshotID']}.")


if __name__ == "__main__":
    main()
