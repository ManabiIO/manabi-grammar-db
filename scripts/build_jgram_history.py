"""Build a separate catalog of JGram captures, selected notes and annotated links."""
import argparse
from collections import defaultdict
import hashlib
import json
import re
import sqlite3
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import unquote_plus

from build_source_catalog import catalog_entries, exact_rule_bindings, source_header, write_catalog
from content import ROOT, collect_rows, load_registry
from pinned_takoboto import open_pinned_takoboto, takoboto_source


# Positions in the pinned release. Preserve whole notes and their displayed credits.
# Exclude broken markup, unresolved corrections and unattributed third-party lists.
NOTES = {
    "-hajimeru": [0],
    "Sorekkiri": [0],
    "ageku": [0, 3, 4],
    "at-the-time-group": [0, 1],
    "bakarika": [0],
    "bekarazaru": [0],
    "beki": [1],
    "beku": [1],
    "dakarakoso": [0],
    "dakaratoitte": [0],
    "dake": [0],
    "de, ni, mae": [0],
    "deare": [4],
    "deare~deare": [2],
    "dekirudake": [0],
    "denakute-nandarou": [1],
    "denakuteha": [0],
    "evaluation-group": [0],
    "futo": [0],
    "gatera": [0],
    "gimi": [0],
    "gotoki,gotoku,gotoshi": [5],
    "haoroka": [0],
    "hododa; hodono": [0],
    "hokanai": [0],
    "ikanniyorazu": [0],
    "imagoroninatte": [0],
    "ippouda": [1],
    "kakeda": [0],
    "kanawanai": [0],
    "kaneru": [1],
    "kanete": [0],
    "kawaru-group": [0],
    "kigasuru": [0],
    "kiraigaaru": [0],
    "kiri2": [0],
    "kkonai": [0],
    "konasu": [3],
    "koto ga aru": [1],
    "kotoka": [0],
    "kotokara": [0],
    "kotoni": [0],
    "kotoni-group": [0],
    "kotoninaru": [0],
    "kuseni": [3],
    "looks/seems/heard-group": [0, 1],
    "madeni": [0],
    "marude": [0],
    "meku": [0],
    "monogaaru": [0],
    "monoka": [0],
    "mononara": [0],
    "monowo": [1],
    "motoi": [0],
    "muki": [0],
    "na-2": [1],
    "na-3": [0],
    "nado": [0],
    "naibakarika": [0],
    "naikotohanai": [0],
    "naikotoniha": [1],
    "nakereba narimasen": [0],
    "nakutemosumu": [0],
    "nara": [1],
    "naradeha": [0],
    "nari": [0],
    "nasai": [0],
    "nashini": [2],
    "ni wataru, ni watatte": [0],
    "niatte": [0],
    "nihikikae": [2],
    "nikagirazu": [0],
    "nikakawaru": [3],
    "nikanshite": [1],
    "nikimatteiru": [0],
    "nikotaete": [0],
    "nikui": [0],
    "nisakidatte; nisakidatsu": [2],
    "nishiro,niseyo,nishitemo": [1],
    "nishiro; niseyo": [1],
    "nisokushite": [0],
    "nisouinai": [0],
    "nitaishite": [0],
    "nitomonatte": [0],
    "nitsuite": [0],
    "nitsuki-2": [1],
    "niwatatte": [1],
    "noamari": [0],
    "noitari": [0],
    "nokotodakara": [0],
    "nuki": [0],
    "nuku": [0],
    "okagede": [0],
    "osoregaaru": [0],
    "ppoi": [1],
    "sengatame": [0, 2],
    "shidai": [0],
    "simultaneous-actions-group": [1, 2, 3],
    "sobakara": [0],
    "sorega": [1],
    "tamonoda": [0],
    "taritomo": [1],
    "tatoe-temo": [0],
    "tatokoro": [0],
    "tehairarenai / tebakarihairarenai": [0],
    "tehajimete": [0],
    "teirai": [0],
    "tekaradenaito; tekaradenakereba": [1],
    "tekoso": [0],
    "temiru": [0, 1],
    "teshimau": [3],
    "tohaie": [3, 4],
    "toii~toii": [2],
    "toittemo": [1],
    "toiukotoda": [2],
    "toiumonodehanai; toiumonodemonai": [0],
    "toiuyori": [0],
    "toki": [0],
    "tokorowo": [2],
    "tomonaku;tomonashini": [5, 7],
    "toori": [1],
    "toshitara, tosureba, tosuruto": [0],
    "toshite": [2],
    "toshiteha": [2],
    "toshitemo": [0],
    "totemo ~ nai": [0],
    "totomoni": [1],
    "totsutaeteitadakemasenka": [0],
    "tsuideni": [1],
    "tsutsuaru": [0],
    "uchini": [0],
    "uede": [1],
    "unrelated-group": [0],
    "uru": [1],
    "viewpoint-group": [0],
    "wakedehanai": [0],
    "womonotomosezuni": [2],
    "woyosoni": [0],
    "youganai": [0],
    "youninaru": [0],
    "zaruwoenai": [1],
    "zukume": [0],
}


