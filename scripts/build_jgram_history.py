"""Build a separate catalog of JGram captures, selected notes and annotated links."""
import argparse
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
    "ageku": [0, 3, 4],
    "evaluation-group": [0],
    "kanete": [0],
    "kawaru-group": [0],
    "kotoni-group": [0],
    "simultaneous-actions-group": [1, 2, 3],
    "toki": [0],
    "unrelated-group": [0],
    "viewpoint-group": [0],
}


JGRAM_PAGE = re.compile(r"http://(?:www\.)?jgram\.org(?::80)?/pages/viewOne\.php\?tagE=([^&#\s]+)")


class NoteLinks(HTMLParser):
    """Collect explicit internal destinations only. Ignore the prose and outside URLs."""

    def __init__(self):
        super().__init__()
        self.targets = []

    def handle_starttag(self, tag, attrs):
        if tag == "a" and (match := JGRAM_PAGE.fullmatch(dict(attrs).get("href") or "")):
            self.targets.append(unquote_plus(match[1]))


def current_index(archive, entries):
    by_label = {}
    for identifier, label in archive.execute("SELECT id, romanized_label FROM entries ORDER BY id"):
        if not label or label in by_label:
            raise ValueError(f"Missing or ambiguous current JGram label: {label!r}")
        entry = entries[identifier]
        by_label[label] = {field: entry[field] for field in ("entryID", "referenceID", "ruleID", "ruleVersion")}
    return by_label


def historical_entries(archive, current, selected):
    captures = {}
    by_label = {}
    for key, identifier, label, title, category, url, replay, stamp, credit in archive.execute(
        "SELECT key, source_id, label, title, category, source_url, archive_url, archive_timestamp, credits_raw "
        "FROM archive_entries ORDER BY label, key"
    ):
        if (not label or label in by_label or key in captures or not re.fullmatch(r"[a-f0-9]{64}", key)
                or not re.fullmatch(r"\d{14}", stamp)
                or not JGRAM_PAGE.fullmatch(url)
                or unquote_plus(url.split("tagE=")[1]) != label
                or replay != f"https://web.archive.org/web/{stamp}id_/{url}"):
            raise ValueError(f"Invalid or ambiguous JGram capture: {label}")
        by_label[label] = key
        match = current.get(label)
        if match and match["entryID"] != identifier:
            raise ValueError(f"JGram capture ID disagrees with current label: {label}")
        captures[key] = {
            "captureKey": key, "sourceEntryID": identifier, "label": label, "title": title, "category": category,
            "sourceURL": url, "archiveURL": replay, "archiveTimestamp": stamp, "credits": credit,
            "currentBinding": match, "notes": [], "relationships": [], "noteLinks": [],
        }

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
        for index, target in enumerate(parser.targets):
            item["noteLinks"].append({
                "notePosition": position, "position": index, "targetLabel": target, "credits": credit,
                "targetCaptureKey": by_label.get(target), "targetBinding": current.get(target),
            })
        locator = item["label"], position
        if locator not in wanted:
            continue
        if locator in found or not credit or not text.strip() or re.search(r"<[/!a-zA-Z]", text):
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
        links = captures[key]["relationships"]
        if type(position) is not int or position < 0 or (links and links[-1]["position"] >= position):
            raise ValueError(f"Invalid historical relationship position: {key}/{position}")
        # Preserve unresolved labels. A historical target and a current rule can both exist.
        links.append({
            "position": position, "targetLabel": target, "label": label, "annotation": annotation,
            "credits": credit, "targetCaptureKey": by_label.get(target), "targetBinding": current.get(target),
        })
    return list(captures.values())


def build_history(path, root=ROOT):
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
            id="jgram-wayback", name=record[0], attribution=record[1] + ". Archive by Alex Ehlke.",
            modifications="Selected historical JGram captures, whole notes, internal note links and annotated links from the "
                          "archive. Added exact label lookups into the current catalog. Capture dates identify "
                          "archived copies. Keep the original source, replay links and displayed credits.",
        )
        bindings = exact_rule_bindings(registry, collect_rows(root, registry=registry), references)
        index = current_index(archive, catalog_entries(archive, references, bindings))
        captures = historical_entries(archive, index, NOTES)
    return {"schemaVersion": 1, "source": header, "captures": captures}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--output", type=Path, required=True, help="new JSON output path")
    args = parser.parse_args()
    try:
        write_catalog(args.output, build_history(args.archive))
    except (OSError, ValueError, sqlite3.Error) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
