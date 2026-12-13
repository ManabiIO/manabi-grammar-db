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
# Publisher wording, including the original spelling of the license name.
NOTICE = (
    "The translated sentences used in this service contain English contents which is "
    "translated by the National Institute of Information and Communications Technology "
    "(NICT) from Japanese sentences on Wikipedia. Our use of this data is licensed by "
    "the Creative Comons Attribution-Share-Alike License 3.0. Please refer to "
    "http://creativecommons.org/licenses/by-sa/3.0/ or "
    "http://alaginrc.nict.go.jp/WikiCorpus/ for details."
)


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()).hexdigest()


def pair(article, number, japanese, english):
    member = article["member"]
    if not re.fullmatch(r"([A-Z]{3})/\1[0-9]{5}\.xml", member) or not re.fullmatch(r"[1-9][0-9]*", number):
        raise ValueError("Invalid Kyoto publisher identity")
    if ("Creative Commons Attribution-Share-Alike License 3.0" not in article["copyright"]
            or not japanese.strip() or not english.strip() or english.strip().upper() == "OK"
            or any(mark in japanese for mark in "「」『』｢｣“”")):
        raise ValueError("Missing Kyoto credit, quotation or invalid wording")
    occurrence = "sent_" + digest(["wikipedia-kyoto-ja", member, number])[:32]
    translation = "tr_" + digest([occurrence, "en", number + ":check:1", HOME])[:32]
    url = "https://ja.wikipedia.org/w/index.php?curid=" + article["pageID"]

    def record(language, text, link):
        return {"language": language, "sentenceID": number, "url": link, "publishedText": text,
                "publishedTextSHA256": hashlib.sha256(text.encode()).hexdigest()}

    return {
        "sentence": unicodedata.normalize("NFC", japanese.strip()),
        "translations": {"en": unicodedata.normalize("NFC", english.strip())},
        "translationOrigin": "human", "translationEvidence": EVIDENCE,
        "sourceUrl": CREDITS + "#" + Path(member).stem.lower(),
        "provenance": {
            "provider": PROVIDER, "original": record("ja", japanese, url),
            "translation": record("en", english, HOME), "translationRelation": "direct",
            "license": dict(LICENSE), "article": article, "historyURL": url + "&action=history",
            "attribution": article["copyright"] + "\n" + NOTICE, "modifications": CHANGES,
            "sentenceDB": {"snapshotID": SNAPSHOT, "occurrenceID": occurrence, "translationID": translation},
        },
    }


def validate_kyoto(example, target, context):
    p = example["provenance"]
    original = p["original"]
    expected = pair(p["article"], original["sentenceID"], original["publishedText"], p["translation"]["publishedText"])
    if target != "ja" or example != expected:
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
                    with tar.extractfile(item) as member:
                        records[item.name] = member.read()
    if records.keys() != wanted | {index_name}:
        raise ValueError("Missing Kyoto article or index")
    index = csv.DictReader(io.StringIO(records.pop(index_name).decode("utf-8-sig")))
    metadata = {row["File name"]: row for row in index}
    result = {}
    for name, raw in records.items():
        root = parse_article(name, raw)
        row = metadata[Path(name).name]
        article = {
            "member": name, "sha256": hashlib.sha256(raw).hexdigest(), "title": root.findtext("tit/j").strip(),
            "pageID": row["Wikipedia ID"], "dump": root.findtext("inf").strip(),
            "primaryTranslatorID": row["Translator ID"], "copyright": root.findtext("copyright").strip(),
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


# Manabi Sentence DB d105ca3460278e8edd38e19c06408ccdc901d429.
# Publisher XML alone cannot tell whether a later review withheld the English link.
REVIEW_FILE = Path("src/manabi_sentence_db/kyoto_reviewed_links.json")
REVIEW_SHA256 = "94aa78506c940d2e2639c9c761f4eec7a8ecdc73d42fa45aea7f483627bfde75"


def reviewed_links(path):
    raw = path.read_bytes()
    if hashlib.sha256(raw).hexdigest() != REVIEW_SHA256:
        raise ValueError(f"{path}: unexpected Kyoto link review SHA-256")
    decisions = {}
    for member, number, ja, en, reason in json.loads(raw):
        key = member, str(number)
        if key in decisions:
            raise ValueError(f"Duplicate Kyoto link review for {key}")
        decisions[key] = ja, en, reason
    return decisions


def review_matches(rows, decisions):
    """A decision concerns one normalized pair within a specific XML article."""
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
            texts = example["sentence"], example["translations"]["en"]
            if tuple(hashlib.sha256(text.encode()).hexdigest() for text in texts) != (ja, en):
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
        if records[key] != example:
            raise ValueError(f"{rule}: Kyoto citation {key} disagrees with the pinned publisher record")
    return len(selected)


def credits(rows):
    articles = {}
    for _, (name, _), example in selections(rows):
        p = example["provenance"]
        article = p["article"]
        if articles.setdefault(name, article) != article:
            raise ValueError(f"Conflicting Kyoto credits for {name}")
    if not articles:
        return ""
    sections = [
        "# NICT Japanese-English Wikipedia Kyoto Corpus v2.01",
        f"[Publisher]({HOME}) · [Translation process]({EVIDENCE}) · [CC BY-SA 3.0]({LICENSE['url']})",
        NOTICE, CHANGES,
        "The Japanese source is Wikipedia. NICT commissioned the English translations. "
        "Manabi uses the final checked version. Article headings below identify the original corpus files.",
    ]
    for name, article in sorted(articles.items()):
        url = "https://ja.wikipedia.org/w/index.php?curid=" + article["pageID"]
        sections.extend([
            "## " + Path(name).stem,
            f"{html.escape(article['title'])} · [Article]({url}) · [Contributors]({url}&action=history)",
            f"Primary translator ID {article['primaryTranslatorID']} · Source dump {article['dump']}",
            html.escape(article["copyright"]).replace("`", "&#96;"),
        ])
    return "\n\n".join(sections) + "\n"
