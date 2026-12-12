"""Select credited prose from Manabi Sentence DB with an earlier, verbatim revision."""
from collections import defaultdict
import hashlib
import io
import json
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zipfile import ZipFile

from local_translation import source_only
from sentence_shards import verified_bytes

PROVIDER = "Japanese Wikipedia"
SNAPSHOT = "568d86489a4548dd848d6e703bb14e3948d612d79e6b5bbaf65512a1c7f721c0"
INDEX = "9cf9f8d5bf8741341db5f24516eb0a55a6c5a5a38f463470766f48cd880307b7"
LICENSE = {"id": "CC-BY-SA-4.0", "url": "https://creativecommons.org/licenses/by-sa/4.0/"}
BASE = "https://ja.wikipedia.org/w/"
NOTICE = ("Manabi Sentence DB extracted prose, excluded quotations, segmented sentences, "
          "normalized NFC and trimmed outer whitespace. Manabi selected the Japanese sentence.")
# Each occurrence in the pinned release was also found verbatim in this earlier revision.
EARLIER = {
    "sent_f6b6b150d95065580c0ebaddc7a6db88": "85601350",
    "sent_c8d0f01959ad1d31eec20d67dc8bf996": "86840409",
    "sent_13200401fb99d0a29ddcfcd10bcb96e6": "82422931",
    "sent_3e1baa8253fa1c39e9446156dc5b7a43": "83747359",
    "sent_fd3daffb40e8ea43a66b13a46bdb367c": "83999838",
    "sent_b297ba361320035dddff2ae1b909e258": "84511612",
    "sent_27f074572a589cea1662a99e1f2e52f2": "58875321",
}


def example(archive, occurrence, page, title, revision, text):
    if occurrence not in EARLIER or not text.strip() or not title.strip():
        raise ValueError("Expected a reviewed Wikipedia occurrence, title and sentence")
    url = BASE + "index.php?oldid=" + revision
    return {
        "sentence": text, "sourceUrl": url,
        "provenance": {
            "provider": PROVIDER,
            "original": {"language": "ja", "sentenceID": occurrence, "url": url,
                         "publishedText": text, "publishedTextSHA256": hashlib.sha256(text.encode()).hexdigest()},
            "article": {"title": title, "pageID": page, "revisionID": revision,
                        "historyURL": BASE + "index.php?" + urlencode({"title": title, "action": "history"}),
                        "earlierRevisionURL": BASE + "index.php?oldid=" + EARLIER[occurrence]},
            "license": dict(LICENSE),
            "attribution": f"{title} — Japanese Wikipedia contributors; see revision history",
            "modifications": NOTICE,
            "sentenceDB": {"snapshotID": SNAPSHOT, "archive": archive, "occurrenceID": occurrence},
        },
    }


def validate(item, language, context):
    p = item["provenance"]
    a, loc = p["article"], p["sentenceDB"]
    expected = example(loc["archive"], loc["occurrenceID"], a["pageID"], a["title"],
                       a["revisionID"], p["original"]["publishedText"])
    if language != "ja" or source_only(item) != expected:
        raise ValueError(f"{context}: inconsistent Wikipedia wording, revision or credit")


def records(archive, table, ids):
    """Filter on the pinned compact JSON serialization before decoding large members."""
    needles = tuple(b'"id":"' + key.encode() + b'"' for key in ids)
    result = {}
    with archive.open(table + ".jsonl") as stream:
        for line in stream:
            if not any(needle in line for needle in needles):
                continue
            row = json.loads(line)
            key = row["id"]
            if key not in ids or key in result:
                raise ValueError(f"Unexpected or duplicate Wikipedia {table} row")
            result[key] = row
    if result.keys() != ids:
        raise ValueError(f"Missing Wikipedia {table} row")
    return result


def admitted(name, work, occurrence, sentence):
    revision = work["revision"]
    item = example(name, occurrence["id"], work["native_id"], work["title"], revision["id"], sentence["text"])
    p = item["provenance"]
    if (work["source_id"] != "wikipedia-ja" or work["snapshot_id"] != SNAPSHOT
            or work["language"] != "ja" or sentence["language"] != "ja"
            or work["license"] != LICENSE or work["authorship"] not in {"human", "unknown"}
            or work["attribution"] != {"text": p["attribution"], "url": p["article"]["historyURL"]}
            or revision["url"] != item["sourceUrl"] or revision["history_url"] != p["article"]["historyURL"]
            or occurrence["work_id"] != work["id"] or occurrence["sentence_id"] != sentence["id"]
            or occurrence["content_flags"] != [] or occurrence["tags"] != []
            or sentence["text_sha256"] != p["original"]["publishedTextSHA256"]):
        raise ValueError("Wikipedia occurrence, attribution or text mismatch")
    return item


def select(release, keys):
    release = release.resolve(strict=True)
    index = json.loads(verified_bytes(release, "additions.json", INDEX))
    assets = {a["name"]: a["sha256"] for a in index["assets"]}
    grouped = defaultdict(set)
    for name, occurrence in keys:
        if name not in assets or occurrence not in EARLIER:
            raise ValueError("Unknown Wikipedia archive or occurrence")
        grouped[name].add(occurrence)
    selected = {}
    for name, ids in grouped.items():
        with ZipFile(io.BytesIO(verified_bytes(release, name, assets[name]))) as archive:
            occurrences = records(archive, "occurrences", ids)
            works = records(archive, "works", {o["work_id"] for o in occurrences.values()})
            sentences = records(archive, "sentences", {o["sentence_id"] for o in occurrences.values()})
            if archive.getinfo("translations.jsonl").file_size:
                raise ValueError("Expected a Japanese-only Wikipedia release")
            for key, row in occurrences.items():
                selected[name, key] = admitted(name, works[row["work_id"]], row, sentences[row["sentence_id"]])
    return [selected[key] for key in keys]


def check_history(item, page):
    p = item["provenance"]
    revision, = page["revisions"]
    if (str(page["pageid"]) != p["article"]["pageID"]
            or str(revision["revid"]) != EARLIER[p["sentenceDB"]["occurrenceID"]]
            or revision["timestamp"] >= "2022-01-01"
            or item["sentence"] not in revision["slots"]["main"]["content"]):
        raise ValueError("Wikipedia wording absent from the cited pre-2022 revision")


def verify(rows, release, *, online=False):
    items = [source_only(e) for _, _, _, data in rows for e in data.get("exampleSentences", ())
             if e.get("provenance", {}).get("provider") == PROVIDER]
    if not items:
        return 0
    locators = [item["provenance"]["sentenceDB"] for item in items]
    if select(release, [(s["archive"], s["occurrenceID"]) for s in locators]) != items:
        raise ValueError("Wikipedia examples differ from the pinned Sentence DB release")
    if online:
        for item in items:
            oldid = EARLIER[item["provenance"]["sentenceDB"]["occurrenceID"]]
            query = urlencode(dict(action="query", format="json", formatversion=2, prop="revisions",
                                   revids=oldid, rvprop="ids|timestamp|content", rvslots="main"))
            request = Request(BASE + "api.php?" + query, headers={
                "User-Agent": "ManabiGrammarDB/1.0 (https://github.com/ManabiIO/manabi-grammar-db)"})
            with urlopen(request, timeout=30) as response:
                page, = json.load(response)["query"]["pages"]
            check_history(item, page)
    return len(items)
