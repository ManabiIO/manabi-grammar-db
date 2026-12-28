"""Verify selected Manabi Sentence DB Kyoto pairs against NICT's pinned final XML."""
import csv
import hashlib
import html
import io
import json
from pathlib import Path
import re
import tarfile
import unicodedata
from xml.etree import ElementTree

from local_translation import AI_PREFIX, source_only, without_variant

PROVIDER = "NICT Kyoto"
SNAPSHOT = "6e74f45e77d65f4904e77cf1206e74780f3dbdbbe573998ae59ab128eefc9c3b"
ARCHIVE = "wiki_corpus_2.01.tar.gz"
SHA256 = "456172bdd1d7a32dbe68ae3e55e0a6de25a4f40582636fd7712a5404319a10e5"
BASE = "https://alaginrc.nict.go.jp/WikiCorpus/"
HOME = BASE + "index_E.html"
EVIDENCE = BASE + "src/readme.pdf"
CREDITS = "https://github.com/ManabiIO/manabi-grammar-db/blob/main/docs/kyoto.md"
LICENSE = {"id": "CC-BY-SA-3.0", "url": "https://creativecommons.org/licenses/by-sa/3.0/"}
CHANGES = "Selected complete publisher pairs. NFC normalization and outer whitespace trimming."
LOCAL_CHANGES = ("Selected a complete Japanese sentence. NFC normalization and outer whitespace trimming. "
                 "Manabi supplied an AI translation from Japanese under CC BY-SA 3.0.")
# Publisher wording, including the original spelling of the license name.
NOTICE = (
    "The translated sentences used in this service contain English contents which is "
    "translated by the National Institute of Information and Communications Technology "
    "(NICT) from Japanese sentences on Wikipedia. Our use of this data is licensed by "
    "the Creative Comons Attribution-Share-Alike License 3.0. Please refer to "
    "http://creativecommons.org/licenses/by-sa/3.0/ or "
    "http://alaginrc.nict.go.jp/WikiCorpus/ for details."
)

# The brackets enclose the idiom itself. NICT's final English explains its wordplay.
# The normalized corpus omits bracketed Japanese, so retain only the XML locator.
PUBLISHER_XML_PAIRS = {
    ("CLT/CLT00953.xml", "98"): (
        "1d3435d1436a9cb248590a0d2c91558a8957321c612d916f258182e71ff6e71e",
        "4f82f749fbc1ac3e52c04320389dddebaf29217f7276ab66e3763f9eb46c2700",
        "d06fe23cc0f5b588fe36b69627f70ac518505d9cf3e200a2e9af4a2c0f8afd06",
    ),
}


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def example_record(article, number, japanese, english=None):
    member = article["member"]
    if not re.fullmatch(r"([A-Z]{3})/\1[0-9]{5}\.xml", member) or not re.fullmatch(r"[1-9][0-9]*", number):
        raise ValueError("Invalid Kyoto publisher identity")
    xml_pin = PUBLISHER_XML_PAIRS.get((member, number))
    if xml_pin and (english is None or (article["sha256"], text_hash(japanese), text_hash(english)) != xml_pin):
        raise ValueError("Kyoto publisher XML pair disagrees with the reviewed article or wording")
    if ("Creative Commons Attribution-Share-Alike License 3.0" not in article["copyright"]
            or not japanese.strip()
            or (english is not None and (not english.strip() or english.strip().upper() == "OK"))
            or (not xml_pin and any(mark in japanese for mark in "「」『』｢｣“”"))):
        raise ValueError("Missing Kyoto credit, quotation or invalid wording")
    url = "https://ja.wikipedia.org/w/index.php?curid=" + article["pageID"]

    def record(language, text, link):
        return {"language": language, "sentenceID": number, "url": link, "publishedText": text,
                "publishedTextSHA256": hashlib.sha256(text.encode()).hexdigest()}

    provenance = {
        "provider": PROVIDER, "original": record("ja", japanese, url),
        "translationRelation": "original-only", "license": dict(LICENSE), "article": article,
        "historyURL": url + "&action=history", "attribution": article["copyright"],
        "modifications": LOCAL_CHANGES,
    }
    if xml_pin:
        provenance["publisherXML"] = {"snapshotID": SNAPSHOT, "translationType": "check", "translationVersion": "1"}
    else:
        occurrence = "sent_" + digest(["wikipedia-kyoto-ja", member, number])[:32]
        provenance["sentenceDB"] = {"snapshotID": SNAPSHOT, "occurrenceID": occurrence}
        if english is not None:
            provenance["sentenceDB"]["translationID"] = translation_id(occurrence, number)
    result = {"sentence": unicodedata.normalize("NFC", japanese.strip()),
              "sourceUrl": CREDITS + "#" + Path(member).stem.lower(), "provenance": provenance}
    if english is not None:
        provenance.update(translation=record("en", english, HOME), translationRelation="direct",
                          attribution=article["copyright"] + "\n" + NOTICE, modifications=CHANGES)
        result.update(translations={"en": unicodedata.normalize("NFC", english.strip())},
                      translationOrigin="human", translationEvidence=EVIDENCE)
    return result