JGRAM_PAGE = re.compile(r"http://(?:www\.)?jgram\.org(?::80)?/pages/viewOne\.php\?tagE=([^&#\s]+)(?:&date=2015-2-24)?")


class NoteLinks(HTMLParser):
    """Collect explicit internal destinations only. Ignore the prose and outside URLs."""

    def __init__(self):
        super().__init__()
        self.targets = []

    def handle_starttag(self, tag, attrs):
        if tag != "a":
            return
        # A missing or damaged fragment need not invalidate the page label.
        page = (dict(attrs).get("href") or "").partition("#")[0]
        if match := JGRAM_PAGE.fullmatch(page):
            label = unquote_plus(match[1])
            self.targets.append((None if damaged(label) else label, page))


def damaged(text):
    return bool(re.search(r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ufffd]", text))


def current_index(archive, entries):
    by_label = {}
    for identifier, label in archive.execute("SELECT id, romanized_label FROM entries ORDER BY id"):
        if not label or label in by_label:
            raise ValueError(f"Missing or ambiguous current JGram label: {label!r}")
        entry = entries[identifier]
        by_label[label] = {field: entry[field] for field in ("entryID", "referenceID", "ruleID", "ruleVersion")}
    return by_label


def observation(record, identifier, label, url, replay, stamp):
    """Keep the archive's recovered revision, latest crawl and backup distinct."""
    if (record["source"] != "jgram-wayback" or record["id"] != identifier or record["label"] != label
            or (record["source_url"], record["archive_url"], record["archive_timestamp"]) != (url, replay, stamp)
            or record["license"] != {"id": "CC-BY-SA-2.0", "url": "https://creativecommons.org/licenses/by-sa/2.0/"}):
        raise ValueError(f"JGram capture identity or license mismatch: {label}")
    snapshot, kind = record.get("snapshot"), record.get("observation_kind")
    if (snapshot, kind) == ("archivebot-2015-02", None):
        collection = snapshot
    elif (snapshot, kind) == (None, "earlier-indexed-revision"):
        collection = kind
    elif (snapshot, kind) == (None, None):
        collection = "latest-indexed"
    else:
        raise ValueError(f"Unknown JGram collection: {label}")
    omitted = [section["section"] for section in record.get("omitted_sections", [])]
    complete = record.get("source_sections_complete", True)
    if type(complete) is not bool or complete == bool(omitted) or set(omitted) - {"Tutorial"}:
        raise ValueError(f"Unexpected JGram omissions: {label}")
    return {"collection": collection, "pageEntryPosition": record.get("page_entry_position", 0),
            "sourceSectionsComplete": not omitted, "omittedSections": omitted}


RENAMES_SHA256 = "5c00f4fd6663407418eb2683bb4ac36238a47733457f5edc045af5a6ffb046cf"


def reviewed_rename(archive, current, key, identifier, review):
    """Require corroboration for a pinned old label. Numeric IDs have been reused."""
    target = current.get(review["currentLabel"])
    if not target or target["entryID"] != identifier or review["entryID"] != identifier:
        raise ValueError(f"Historical rename ID mismatch: {key}")
    via = review["via"]
    evidence = {"via": via}
    if via == "title-and-meaning":
        fields = archive.execute(
            "SELECT a.title, a.meaning FROM archive_entries a JOIN entries e ON e.id=a.source_id "
            "WHERE a.key=? AND e.id=? AND a.title=e.title AND a.meaning=e.meaning", (key, identifier)
        ).fetchone()
        valid = fields and all(s.strip() and not damaged(s) for s in fields)
    elif via == "shared-example":
        # Compare the two records within this release. No sentence text is exported.
        evidence["exampleID"] = review["exampleID"]
        pairs = archive.execute(
            "SELECT a.japanese, e.japanese FROM archive_examples a JOIN examples e ON e.source_id=a.source_id "
            "WHERE a.entry_key=? AND e.entry_id=? AND a.source_id=?", (key, identifier, review["exampleID"])
        ).fetchall()
        valid = False
        if len(pairs) == 1:
            old, new = ("".join((s or "").split()) for s in pairs[0])
            valid = old and old == new and not damaged(old)
    else:
        raise ValueError(f"Unknown historical rename evidence: {key}")
    if not valid:
        raise ValueError(f"Historical rename evidence mismatch: {key}")
    return target, evidence


def historical_entries(archive, current, selected, *, include_comment_links=False, renames=None):
    pending = dict(renames["captures"]) if renames else {}
    captures = {}
    by_label = defaultdict(list)
    positions = set()
    for key, identifier, label, title, category, url, replay, stamp, credit, raw in archive.execute(
        "SELECT key, source_id, label, title, category, source_url, archive_url, archive_timestamp, "
        "credits_raw, record_json FROM archive_entries ORDER BY label, archive_timestamp DESC, source_id, key"
    ):
        page = JGRAM_PAGE.fullmatch(url)
        if (not label or key in captures or not re.fullmatch(r"[a-f0-9]{64}", key)
                or not re.fullmatch(r"\d{14}", stamp) or not page or unquote_plus(page[1]) != label
                or replay != f"https://web.archive.org/web/{stamp}id_/{url}"):
            raise ValueError(f"Invalid or ambiguous JGram capture: {label}")
        details = observation(json.loads(raw), identifier, label, url, replay, stamp)
        position = details["pageEntryPosition"]
        locator = (details["collection"], label, position)
        if type(position) is not int or position < 0 or locator in positions:
            raise ValueError(f"Duplicate or invalid historical position: {label}/{position}")
        positions.add(locator)
        by_label[details["collection"], label].append(key)
        match = current.get(label)
        # ID 663 was recovered under its original label. Its title and sense are
        # unchanged. The separate sou entry (684) describes appearance.
        if (identifier, label, title, details["collection"]) == (663, "sou-2", "そう", "earlier-indexed-revision"):
            match = current.get("そう")
        if match and match["entryID"] != identifier:
            if position == 0:
                raise ValueError(f"JGram capture ID disagrees with current label: {label}")
            match = None
        evidence = None
        if key in pending:
            if match or position:
                raise ValueError(f"Unexpected historical rename: {key}")
            match, evidence = reviewed_rename(archive, current, key, identifier, pending.pop(key))
        captures[key] = {
            "captureKey": key, "sourceEntryID": identifier, "label": label, "title": title, "category": category,
            "sourceURL": url, "archiveURL": replay, "archiveTimestamp": stamp, "credits": credit, **details,
            "currentBinding": match, "notes": [], "relationships": [], "noteLinks": [],
            "omittedNoteLinkCount": 0, "damagedTitle": damaged(title), "damagedLabel": damaged(label),
        }

        if evidence:
            captures[key]["bindingEvidence"] = {**evidence, "reviewedAt": renames["reviewedAt"]}
    if pending:
        raise ValueError(f"Missing historical rename captures: {sorted(pending)}")

    def destination(item, target):
        keys = by_label.get((item["collection"], target), ())
        if len(keys) > 1:
            return {"targetCaptureKey": None, "targetBinding": None}
        if keys:
            return {"targetCaptureKey": keys[0], "targetBinding": captures[keys[0]]["currentBinding"]}
        return {"targetCaptureKey": None, "targetBinding": current.get(target)}

    if include_comment_links:
        for item in captures.values():
            item.update(commentLinks=[], omittedCommentLinkCount=0, samePageCommentLinkCount=0)
        for key, position, credit, html in archive.execute(
            "SELECT entry_key, position, credits_raw, body_html FROM archive_comments ORDER BY entry_key, position"
        ):
            if key not in captures or type(position) is not int or position < 0:
                raise ValueError(f"Invalid historical comment origin: {key}/{position}")
            item = captures[key]
            parser = NoteLinks()
            parser.feed(html)
            parser.close()
            for index, (target, page) in enumerate(parser.targets):
                if target is None:
                    item["omittedCommentLinkCount"] += 1
                elif target == item["label"]:
                    # Most are jumps to a numbered example on this same page.
                    item["samePageCommentLinkCount"] += 1
                else:
                    if not credit or not credit.strip() or damaged(credit):
                        raise ValueError(f"Missing historical comment credit: {key}/{position}")
                    item["commentLinks"].append({
                        "commentPosition": position, "position": index, "targetLabel": target,
                        "targetPageURL": page, "credits": credit,
                        **destination(item, target),
                    })

    wanted = {(label, position) for label, positions in selected.items() for position in positions}
    found = set()
    for key, position, text, credit, html in archive.execute(
        "SELECT entry_key, position, body_text, credits_raw, body_html FROM archive_notes ORDER BY entry_key, position"
    ):
        if key not in captures:
            raise ValueError(f"Unknown historical note origin: {key}")
        item = captures[key]
        parser = NoteLinks()
        parser.feed(html)
        parser.close()
        for index, (target, _) in enumerate(parser.targets):
            if target is None:
                item["omittedNoteLinkCount"] += 1
                continue
            item["noteLinks"].append({
                "notePosition": position, "position": index, "targetLabel": target, "credits": credit,
                **destination(item, target),
            })
        locator = item["label"], position
        if item["collection"] != "latest-indexed" or locator not in wanted:
            continue
        if (locator in found or not credit or not credit.strip() or damaged(credit)
                or not text.strip() or damaged(text) or re.search(r"<[/!a-zA-Z]", text)):
            raise ValueError(f"Invalid or duplicate historical note: {locator}")
        found.add(locator)
        item["notes"].append({"position": position, "text": text, "credits": credit})
    if found != wanted:
        raise ValueError(f"Missing historical notes: {sorted(wanted - found)}")

    for key, position, target, label, annotation, credit in archive.execute(
        "SELECT entry_key, position, target_label, label, annotation_text, credits_raw "
        "FROM archive_relationships ORDER BY entry_key, position"
    ):
        if key not in captures or not target or not annotation or "<" in annotation:
            raise ValueError(f"Invalid historical relationship: {key}/{position}")
        item = captures[key]
        links = item["relationships"]
        if type(position) is not int or position < 0 or (links and links[-1]["position"] >= position):
            raise ValueError(f"Invalid historical relationship position: {key}/{position}")
        # Preserve unresolved labels. A historical target and a current rule can both exist.
        links.append({
            "position": position, "targetLabel": target, "label": label, "annotation": None if damaged(annotation) else annotation,
            "annotationOmitted": damaged(annotation), "credits": credit, **destination(item, target),
        })
    return list(captures.values())


# Reviewed changes to the destination label of one relationship in the 2015
# backup. Key by origin and archived position, never by Japanese spelling alone.
# Each row names the old label, the parallel capture's label and the current ID.
DESTINATION_REVIEWS = {
    (679, 0): ("べき", "beki", 779),
    (681, 0): ("はず", "hazu", 1154),
    (684, 1): ("だろう", "darou", 856),
    (775, 1): ("〜だい", "dai", 714),
    (786, 1): ("べき", "beki", 779),
    (835, 2): ("ばかり", "bakari-2", 1485),
    (846, 2): ("あげる", "ageru", 1312),
    (854, 3): ("だろう", "darou", 856),
    (861, 2): ("だろう", "darou", 856),
    (1141, 2): ("あげる", "ageru", 1312),
    (1342, 0): ("べき", "beki", 779),
    (1483, 0): ("よてい", "yotei", 1482),
    (1501, 0): ("だろう", "darou", 856),
}


def resolve_reviewed_destinations(archive, captures, reviews):
    """Corroborate an unresolved declaration without implying a 2015 destination capture."""
    origins = defaultdict(list)
    for capture in captures:
        if capture["currentBinding"] and capture["pageEntryPosition"] == 0:
            origins[capture["collection"], capture["sourceEntryID"]].append(capture)
    for (entry_id, position), (label, replacement, target_id) in reviews.items():
        backup = origins["archivebot-2015-02", entry_id]
        if len(backup) != 1:
            raise ValueError(f"Missing or ambiguous historical origin: {entry_id}")
        old = backup[0]
        peers = [item for item in origins["latest-indexed", entry_id]
                 if item["label"] == old["label"] and item["currentBinding"] == old["currentBinding"]]
        if len(peers) != 1:
            raise ValueError(f"Missing or ambiguous corroborating capture: {entry_id}")
        peer = peers[0]
        before = {link["position"]: link for link in old["relationships"]}
        after = {link["position"]: link for link in peer["relationships"]}
        # Order, credits and all other destinations must agree across captures.
        if (position not in before or list(before) != list(after)
                or any(a["credits"] != after[n]["credits"] or
                       (n != position and a["targetLabel"] != after[n]["targetLabel"])
                       for n, a in before.items())):
            raise ValueError(f"Historical declaration list changed: {entry_id}")
        link, witness = before[position], after[position]
        binding = witness["targetBinding"]
        if (link["targetLabel"] != label or link["targetCaptureKey"] or link["targetBinding"]
                or not link["credits"] or not link["credits"].strip() or damaged(link["credits"])
                or witness["targetLabel"] != replacement or not witness["targetCaptureKey"]
                or not binding or binding["entryID"] != target_id):
            raise ValueError(f"Historical destination review mismatch: {entry_id}/{position}")
        # Current JGram can reorder the relationships. Verify the exact title
        # or a publisher-supplied reading, and retain the current position.
        rows = archive.execute(
            "SELECT r.position FROM related_entries r JOIN entries e ON e.id=r.target_id "
            "WHERE r.entry_id=? AND r.target_id=? AND e.romanized_label=? AND "
            "(e.title=? OR EXISTS (SELECT 1 FROM entry_forms f WHERE f.entry_id=e.id AND f.text=?))",
            (entry_id, target_id, replacement, label, label),
        ).fetchall()
        if len(rows) != 1:
            raise ValueError(f"Missing or ambiguous current relationship: {entry_id}/{target_id}")
        link["targetBinding"] = binding
        link["targetBindingEvidence"] = {
            "via": "parallel-declaration", "reviewedAt": "2026-12-12",
            "captureKey": peer["captureKey"], "archiveURL": peer["archiveURL"], "sourceURL": peer["sourceURL"],
            "targetLabel": replacement, "position": position, "currentPosition": rows[0][0],
        }


# Exact links in both archived collections. Each side has a credited field
# in the pinned current archive. Never expand a short label globally.
GLOSS_REVIEWS = {
    1366: ("gahayaika", "inaya", "miki", 1303, "yainaya", (
        ("meaning_notes.ja.0", "dc", "4cb357f8e01692b794eed8dfdc9655047132603e46d47ef1c8689b8f8df2bb24"),
        ("meaning_notes.ja.0", "Amatuka", "9befca49e8ff2c7333d611d2873b9420ac64b15da50e06980ac2b5aea85e3ea2"),
    )),
    386: ("tsuujite", "通して", "claytonian", 1679, "wo tooshite", (
        ("entries.meaning_example", "dc", "f1965a636dc1262f9f83a7bcc8dfe8e74ec3cf1180b45653b8da358fb0b48f19"),
        ("entries.meaning", "ZekkDistor", "d15c9522476f6238ce322c89235634fde56485d1c9b22879c461977d1a969f2b"),
    )),
}


def gloss_evidence(capture, link, binding):
    origin = capture["sourceEntryID"]
    review = GLOSS_REVIEWS.get(origin)
    if not review:
        raise ValueError(f"Unreviewed gloss destination: {origin}")
    label, short, credit, target, romanized, fields = review
    if (capture["label"] != label or capture["pageEntryPosition"] != 0
            or capture["collection"] not in ("latest-indexed", "archivebot-2015-02")
            or not capture["currentBinding"] or capture["currentBinding"]["entryID"] != origin
            or link["position"] != 0 or link["targetLabel"] != short or link["credits"] != credit
            or link["targetCaptureKey"] is not None or not binding or binding["entryID"] != target):
        raise ValueError(f"Gloss destination mismatch: {origin}")
    return {
        "via": "current-gloss", "reviewedAt": "2026-12-12", "targetLabel": romanized,
        "evidence": [{"entryID": number, "sourceURL": f"https://takoboto.jp/bunpo/{number}/",
                      "field": field, "credits": credits, "sha256": digest}
                     for number, (field, credits, digest) in zip((origin, target), fields, strict=True)],
    }


def resolve_gloss_destinations(archive, captures, current):
    for origin, (label, _, _, target, romanized, _) in GLOSS_REVIEWS.items():
        binding = current.get(romanized)
        for collection in ("latest-indexed", "archivebot-2015-02"):
            matches = [c for c in captures if c["collection"] == collection and c["sourceEntryID"] == origin
                       and c["pageEntryPosition"] == 0]
            if len(matches) != 1 or len(matches[0]["relationships"]) != 1:
                raise ValueError(f"Missing or ambiguous gloss declaration: {origin}")
            capture = matches[0]
            link, = capture["relationships"]
            if link["targetBinding"] is not None or capture["currentBinding"] != current.get(label):
                raise ValueError(f"Unexpected gloss binding: {origin}")
            proof = gloss_evidence(capture, link, binding)
            for evidence in proof["evidence"]:
                number = evidence["entryID"]
                row = archive.execute(
                    "SELECT meaning, meaning_example FROM entries WHERE id=? AND romanized_label=? "
                    "AND credits_raw=? AND source_url=?",
                    (number, romanized if number == target else label, evidence["credits"], evidence["sourceURL"]),
                ).fetchone()
                if not row:
                    raise ValueError(f"Missing credited JGram gloss: {number}")
                field = evidence["field"]
                if field == "meaning_notes.ja.0":
                    rows = archive.execute(
                        "SELECT body_text FROM meaning_notes WHERE entry_id=? AND language='ja' AND position=0",
                        (number,),
                    ).fetchall()
                    value = rows[0][0] if len(rows) == 1 else None
                else:
                    value = row[{"entries.meaning": 0, "entries.meaning_example": 1}[field]]
                if not value or hashlib.sha256(value.encode()).hexdigest() != evidence["sha256"]:
                    raise ValueError(f"Changed JGram gloss: {number}/{field}")
            link.update(targetBinding=binding, targetBindingEvidence=proof)


def build_history(path, root=ROOT, *, include_comment_links=False):
    registry = load_registry(root / "references/registry.json")
    source = takoboto_source(registry)
    references = {r["id"]: r for r in registry["references"] if r["sourceID"] == "takoboto"}
    with open_pinned_takoboto(path, source["release"]["assets"]["grammar.sqlite"]) as archive:
        header = source_header(archive, source)
        record = archive.execute(
            "SELECT name, upstream_name, license_id, license_url FROM sources WHERE id = 'jgram-wayback'"
        ).fetchone()
        if not record or record[2:] != (header["licenseID"], header["licenseURL"]):
            raise ValueError("Missing or inconsistent JGram Wayback license")
        header.update(
            id="jgram-wayback", name=record[0], attribution=record[1] + ". Preserved by Internet Archive and ArchiveTeam. Archive by Alex Ehlke.",
            modifications=(
                "Selected JGram captures, whole notes, page destinations and declared relationships. "
                "Excluded damaged annotations and unreadable destinations. Preserved source omission markers. "
                "Linked reviewed old labels to current entries using shared records. Capture dates identify archived copies. "
                "Keep the original source, replay links and displayed credits."
            ),
        )
        bindings = exact_rule_bindings(registry, collect_rows(root, registry=registry), references)
        index = current_index(archive, catalog_entries(archive, references, bindings))
        raw = (root / "references/jgram-renames.json").read_bytes()
        if hashlib.sha256(raw).hexdigest() != RENAMES_SHA256:
            raise ValueError("Historical JGram rename review SHA-256 mismatch")
        renames = json.loads(raw)
        if renames["sourceID"] != header["id"] or renames["archiveSHA256"] != source["release"]["assets"]["grammar.sqlite"]:
            raise ValueError("Wrong historical JGram rename release")
        captures = historical_entries(archive, index, NOTES, include_comment_links=include_comment_links,
                                      renames=renames)
        resolve_gloss_destinations(archive, captures, index)
        resolve_reviewed_destinations(archive, captures, DESTINATION_REVIEWS)
        header["modifications"] += (
            " Matched two archived abbreviations to current lessons using credited JGram glosses."
            " Matched selected unresolved destination labels against parallel declarations and current JGram links."
        )
        if include_comment_links:
            header["modifications"] += (
                " Included credited links to other pages in contributor comments. Omitted comment bodies,"
                " links to the same page and unreadable destinations."
            )
    return {"schemaVersion": 1, "source": header, "captures": captures}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--include-comment-links", action="store_true",
                        help="include credited cross-page mentions without the discussion text")
    parser.add_argument("--output", type=Path, required=True, help="new JSON output path")
    args = parser.parse_args()
    try:
        write_catalog(args.output, build_history(args.archive, include_comment_links=args.include_comment_links))
    except (OSError, ValueError, sqlite3.Error) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
