"""Resolve reviewed NINJAL senses from a verified, external archive snapshot."""
from __future__ import annotations

import hashlib
import io
import re
import stat
import xml.etree.ElementTree as ET
import zipfile


FIELD_LABELS = {
    "Usage": "意味・用法",
    "UsageNotes": "使い方の注意",
    "Style": "文体",
    "CommonlyUsedWordsTogether": "一緒によく使う言葉",
    "Orthography": "表記",
    "AlternativeForm": "別の形",
    "SimilarExpressions": "類似表現",
    "ContrastingExpression": "対照表現",
}
_ROOT_FIELDS = {"SentencePattern", "Reading", "GeneralExplanation", "Category", "Sense"}
_SENSE_FIELDS = set(FIELD_LABELS) | {"SenceCategory", "Level", "Connection"}
_RUBY = re.compile(r"〓([^〓〔〕\r\n]+)〔[^〓〔〕\r\n]+〕")
_STRIKE = re.compile(r"<s>([^<>]+)</s>")
_MAX_MEMBER_BYTES = 2 * 1024 * 1024
_MAX_ARCHIVE_BYTES = 64 * 1024 * 1024


def normalize_ninjal_text(value, context="NINJAL text"):
    """Remove reading notation and express struck suffixes without losing them."""
    value = _RUBY.sub(r"\1", value or "")
    if "〓" in value:
        raise ValueError(f"{context}: malformed ruby notation")
    value = _STRIKE.sub(lambda match: f"（「{match[1]}」を除く）", value)
    if "<" in value or ">" in value:
        raise ValueError(f"{context}: unsupported or malformed inline markup")
    if any(ord(character) < 32 and character not in "\n\r\t" for character in value):
        raise ValueError(f"{context}: control characters are unsupported")
    return value.replace("\r\n", "\n").replace("\r", "\n").strip()


def _safe_member(name):
    return (isinstance(name, str) and name.endswith(".xml")
            and name not in {".xml", "..xml"}
            and not any(character in name for character in "/\\:")
            and not any(ord(character) < 32 or ord(character) == 127 for character in name))


def _check_children(element, allowed, repeated, context):
    seen = set()
    if element.attrib:
        raise ValueError(f"{context}: XML attributes are unsupported")
    if element.text and element.text.strip():
        raise ValueError(f"{context}: text outside XML fields is unsupported")
    for child in element:
        if child.tag not in allowed or child.attrib:
            raise ValueError(f"{context}: unsupported XML field {child.tag}")
        if child.tag in seen and child.tag not in repeated:
            raise ValueError(f"{context}: duplicate XML field {child.tag}")
        seen.add(child.tag)
        if child.tag not in repeated and len(child):
            raise ValueError(f"{context}: nested XML field {child.tag}")
        if child.tail and child.tail.strip():
            raise ValueError(f"{context}: text outside XML fields is unsupported")


def _xml_entry(raw, name):
    try:
        text = raw.decode("utf-8-sig")
    except UnicodeDecodeError as error:
        raise ValueError(f"{name}: expected UTF-8 XML") from error
    if re.search(r"<!\s*(?:DOCTYPE|ENTITY)\b", text, re.IGNORECASE):
        raise ValueError(f"{name}: DTD and entity declarations are forbidden")
    try:
        root = ET.fromstring(text)
    except ET.ParseError as error:
        raise ValueError(f"{name}: malformed XML: {error}") from error
    if root.tag != "Entry":
        raise ValueError(f"{name}: expected Entry XML root")
    _check_children(root, _ROOT_FIELDS, {"Sense"}, name)
    return root


def _indices(values, count, context):
    if (not isinstance(values, list)
            or any(type(value) is not int or not 1 <= value <= count for value in values)
            or len(values) != len(set(values))):
        raise ValueError(f"{context}: expected unique, in-range 1-based indices")
    return values