def translation_id(occurrence, number):
    return "tr_" + digest([occurrence, "en", number + ":check:1", HOME])[:32]


def pair(article, number, japanese, english):
    if not english:
        raise ValueError("Missing Kyoto translation")
    return example_record(article, number, japanese, english)


def validate_kyoto(example, target, context):
    p = example["provenance"]
    original = p["original"]
    args = p["article"], original["sentenceID"], original["publishedText"]
    if p["translationRelation"] == "original-only":
        expected = example_record(*args)
        if example.get("translationOrigin") != "ai" or "illustratedVariant" in example:
            raise ValueError(f"{context}: expected labeled local Kyoto translation")
        actual = source_only(example)
        key = p["article"]["member"], original["sentenceID"]
        if key not in EXCLUSIONS or text_hash(expected["sentence"]) != EXCLUSIONS[key][0]:
            raise ValueError(f"{context}: no reviewed Kyoto original for {key}")
        english = example["translations"]["en"].removeprefix(AI_PREFIX).strip()
        if text_hash(unicodedata.normalize("NFC", english)) == EXCLUSIONS[key][1]:
            raise ValueError(f"{context}: excluded English cannot be relabeled as AI")
    else:
        expected = pair(*args, p["translation"]["publishedText"])
        actual = without_variant(example)
    if target != "ja" or actual != expected:
        raise ValueError(f"{context}: Kyoto pair, rights or citation mismatch")


# Sentence DB's exact Kyoto v2.01 XML exception. The publisher's original
# article bytes remain the sole input to the provenance hash.
REPAIR_MEMBER = "GNM/GNM00155.xml"
REPAIR_SHA256 = "d132655cade52c6b252eb2e68745e6ee8e812684cafbcbf873deb42c3b88017b"


def parse_article(name, raw):
    if name == REPAIR_MEMBER:
        contributor = b"AEONseven&i(id:89677)"
        if hashlib.sha256(raw).hexdigest() != REPAIR_SHA256 or raw.count(contributor) != 1:
            raise ValueError("Unexpected Kyoto contributor XML repair input")
        raw = raw.replace(contributor, b"AEONseven&amp;i(id:89677)")
    try:
        return ElementTree.fromstring(raw)
    except ElementTree.ParseError as error:
        raise ValueError(f"Malformed Kyoto article: {name}") from error


