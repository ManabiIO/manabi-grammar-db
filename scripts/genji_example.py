"""Select a scan-verified public-domain Genji quotation from a pinned transcription."""

import hashlib
import json
import os
from pathlib import Path
import stat
import tempfile
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen


WIKISOURCE = "https://ja.wikisource.org/w/"
TITLE = "Page:Kokubun taikan 01.pdf/81"
PAGE_ID = 31741
REVISION_ID = 152341
REVISION_TIMESTAMP = "2020-01-31T23:31:05Z"
TRANSCRIBER = "CES1596"
WIKITEXT_SHA256 = "41093229d2510603ccad022e8830d0fd80a700b988192d0577e228ab2878435f"
# Half-open Unicode code point range in the original revision, including quotation marks.
START, END = 233, 255
SENTENCE_SHA256 = "173f311f40352e8830b42d264493abefe7fbe6d3bf68151d9abb4769db8e7773"
SCAN_URL = (
    "https://thumb.wikimedia.org/wikipedia/commons/thumb/6/69/"
    "Kokubun_taikan_01.pdf/page81-960px-Kokubun_taikan_01.pdf.jpg"
)
SCAN_SHA256 = "767d7d3819a19ead0d3be8dbb60630c18837b9f658899a9d12f67a31c95bace5"
SCAN_RECORD = "https://commons.wikimedia.org/wiki/File:Kokubun_taikan_01.pdf"
NDL_RECORD = "https://ndlsearch.ndl.go.jp/books/R100000039-I991353"
CACHE_NAME = f"genji-wikisource-{REVISION_ID}.json"
MAX_RESPONSE_BYTES = 32 * 1024


def _sha256(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def _example(payload):
    """Check the revision identity and select only the reviewed source range."""
    try:
        (page,) = json.loads(payload)["query"]["pages"]
        (revision,) = page["revisions"]
        slot = revision["slots"]["main"]
        identity = (page["pageid"], page["ns"], page["title"], revision["revid"],
                    revision["timestamp"], revision["user"], slot["contentmodel"],
                    slot["contentformat"])
        wikitext = slot["content"]
    except (KeyError, TypeError, ValueError) as exc:
        raise ValueError("Invalid Genji Wikisource revision response") from exc
    expected = (PAGE_ID, 250, TITLE, REVISION_ID, REVISION_TIMESTAMP, TRANSCRIBER,
                "proofread-page", "text/x-wiki")
    if identity != expected or not isinstance(wikitext, str) or _sha256(wikitext) != WIKITEXT_SHA256:
        raise ValueError("Genji Wikisource revision identity or wikitext hash mismatch")
    sentence = wikitext[START:END]
    if _sha256(sentence) != SENTENCE_SHA256:
        raise ValueError("Genji quotation hash mismatch")
    revision_url = WIKISOURCE + "index.php?" + urlencode({"title": TITLE, "oldid": REVISION_ID})
    history_url = WIKISOURCE + "index.php?" + urlencode({"title": TITLE, "action": "history"})
    source_url = revision_url + "#:~:text=" + quote(sentence[1:-1], safe="")
    return {
        "sentence": sentence,
        "sourceUrl": source_url,
        "provenance": {
            "provider": "Japanese Wikisource",
            "attribution": (
                "紫式部『源氏物語』「夕顔」, 國文大觀 物語部壹 源氏物語上, "
                "丸岡桂・松下大三郞編, 板倉屋書房, 1903, p. 78. "
                "Japanese Wikisource transcription by CES1596 and contributors; see revision history."
            ),
            "license": {"id": "PDM-1.0", "url": "https://creativecommons.org/publicdomain/mark/1.0/"},
            "modifications": (
                "Verbatim selection of the quoted utterance, including its printed quotation marks. "
                "No spelling or punctuation changes."
            ),
            "edition": {
                "title": "國文大觀 物語部壹 源氏物語上",
                "chapter": "夕顔",
                "author": "紫式部",
                "editors": ["丸岡桂", "松下大三郞"],
                "publisher": "板倉屋書房",
                "year": 1903,
                "catalogURL": NDL_RECORD,
            },
            "original": {
                "language": "ja",
                "sentenceID": f"wikisource:{REVISION_ID}:{START}-{END}",
                "url": source_url,
                "publishedText": sentence,
                "publishedTextSHA256": SENTENCE_SHA256,
            },
            "transcription": {
                "pageTitle": TITLE,
                "pageID": PAGE_ID,
                "revisionID": REVISION_ID,
                "revisionURL": revision_url,
                "revisionTimestamp": REVISION_TIMESTAMP,
                "historyURL": history_url,
                "wikitextSHA256": WIKITEXT_SHA256,
                "codePointRange": [START, END],
            },
            "scan": {
                "printedPage": 78,
                "leaf": 81,
                "url": SCAN_URL,
                "recordURL": SCAN_RECORD,
                "sha256": SCAN_SHA256,
            },
        },
    }


def _read_cached(path):
    # O_NOFOLLOW rejects symlinks, and O_NONBLOCK keeps invalid cache FIFOs from hanging.
    fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
    with os.fdopen(fd, "rb") as stream:
        if not stat.S_ISREG(os.fstat(stream.fileno()).st_mode):
            raise ValueError("Genji revision cache must be a regular file")
        return stream.read(MAX_RESPONSE_BYTES + 1)


def _download():
    query = urlencode({
        "action": "query", "prop": "revisions", "revids": REVISION_ID,
        "rvprop": "ids|timestamp|user|content", "rvslots": "main",
        "format": "json", "formatversion": 2,
    })
    request = Request(WIKISOURCE + "api.php?" + query, headers={
        "User-Agent": "ManabiGrammarDB/1.0 (https://github.com/ManabiIO/manabi-grammar-db)",
    })
    with urlopen(request, timeout=15) as response:
        return response.read(MAX_RESPONSE_BYTES + 1)


def _checked_example(payload):
    if len(payload) > MAX_RESPONSE_BYTES:
        raise ValueError("Genji Wikisource revision response exceeds the size limit")
    return _example(payload)


def select(cache: Path, offline: bool) -> dict:
    """Read a validated cache, or fetch and cache the pinned revision when online."""
    cache = cache.absolute()
    if cache.resolve() != cache:
        raise ValueError("Genji revision cache directory must be a resolved path")
    path = cache / CACHE_NAME
    try:
        return _checked_example(_read_cached(path))
    except FileNotFoundError:
        if offline:
            raise FileNotFoundError(f"Missing offline Genji revision cache: {path}") from None

    payload = _download()
    example = _checked_example(payload)
    cache.mkdir(mode=0o700, exist_ok=True)
    # Publish only complete, validated bytes. A concurrent writer may already have
    # provided the revision. Verify that entry rather than overwriting it.
    with tempfile.TemporaryDirectory(prefix=".genji-", dir=cache) as scratch:
        staged = Path(scratch) / CACHE_NAME
        with staged.open("xb") as stream:
            stream.write(payload)
        try:
            os.link(staged, path)
        except FileExistsError:
            return _checked_example(_read_cached(path))
    return example