def _resolve_entry(source, reference, root):
    identifier = reference["id"]
    if (reference.get("sourceID") != "ninjal" or not identifier.startswith("ninjal:")
            or reference.get("contentLanguage") != "ja"
            or reference.get("targetLanguage") != "ja"):
        raise ValueError(f"{identifier}: expected a Japanese NINJAL reference")
    title = normalize_ninjal_text(root.findtext("SentencePattern"), identifier).replace("～", "〜")
    if not title or title != reference["title"]:
        raise ValueError(f"{identifier}: selected entry title does not match")
    selector = reference["selector"]
    if not isinstance(selector, dict) or set(selector) != {"sense", "fields", "connections"}:
        raise ValueError(f"{identifier}: expected explicit sense, fields and connections")
    senses = root.findall("Sense")
    number = _indices([selector["sense"]], len(senses), f"{identifier} sense")[0]
    sense = senses[number - 1]
    _check_children(sense, _SENSE_FIELDS, {"Connection"}, identifier)
    fields = selector["fields"]
    if (not isinstance(fields, list) or not fields
            or any(not isinstance(field, str) or field not in FIELD_LABELS for field in fields)
            or len(fields) != len(set(fields))):
        raise ValueError(f"{identifier}: expected unique permitted explanation fields")
    paragraphs = []
    for field in fields:
        value = normalize_ninjal_text(sense.findtext(field), f"{identifier} {field}")
        if not value:
            raise ValueError(f"{identifier}: selected field {field} is empty")
        paragraphs.append(f"{FIELD_LABELS[field]}：\n{value}")
    connections = sense.findall("Connection")
    selected_connections = _indices(
        selector["connections"], len(connections), f"{identifier} connections"
    )
    forms = []
    for index in selected_connections:
        connection = connections[index - 1]
        _check_children(connection, {"ConnectionType", "ExampleSet"}, {"ExampleSet"}, identifier)
        value = normalize_ninjal_text(
            connection.findtext("ConnectionType"), f"{identifier} connection {index}"
        )
        if not value:
            raise ValueError(f"{identifier}: selected connection {index} is empty")
        forms.append(value)
    if forms:
        paragraphs.append("接続：\n" + "\n".join(forms))
    return {
        "id": identifier,
        "sourceID": source["id"],
        "title": title,
        "targetLanguage": "ja",
        "contentLanguage": "ja",
        "aliases": list(reference["aliases"]),
        "excerpt": "\n\n".join(paragraphs),
        "sourceURL": reference["sourceURL"],
        "revision": source["snapshot"]["revision"],
        "observedAt": reference["reviewedAt"],
        "credits": [source["attribution"]],
        "examples": [],
        "sourceSHA256": source["snapshot"]["assets"]["archive.zip"]["sha256"],
        "nativeEntryID": reference["entryID"],
        "locator": {
            "asset": "archive.zip",
            "entry": reference["entryID"],
            "sense": number,
            "fields": list(fields),
            "connections": list(selected_connections),
        },
    }


def resolve_ninjal(source, references, blobs):
    """Resolve selected senses and recheck data/notice hashes for direct callers."""
    if (source.get("id") != "ninjal" or source.get("licenseID") != "CC-BY-4.0"
            or source.get("licenseURL") != "https://creativecommons.org/licenses/by/4.0/"):
        raise ValueError("NINJAL requires its verified CC BY 4.0 source metadata")
    if "readme.txt" not in blobs:
        raise ValueError("NINJAL requires the verified publisher license notice")
    assets = source.get("snapshot", {}).get("assets", {})
    for name in ("archive.zip", "readme.txt"):
        blob = blobs.get(name)
        if (not isinstance(blob, bytes)
                or hashlib.sha256(blob).hexdigest() != assets.get(name, {}).get("sha256")):
            raise ValueError(f"NINJAL: SHA-256 mismatch or missing verified bytes for {name}")
    try:
        # The publisher mixes UTF-8 names with unflagged Windows Japanese names.
        # Explicit CP932 also works on Python 3.11, without Unicode ZIP extras.
        archive = zipfile.ZipFile(io.BytesIO(blobs["archive.zip"]), metadata_encoding="cp932")
    except (KeyError, zipfile.BadZipFile) as error:
        raise ValueError("NINJAL requires a valid archive.zip") from error
    with archive:
        members = archive.infolist()
        if len(members) > 4096 or sum(item.file_size for item in members) > _MAX_ARCHIVE_BYTES:
            raise ValueError("NINJAL archive exceeds the supported size")
        names = set()
        for item in members:
            if item.filename in names:
                raise ValueError(f"NINJAL archive has duplicate entry {item.filename}")
            names.add(item.filename)
            mode = item.external_attr >> 16
            if ("\0" in item.orig_filename or not _safe_member(item.filename)
                    or item.is_dir() or stat.S_ISLNK(mode)
                    or item.flag_bits & 1 or item.file_size > _MAX_MEMBER_BYTES):
                raise ValueError(f"NINJAL archive has unsafe or unsupported entry {item.filename}")
        parsed, results, identifiers = {}, [], set()
        for reference in references:
            if reference["id"] in identifiers:
                raise ValueError(f"Duplicate NINJAL reference {reference['id']}")
            identifiers.add(reference["id"])
            name = reference["entryID"]
            if not _safe_member(name) or name not in names:
                raise ValueError(f"{reference['id']}: selected archive entry is missing or unsafe")
            if name not in parsed:
                try:
                    parsed[name] = _xml_entry(archive.read(name), name)
                except (zipfile.BadZipFile, RuntimeError, NotImplementedError) as error:
                    raise ValueError(f"{name}: unreadable archive member") from error
            results.append(_resolve_entry(source, reference, parsed[name]))
        return results
