"""Select credited prose from Manabi Sentence DB with an earlier, verbatim revision."""
from collections import defaultdict
from datetime import datetime
from pathlib import Path
import hashlib
import io
import json
import re
from urllib.parse import urlencode
from urllib.request import Request, urlopen
from zipfile import BadZipFile, ZipFile

from local_translation import source_only
from sentence_shards import verified_bytes

PROVIDER = "Japanese Wikipedia"
SNAPSHOT = "568d86489a4548dd848d6e703bb14e3948d612d79e6b5bbaf65512a1c7f721c0"
FURTHER = "corpus-wikipedia-further-2026-11-04"
EXPANDED = "corpus-wikipedia-expanded-2026-11-04"
# A reproducible four-occurrence subset of the same dump, without a public release tag.
EXACT = "build_00a0675d0928acf77d6dd2eb31d5de78"
EXACT_ZIP = "corpus-0000.normalized.zip"
SELECTION = Path(__file__).resolve().parents[1] / "references/wikipedia-selection.json"
CONTENT_SHA256 = "aa749778681c059979bd354a5fc698c483843418643ae01e923d64f6d718df9f"
INDEXES = {
    EXPANDED: "8f3be7926ed04966e0ebc66490d0512ed4805b7dbd552fe8ce6b5bb515b6b9da",
    FURTHER: "9cf9f8d5bf8741341db5f24516eb0a55a6c5a5a38f463470766f48cd880307b7",
}
LICENSE = {"id": "CC-BY-SA-4.0", "url": "https://creativecommons.org/licenses/by-sa/4.0/"}
BASE = "https://ja.wikipedia.org/w/"
LIMIT = 2 * 1024 * 1024
NOTICE = ("Manabi Sentence DB extracted prose, excluded quotations, segmented sentences, "
          "normalized NFC and trimmed outer whitespace. Manabi selected the Japanese sentence.")
# Each occurrence in the pinned release was also found verbatim in this earlier revision.
REVIEWED = {
    "sent_e4afb80f448a7e9045e72bed035d5b82": (EXACT, "82672679"),
    "sent_c839b53676a96334127f84913d81ceb2": (EXACT, "86515054"),
    "sent_f6b6b150d95065580c0ebaddc7a6db88": (FURTHER, "85601350"),
    "sent_c8d0f01959ad1d31eec20d67dc8bf996": (FURTHER, "86840409"),
    "sent_13200401fb99d0a29ddcfcd10bcb96e6": (FURTHER, "82422931"),
    "sent_3e1baa8253fa1c39e9446156dc5b7a43": (FURTHER, "83747359"),
    "sent_fd3daffb40e8ea43a66b13a46bdb367c": (FURTHER, "83999838"),
    "sent_b297ba361320035dddff2ae1b909e258": (FURTHER, "84511612"),
    "sent_27f074572a589cea1662a99e1f2e52f2": (FURTHER, "58875321"),
    "sent_003851f2433b98e2729b0cff244d624d": (FURTHER, "84505980"),
    "sent_311237f9c6e1e25afb120faa2940ead3": (FURTHER, "84962140"),
    "sent_a7d89de7261584974630a0cf910917ba": (FURTHER, "84521118"),
    "sent_ca5c52e6e3f7b872872a1859d50b51fd": (FURTHER, "82559822"),
    "sent_6d5ffeaf8703bb8251a3fe28f2c27eed": (EXPANDED, "86158336"),
    "sent_8615309a3202ce113c66b6657a58acc7": (EXPANDED, "78431611"),
    "sent_6af26ffcf43a011364df2c820b57a5f9": (EXPANDED, "84995261"),
    "sent_8b4005a6e2ee6d13a1ad03d3369e7581": (EXPANDED, "86379294"),
    "sent_569506f94bb056e56405cd0398d60ec0": (EXPANDED, "86448281"),
    "sent_e1ace3af60481d3df3cfc2fd9d8ff6ce": (EXPANDED, "87002604"),
    "sent_9ec933a5c8299550abd07ef58947d561": (EXPANDED, "83738178"),
    "sent_2a061b4d5a92b4d9e3bffd6de106c18c": (FURTHER, "85781532"),
    "sent_8cefd254a9e6f6850d218844f1f45196": (EXACT, "86582120"),
    "sent_664fc4ec72f1e0cc835f98c7d4eba861": (EXACT, "84766609"),
    "sent_7e131d7b7fd6c3126fef1d8ff74c973c": (EXPANDED, "86978729"),
}


