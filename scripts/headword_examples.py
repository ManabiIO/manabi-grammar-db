"""Select two Japanese passages from checked editions for variant-only lessons."""
import hashlib
from io import BytesIO
import os
import stat
from urllib.parse import quote
from urllib.request import urlopen
import xml.etree.ElementTree as ET
from zipfile import ZipFile

import build_ninjal_catalog as ninjal
from local_translation import AI_PREFIX


NINJAL = "grammar.ja.source.takoboto.1618"
AOZORA = "grammar.ja.source.takoboto.1796"
REFERENCE = "ninjal:f59d15f9eec04173.1"
MEMBER = "〜に越したことはない.xml"
MEMBER_SHA = "f59d15f9eec041738e9d618072d12f8c36f9acf728dce3dd869ffa957c5063cf"
BOOK = "https://www.aozora.gr.jp/cards/000148/files/762_14960.html"
CARD = "https://www.aozora.gr.jp/cards/000148/card762.html"
BOOK_SHA = "bb619709ac4d75c2dc79426db9a4bafd5e861a353180b9670669198f1b564efb"
CACHE_NAME = "aozora-762-14960.html"


def translated(sentence, expected, key, url, english, provenance):
    if hashlib.sha256(sentence.encode()).hexdigest() != expected:
        raise ValueError(f"Unexpected Japanese text for {key}")
    return {
        "sentence": sentence, "sourceUrl": url,
        "translations": {"en": AI_PREFIX + english}, "translationOrigin": "ai",
        "provenance": {
            **provenance,
            "original": {"language": "ja", "sentenceID": key, "url": url,
                         "publishedText": sentence, "publishedTextSHA256": expected},
        },
    }


def ninjal_example(path, source):
    if (source["id"] != "ninjal" or source["archiveSHA256"] != ninjal.ARCHIVE
            or source["licenseID"] != "CC-BY-4.0" or source["sourceURL"] != ninjal.DOI):
        raise ValueError("Unexpected NINJAL edition or license")
    with path.open("rb") as stream:
        data = stream.read(2 * 1024 * 1024 + 1)
    if hashlib.sha256(data).hexdigest() != ninjal.ARCHIVE:
        raise ValueError("NINJAL ZIP SHA-256 mismatch")
    with ZipFile(BytesIO(data)) as archive:
        body = archive.read(MEMBER)
    if hashlib.sha256(body).hexdigest() != MEMBER_SHA:
        raise ValueError("NINJAL member SHA-256 mismatch")
    # One-based XML positions within the exact sense already bound to this lesson.
    example = ET.fromstring(body).find("./Sense[1]/Connection[3]/ExampleSet[4]")
    if example is None or ninjal.field(example, "SceneDescription") or ninjal.field(example, "ExampleNote"):
        raise ValueError("Missing NINJAL example or unexpected context")
    marked = ninjal.field(example, "Example")
    if marked.count("｛にこしたことはない｝が") != 1:
        raise ValueError("Unexpected NINJAL example focus")
    sentence = marked.replace("｛", "").replace("｝", "")
    return translated(
        sentence, "9179da23b52981838522d8ab98db4f42045c136343dcb3bc7c55adc8454423ac",
        REFERENCE + ":3:4", source["sourceURL"],
        "I’d prefer to date someone who isn’t fond of gambling, but I think it’s fine as long as they don’t get too caught up in it.",
        {"provider": source["name"], "attribution": source["attribution"],
         "attributionURL": source["attributionURL"],
         "license": {"id": source["licenseID"], "url": source["licenseURL"]},
         "modifications": "Removed readings and focus brackets. Manabi added the AI English translation.",
         "archive": {"url": source["archiveURL"], "sha256": ninjal.ARCHIVE,
                     "member": MEMBER, "memberSHA256": MEMBER_SHA, "referenceID": REFERENCE,
                     "sense": 1, "connection": 3, "exampleSet": 4}},
    )


def aozora_text(raw):
    if hashlib.sha256(raw).hexdigest() != BOOK_SHA:
        raise ValueError("Aozora Bunko edition SHA-256 mismatch")
    # Offsets count decoded code points including CRLF, before removing ruby markup.
    fragment = ET.fromstring("<text>" + raw.decode("cp932")[2553:2643] + "</text>")
    ruby, = fragment
    if ruby.tag != "ruby" or [node.tag for node in ruby] != ["rb", "rp", "rt", "rp"]:
        raise ValueError("Unexpected Aozora Bunko ruby structure")
    sentence = fragment.text + ruby.findtext("rb") + ruby.tail
    url = BOOK + "#:~:text=" + quote("この方面にかけると")
    return translated(
        sentence, "c653fb0fa43b864e0bb4ccb90e7c2d94f221e06e7c5b22cdbfa88807b354f2f9",
        "aozora:762:14960:2553-2643", url,
        "Especially since reaching middle age, I’ve become quite prosaic in this respect.",
        {"provider": "Aozora Bunko",
         "attribution": "夏目漱石「長谷川君と余」『朝日新聞』1909年8月。底本『夏目漱石全集10』ちくま文庫、筑摩書房、1988年。青空文庫、入力 柴田卓治、校正 大野晋。",
         "attributionURL": CARD,
         "license": {"id": "PDM-1.0", "url": "https://creativecommons.org/publicdomain/mark/1.0/"},
         "modifications": "Removed ruby readings and HTML. The public domain mark applies to the Japanese work. "
                          "Manabi added the AI English translation.",
         "transcription": {"url": BOOK, "sha256": BOOK_SHA, "encoding": "CP932",
                           "updated": "2004-02-27", "codePointRange": [2553, 2643]}},
    )


def aozora_example(cache, offline):
    cache = cache.absolute()
    if cache.resolve() != cache:
        raise ValueError("Expected a resolved Aozora cache directory")
    path = cache / CACHE_NAME
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    except FileNotFoundError:
        if offline:
            raise FileNotFoundError(f"Missing offline Aozora edition: {path}") from None
        with urlopen(BOOK, timeout=20) as response:
            raw = response.read(32 * 1024)
        result = aozora_text(raw)
        cache.mkdir(mode=0o700, exist_ok=True)
        with path.open("xb") as output:
            output.write(raw)
        return result
    with os.fdopen(fd, "rb") as stream:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError("Expected a regular Aozora edition file")
        return aozora_text(stream.read(32 * 1024))