def read_selected(snapshot, requested):
    """Read selected members without extracting files or trusting source-supplied paths."""
    snapshot = Path(snapshot).resolve(strict=True)
    manifest = json.loads((snapshot / "manifest.json").read_text(encoding="utf-8"))
    if not isinstance(manifest, dict):
        raise ValueError("Invalid Kyoto manifest")
    fields = ("schema_version", "source_id", "source_config_sha256", "mode", "upstream_date", "request", "files")
    if (manifest.get("snapshot_id") != SNAPSHOT or digest({k: manifest.get(k) for k in fields}) != SNAPSHOT
            or digest(manifest.get("source")) != manifest.get("source_config_sha256")):
        raise ValueError("Kyoto Sentence DB snapshot identity mismatch")
    archive = snapshot / ARCHIVE
    if archive.resolve() != archive or not archive.is_file():
        raise ValueError("Unexpected Kyoto archive path")
    wanted = {name for name, _ in requested}
    index_name = "Wiki_Corpus_List_2.01.csv"
    records = {}
    with archive.open("rb") as stream:
        if hashlib.file_digest(stream, "sha256").hexdigest() != SHA256:
            raise ValueError("Kyoto archive SHA-256 mismatch")
        stream.seek(0)
        with tarfile.open(fileobj=stream, mode="r|gz") as tar:
            for item in tar:
                if item.name in wanted or item.name == index_name:
                    if not item.isfile() or item.size > 16 * 1024**2 or item.name in records:
                        raise ValueError("Invalid Kyoto member")
                    extracted = tar.extractfile(item)
                    if extracted is None:
                        raise ValueError("Invalid Kyoto member")
                    with extracted as member:
                        records[item.name] = member.read()
    if records.keys() != wanted | {index_name}:
        raise ValueError("Missing Kyoto article or index")
    index = csv.DictReader(io.StringIO(records.pop(index_name).decode("utf-8-sig")))
    metadata = {row["File name"]: row for row in index}
    result = {}
    for name, raw in records.items():
        root = parse_article(name, raw)
        row = metadata.get(Path(name).name)
        title = root.findtext("tit/j")
        dump = root.findtext("inf")
        copyright_notice = root.findtext("copyright")
        if row is None or title is None or dump is None or copyright_notice is None:
            raise ValueError(f"Incomplete Kyoto article metadata for {name}")
        article = {
            "member": name, "sha256": hashlib.sha256(raw).hexdigest(), "title": title.strip(),
            "pageID": row["Wikipedia ID"], "dump": dump.strip(),
            "primaryTranslatorID": row["Translator ID"], "copyright": copyright_notice.strip(),
        }
        for sentence in root.iter("sen"):
            key = name, sentence.get("id")
            if key not in requested:
                continue
            originals = sentence.findall("j")
            final = [item for item in sentence.findall("e") if item.attrib == {"type": "check", "ver": "1"}]
            if key in result or len(originals) != 1 or len(final) != 1 or len(originals[0]) or len(final[0]):
                raise ValueError("Ambiguous Kyoto original or final translation")
            result[key] = pair(article, key[1], originals[0].text or "", final[0].text or "")
    if result.keys() != set(requested):
        raise ValueError("Missing selected Kyoto sentence")
    return result


def selections(rows):
    for _, _, _, data in rows:
        for example in data.get("exampleSentences", ()):
            p = example.get("provenance", {})
            if p.get("provider") == PROVIDER:
                yield data["ruleID"], (p["article"]["member"], p["original"]["sentenceID"]), example


def publisher_xml_count(rows):
    return sum("publisherXML" in example["provenance"] for _, _, example in selections(rows))


# Manabi Sentence DB d105ca3460278e8edd38e19c06408ccdc901d429.
# Publisher XML alone cannot tell whether a later review withheld the English link.
REVIEW_FILE = Path("src/manabi_sentence_db/kyoto_reviewed_links.json")
REVIEW_SHA256 = "94aa78506c940d2e2639c9c761f4eec7a8ecdc73d42fa45aea7f483627bfde75"


def reviewed_links(path, expected_hash=None):
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != (expected_hash or REVIEW_SHA256):
        raise ValueError(f"{path}: unexpected Kyoto link review SHA-256")
    decisions = {}
    for member, number, ja, en, reason in json.loads(raw):
        key = member, str(number)
        if key in decisions:
            raise ValueError(f"Duplicate Kyoto link review for {key}")
        decisions[key] = ja, en, reason
    return decisions


EXCLUSIONS = reviewed_links(
    Path(__file__).resolve().parents[1] / "references/kyoto-exclusions.json",
    "bcc4b2216ca3b174738acb426a739f96b3846f23e4332bb52002cbdbd3a00704",
)


def text_hash(text):
    return hashlib.sha256(text.encode()).hexdigest()


