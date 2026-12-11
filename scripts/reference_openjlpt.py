"""Resolve reviewed OpenJLPT fields from verified, pinned JSON assets.

No source content is fetched or written by this module. The shared resolver owns
the download/cache boundary; only selected explanation fields enter its output.
"""
from __future__ import annotations

import hashlib
import json
import re


DATA_ASSET = re.compile(r"n[1-5]\.json\Z")
ENTRY_ID = re.compile(r"[a-z0-9][a-z0-9._-]*\Z")
REVISION = re.compile(r"[0-9a-f]{40}\Z")
FIELD_LABELS = {"meaning": "Meaning", "formation": "Formation", "notes": "Notes"}
REPOSITORY = "https://github.com/evanclan/OpenJLPT"


def _object_without_duplicates(pairs):
    result = {}
    for key, value in pairs:
        if key in result:
            raise ValueError(f"OpenJLPT: duplicate JSON key {key!r}")
        result[key] = value
    return result


def _reject_constant(value):
    raise ValueError(f"OpenJLPT: invalid JSON constant {value!r}")


def _text(value, label):
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"OpenJLPT: {label} must be a nonempty string")
    return value


def _entries(assets, blobs):
    """Index all declared levels so a duplicated ID cannot cross file boundaries."""
    entries = {}
    data_assets = sorted(name for name in assets if DATA_ASSET.fullmatch(name))
    if not data_assets:
        raise ValueError("OpenJLPT: no grammar data assets declared")
    for asset in data_assets:
        blob = blobs.get(asset)
        if not isinstance(blob, bytes):
            raise ValueError(f"OpenJLPT: missing verified bytes for {asset}")
        digest = hashlib.sha256(blob).hexdigest()
        if digest != assets[asset].get("sha256"):
            raise ValueError(f"OpenJLPT: SHA-256 mismatch for {asset}")
        try:
            rows = json.loads(
                blob.decode("utf-8"),
                object_pairs_hook=_object_without_duplicates,
                parse_constant=_reject_constant,
            )
        except (UnicodeDecodeError, json.JSONDecodeError) as error:
            raise ValueError(f"OpenJLPT: invalid UTF-8 JSON in {asset}") from error
        if not isinstance(rows, list):
            raise ValueError(f"OpenJLPT: {asset} must contain a JSON array")
        for row in rows:
            if not isinstance(row, dict):
                raise ValueError(f"OpenJLPT: every entry in {asset} must be an object")
            entry_id = row.get("id")
            if not isinstance(entry_id, str) or not ENTRY_ID.fullmatch(entry_id):
                raise ValueError(f"OpenJLPT: invalid entry ID in {asset}")
            if entry_id in entries:
                raise ValueError(f"OpenJLPT: duplicate entry ID {entry_id!r}")
            _text(row.get("pattern"), f"pattern for {entry_id}")
            entries[entry_id] = (asset, row)
    return entries


def resolve_openjlpt(source, references, blobs):
    """Return portable summaries for exact, explicitly reviewed entry/field bindings.

    ``blobs`` maps snapshot asset names to bytes already verified by the shared
    resolver. Data hashes are checked again here so standalone use cannot attach
    a registered hash to unrelated bytes. Excerpts are plain text, not HTML.
    """
    if source.get("id") != "openjlpt":
        raise ValueError("OpenJLPT: source identity must be openjlpt")
    snapshot = source.get("snapshot", {})
    revision = snapshot.get("revision")
    if not isinstance(revision, str) or not REVISION.fullmatch(revision):
        raise ValueError("OpenJLPT: snapshot revision must be a full commit SHA")
    attribution = _text(source.get("attribution"), "source attribution")
    assets = snapshot.get("assets", {})
    entries = _entries(assets, blobs)
    summaries = []
    seen = set()
    for reference in references:
        entry_id = reference.get("entryID")
        reference_id = reference.get("id")
        if (not isinstance(entry_id, str) or not ENTRY_ID.fullmatch(entry_id)
                or reference_id != f"openjlpt:{entry_id}"
                or reference.get("sourceID") != "openjlpt"):
            raise ValueError("OpenJLPT: reference and native entry identities disagree")
        if reference_id in seen:
            raise ValueError(f"OpenJLPT: duplicate reference ID {reference_id!r}")
        seen.add(reference_id)
        if reference.get("targetLanguage") != "ja" or reference.get("contentLanguage") != "en":
            raise ValueError(f"OpenJLPT: unsupported language identity for {reference_id}")
        if entry_id not in entries:
            raise ValueError(f"OpenJLPT: unknown entry ID {entry_id!r}")
        asset, entry = entries[entry_id]
        if reference.get("asset") != asset:
            raise ValueError(f"OpenJLPT: asset does not match entry {entry_id!r}")
        if reference.get("title") != entry["pattern"]:
            raise ValueError(f"OpenJLPT: title does not match entry {entry_id!r}")
        expected_url = f"{REPOSITORY}/blob/{revision}/data/json/grammar/{asset}"
        if reference.get("sourceURL") != expected_url:
            raise ValueError(f"OpenJLPT: source URL does not match pinned asset for {entry_id!r}")
        selector = reference.get("selector")
        if not isinstance(selector, dict) or set(selector) != {"fields"}:
            raise ValueError(f"OpenJLPT: selector must contain only fields for {entry_id!r}")
        fields = selector["fields"]
        if (not isinstance(fields, list) or not fields
                or any(not isinstance(field, str) or field not in FIELD_LABELS for field in fields)
                or len(set(fields)) != len(fields)):
            raise ValueError(f"OpenJLPT: invalid selected fields for {entry_id!r}")
        paragraphs = [
            f"{FIELD_LABELS[field]}: {_text(entry.get(field), f'{entry_id}.{field}').strip()}"
            for field in fields
        ]
        summaries.append({
            "id": reference_id,
            "sourceID": "openjlpt",
            "title": entry["pattern"],
            "targetLanguage": "ja",
            "contentLanguage": "en",
            "aliases": list(reference.get("aliases", [])),
            "excerpt": "\n\n".join(paragraphs),
            "sourceURL": expected_url,
            "revision": revision,
            "observedAt": reference["reviewedAt"],
            "credits": [attribution],
            "examples": [],
            "sourceSHA256": assets[asset]["sha256"],
            "nativeEntryID": entry_id,
            "locator": {"asset": asset, "entryID": entry_id, "fields": list(fields)},
        })
    return summaries