def example(archive, occurrence, page, title, revision, text):
    if occurrence not in REVIEWED or not text.strip() or not title.strip():
        raise ValueError("Expected a reviewed Wikipedia occurrence, title and sentence")
    tag, earlier = REVIEWED[occurrence]
    if tag == EXACT and archive != EXACT_ZIP:
        raise ValueError("Unexpected Wikipedia subset archive")
    origin = {"buildID": tag} if tag == EXACT else {"release": tag}
    url = BASE + "index.php?oldid=" + revision
    return {
        "sentence": text, "sourceUrl": url,
        "provenance": {
            "provider": PROVIDER,
            "original": {"language": "ja", "sentenceID": occurrence, "url": url,
                         "publishedText": text, "publishedTextSHA256": hashlib.sha256(text.encode()).hexdigest()},
            "article": {"title": title, "pageID": page, "revisionID": revision,
                        "historyURL": BASE + "index.php?" + urlencode({"title": title, "action": "history"}),
                        "earlierRevisionURL": BASE + "index.php?oldid=" + earlier},
            "license": dict(LICENSE),
            "attribution": f"{title} — Japanese Wikipedia contributors; see revision history",
            "modifications": NOTICE,
            "sentenceDB": {"snapshotID": SNAPSHOT, **origin, "archive": archive,
                           "occurrenceID": occurrence},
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


def selection_digest(index, archive, selection):
    """Pin the complete export, excluding only build time and ZIP transport metadata."""
    names = archive.namelist()
    if len(names) != len(set(names)) or sum(i.file_size for i in archive.infolist()) > LIMIT:
        raise ValueError("Duplicate or oversized Wikipedia subset members")
    if "catalog.json" not in names:
        raise ValueError("Missing Wikipedia subset catalog")
    catalog = json.loads(archive.read("catalog.json"))
    if (not isinstance(catalog, dict) or catalog.get("build_id") != EXACT
            or not isinstance(catalog.get("options"), dict)
            or catalog["options"].get("document_selection") != selection
            or not re.fullmatch(r"[0-9-]+T[0-9:.]+\+00:00", str(catalog.get("built_at")))):
        raise ValueError("Mismatched Wikipedia selection, build or timestamp")
    datetime.fromisoformat(catalog.pop("built_at"))
    hashes = {name: hashlib.sha256(archive.read(name)).hexdigest()
              for name in names if name != "catalog.json"}
    asset, = index["archives"]
    stable = {**index, "archives": [{k: v for k, v in asset.items() if k not in ("sha256", "bytes")}]}
    content = json.dumps([stable, catalog, hashes], sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(content.encode()).hexdigest()


def exact_archive(directory):
    # The index binds the actual ZIP. The independent content pin below makes
    # changing data and regenerating the index insufficient to pass admission.
    index_path = directory / "normalized-buckets.json"
    if index_path.is_symlink() or not index_path.is_file() or index_path.stat().st_size > LIMIT:
        raise ValueError("Missing or oversized Wikipedia subset index")
    index = json.loads(index_path.read_bytes())
    if (not isinstance(index, dict) or index.get("build_id") != EXACT
            or index.get("kind") != "normalized-corpus-buckets"
            or index.get("complete") is not True or index.get("schema_version") != 1
            or not isinstance(index.get("archives"), list) or len(index["archives"]) != 1):
        raise ValueError("Unexpected Wikipedia subset build")
    asset, = index["archives"]
    path = directory / EXACT_ZIP
    if (not isinstance(asset, dict) or not isinstance(asset.get("sha256"), str)
            or asset.get("name") != EXACT_ZIP or path.is_symlink() or not path.is_file()
            or type(asset.get("bytes")) is not int or asset["bytes"] > LIMIT
            or path.stat().st_size != asset["bytes"]):
        raise ValueError("Unexpected Wikipedia subset archive")
    payload = verified_bytes(directory, EXACT_ZIP, asset["sha256"])
    try:
        with ZipFile(io.BytesIO(payload)) as archive:
            selection = json.loads(SELECTION.read_bytes())
            if selection_digest(index, archive, selection) != CONTENT_SHA256:
                raise ValueError("Wikipedia subset content SHA-256 mismatch")
    except BadZipFile as error:
        raise ValueError("Invalid Wikipedia subset ZIP") from error
    return payload


def select(release, tag, keys):
    release = release.resolve(strict=True)
    if tag == EXACT:
        assets = {EXACT_ZIP: None}
    elif tag in INDEXES:
        files = json.loads(verified_bytes(release, "additions.json", INDEXES[tag]))["assets"]
        assets = {a["name"]: a["sha256"] for a in files}
        if len(assets) != len(files):
            raise ValueError("Duplicate Wikipedia archive name")
    else:
        raise ValueError("Unknown Wikipedia release")
    grouped = defaultdict(set)
    for name, occurrence in keys:
        if name not in assets or occurrence not in REVIEWED or REVIEWED[occurrence][0] != tag:
            raise ValueError("Unknown Wikipedia archive or occurrence for this release")
        grouped[name].add(occurrence)
    selected = {}
    for name, ids in grouped.items():
        payload = exact_archive(release) if tag == EXACT else verified_bytes(release, name, assets[name])
        with ZipFile(io.BytesIO(payload)) as archive:
            occurrences = records(archive, "occurrences", ids)
            works = records(archive, "works", {o["work_id"] for o in occurrences.values()})
            sentences = records(archive, "sentences", {o["sentence_id"] for o in occurrences.values()})
            if archive.getinfo("translations.jsonl").file_size:
                raise ValueError("Expected a Japanese-only Wikipedia release")
            for key, row in occurrences.items():
                selected[name, key] = admitted(name, works[row["work_id"]], row, sentences[row["sentence_id"]])
    return [selected[key] for key in keys]


# Only simple article links and named citation reuses found in the reviewed prose.
# Preserve all other markup, punctuation and whitespace during the comparison.
ARTICLE_LINK = re.compile(r"\[\[([^|\[\]{}<>:#\n]+)(?:\|([^|\[\]{}<>\n]+))?\]\]")
CITATION_REUSE = re.compile(r'<ref name="[^"<>\n]+" */>')


def history_text(content):
    text = ARTICLE_LINK.sub(lambda m: m[2] or m[1], content)
    return CITATION_REUSE.sub("", text)


def check_revision(item, page, *, earlier):
    """Check the exact revision and page identity. The API gives the current page title."""
    p = item["provenance"]
    article = p["article"]
    expected = REVIEWED[p["sentenceDB"]["occurrenceID"]][1] if earlier else article["revisionID"]
    revisions = page.get("revisions") if isinstance(page, dict) else None
    if not isinstance(revisions, list) or len(revisions) != 1 or not isinstance(revisions[0], dict):
        raise ValueError("Wikipedia revision missing from API response")
    revision = revisions[0]
    slots = revision.get("slots")
    main = slots.get("main") if isinstance(slots, dict) else None
    content = main.get("content") if isinstance(main, dict) else None
    timestamp = revision.get("timestamp")
    if (type(page.get("pageid")) is not int or str(page["pageid"]) != article["pageID"]
            or type(revision.get("revid")) is not int or str(revision["revid"]) != expected):
        raise ValueError(f"Wikipedia page or revision ID mismatch for oldid {expected}")
    if not isinstance(timestamp, str) or not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}Z", timestamp):
        raise ValueError(f"Invalid Wikipedia revision timestamp for oldid {expected}")
    date = datetime.strptime(timestamp, "%Y-%m-%dT%H:%M:%SZ")
    if earlier and date.year >= 2022:
        raise ValueError(f"Expected a pre-2022 Wikipedia revision for oldid {expected}")
    if not earlier and page.get("title") != article["title"]:
        raise ValueError(f"Review Wikipedia title or page move for oldid {expected}")
    if not isinstance(content, str) or item["sentence"] not in history_text(content):
        raise ValueError(f"Wikipedia wording absent from oldid {expected}")
    return date


def check_history(item, page):
    check_revision(item, page, earlier=True)


def fetch_history_page(oldid):
    query = urlencode(dict(action="query", format="json", formatversion=2, prop="revisions",
                           revids=oldid, rvprop="ids|timestamp|content", rvslots="main"))
    request = Request(BASE + "api.php?" + query, headers={
        "User-Agent": "ManabiGrammarDB/1.0 (https://github.com/ManabiIO/manabi-grammar-db)"})
    with urlopen(request, timeout=30) as response:
        payload = response.read(LIMIT + 1)
    if len(payload) > LIMIT:
        raise ValueError(f"Oversized Wikipedia revision response for oldid {oldid}")
    pages = json.loads(payload).get("query", {}).get("pages")
    if not isinstance(pages, list) or len(pages) != 1 or not isinstance(pages[0], dict):
        raise ValueError(f"Unexpected Wikipedia API page payload for oldid {oldid}")
    return pages[0]


def verify(rows, releases, *, online=False):
    items = [source_only(e) for _, _, _, data in rows for e in data.get("exampleSentences", ())
             if e.get("provenance", {}).get("provider") == PROVIDER]
    grouped = defaultdict(list)
    for item in items:
        loc = item["provenance"]["sentenceDB"]
        grouped[loc.get("buildID") or loc.get("release")].append(item)
    for tag, group in grouped.items():
        if tag not in releases:
            raise ValueError(f"Missing Sentence DB release: {tag}")
        locators = [item["provenance"]["sentenceDB"] for item in group]
        keys = [(s["archive"], s["occurrenceID"]) for s in locators]
        if select(releases[tag], tag, keys) != group:
            raise ValueError(f"Wikipedia examples differ from the pinned Sentence DB release: {tag}")
    if online:
        fetched = {}
        for item in items:
            oldid = REVIEWED[item["provenance"]["sentenceDB"]["occurrenceID"]][1]
            if oldid not in fetched:
                fetched[oldid] = fetch_history_page(oldid)
            check_history(item, fetched[oldid])
    return len(items)