def check_selection(key, published, example):
    """Bind the excluded English to its source without exporting it as a translation."""
    if key not in EXCLUSIONS:
        return without_variant(example) == published
    ja, en, _ = EXCLUSIONS[key]
    if (text_hash(published["sentence"]), text_hash(published["translations"]["en"])) != (ja, en):
        raise ValueError(f"Kyoto exclusion text mismatch for {key}")
    validate_kyoto(example, "ja", str(key))
    p = published["provenance"]
    return (example["translationOrigin"] == "ai" and example["provenance"]["article"] == p["article"]
            and example["provenance"]["original"] == p["original"])


def review_matches(rows, decisions):
    """Bind each review decision to the article, sentence number and both text hashes."""
    matches = []
    for *_, data in rows:
        for index, example in enumerate(data.get("exampleSentences", ())):
            p = example.get("provenance", {})
            if p.get("provider") != PROVIDER:
                continue
            key = p["article"]["member"], p["original"]["sentenceID"]
            if key not in decisions:
                continue
            ja, en, reason = decisions[key]
            if p.get("translationRelation") == "original-only":
                if EXCLUSIONS.get(key, ())[:2] != (ja, en) or text_hash(example["sentence"]) != ja:
                    raise ValueError(f"{data['ruleID']}: Kyoto review text mismatch for {key}")
                continue
            if (text_hash(example["sentence"]), text_hash(example["translations"]["en"])) != (ja, en):
                raise ValueError(f"{data['ruleID']}: Kyoto review text mismatch for {key}")
            matches.append({"ruleID": data["ruleID"], "exampleIndex": index, "sourceID": "wikipedia-kyoto-ja",
                            "scope": "pair", "member": key[0], "sentenceID": key[1], "hold": reason})
    return matches


def verify_kyoto(rows, snapshot):
    selected = list(selections(rows))
    if not selected:
        return 0
    if not snapshot or not (snapshot / "manifest.json").is_file():
        raise ValueError("Kyoto pairs require --kyoto-snapshot pointing to a full wikipedia-kyoto-ja snapshot")
    records = read_selected(snapshot, {key for _, key, _ in selected})
    for rule, key, example in selected:
        if not check_selection(key, records[key], example):
            raise ValueError(f"{rule}: Kyoto citation {key} disagrees with the pinned publisher record")
    return len(selected)


def credits(rows):
    articles = {}
    local = {}
    publisher_xml = {}
    for _, (name, number), example in selections(rows):
        if example["translationOrigin"] == "ai":
            local.setdefault(name, set()).add(number)
        p = example["provenance"]
        if "publisherXML" in p:
            publisher_xml.setdefault(name, set()).add(number)
        article = p["article"]
        if articles.setdefault(name, article) != article:
            raise ValueError(f"Conflicting Kyoto credits for {name}")
    if not articles:
        return ""
    sections = [
        "# NICT Japanese-English Wikipedia Kyoto Corpus v2.01",
        f"[Publisher]({HOME}) · [Translation process]({EVIDENCE}) · [CC BY-SA 3.0]({LICENSE['url']})",
        NOTICE, CHANGES,
        LOCAL_CHANGES if local else "",
        "The Japanese source is Wikipedia. NICT commissioned the English translations. "
        "Manabi uses the final checked version for published pairs. The translator ID identifies the corpus "
        "article. Sentences listed as AI translations use only the Japanese from that article.",
    ]
    for name, article in sorted(articles.items()):
        url = "https://ja.wikipedia.org/w/index.php?curid=" + article["pageID"]
        sections.extend([
            "## " + Path(name).stem,
            f"{html.escape(article['title'])} · [Article]({url}) · [Contributors]({url}&action=history)",
            f"Primary translator ID {article['primaryTranslatorID']} · Source dump {article['dump']}",
            html.escape(article["copyright"]).replace("`", "&#96;"),
        ])
        if name in local:
            sections.append("AI translation by Manabi for sentence " + ", ".join(sorted(local[name], key=int)) + ".")
        if name in publisher_xml:
            numbers = ", ".join(sorted(publisher_xml[name], key=int))
            sections.append(f"Publisher XML selection, final English check version 1, sentence {numbers}.")
    return "\n\n".join(filter(None, sections)) + "\n"
