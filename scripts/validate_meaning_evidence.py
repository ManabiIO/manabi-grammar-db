#!/usr/bin/env python3
"""Validate scoped citations and review state for authored Meaning sections."""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from pathlib import Path
from urllib.parse import parse_qsl, quote, unquote, urlencode, urlsplit, urlunsplit

from markdown_it import MarkdownIt
from markdown_it.token import Token

from content import (
    LANG_DIR_RE,
    LANG_FILE_RE,
    ROOT,
    entry_identity,
    load_yaml,
    parse_markdown_sections,
    validate_example_provenance,
    web_url,
)

MANIFEST = ROOT / "docs/meaning-evidence.json"
NINJAL_DOI = "https://doi.org/10.15084/0002000610"
JLSE_SITE = "https://japanese.stackexchange.com"
TRACKING_QUERY_KEYS = frozenset({"fbclid", "gclid", "mc_cid", "mc_eid", "igshid"})


def https_url(value: str) -> bool:
    return web_url(value) and urlsplit(value).scheme == "https"


def has_tracking_query(value: str) -> bool:
    for key, _ in parse_qsl(urlsplit(value).query, keep_blank_values=True):
        lowered = key.lower()
        if lowered in TRACKING_QUERY_KEYS or lowered.startswith("utm_"):
            return True
    return False


def has_unsafe_path_segments(path: str) -> bool:
    if "\\" in path or "%5c" in path.lower():
        return True
    decoded = unquote(path)
    if "\\" in decoded:
        return True
    for raw_seg, dec_seg in zip(path.split("/"), decoded.split("/")):
        if raw_seg in (".", "..") or dec_seg in (".", ".."):
            return True
    return False


def path_matches_prefix(path: str, prefix: str) -> bool:
    if prefix.endswith("/"):
        return path.startswith(prefix)
    return path == prefix or path.startswith(prefix + "/")


def load_optional_trusted_hosts(root: Path) -> dict[str, dict] | None:
    path = root / "references/trusted-sources.json"
    if not path.is_file():
        return None
    data = json.loads(path.read_text(encoding="utf-8"))
    hosts = data.get("hosts")
    return hosts if isinstance(hosts, dict) else None


def uncited_claim_blocks(markdown: str) -> list[str]:
    """Return non-heading inline prose blocks that contain no Markdown citation link."""
    tokens = MarkdownIt("commonmark").parse(markdown)
    in_heading = False
    uncited: list[str] = []
    for token in tokens:
        if token.type == "heading_open":
            in_heading = True
        elif token.type == "heading_close":
            in_heading = False
        elif token.type == "inline" and not in_heading:
            children = token.children or []
            has_link = any(child.type == "link_open" and child.attrGet("href") for child in children)
            text = inline_text(children)
            if text and not has_link:
                uncited.append(text)
    return uncited


def canonical_url(value: str) -> str:
    parsed = urlsplit(value)
    path = quote(unquote(parsed.path), safe="/%:@-._~!$&'()*+,;=")
    query = urlencode(sorted(parse_qsl(parsed.query, keep_blank_values=True)), doseq=True, quote_via=quote)
    return urlunsplit((parsed.scheme.lower(), parsed.netloc.lower(), path, query, parsed.fragment))


def inline_text(tokens: list[Token]) -> str:
    """Read rendered prose without code or link destinations."""
    pieces = []
    for token in tokens:
        if token.type == "text":
            pieces.append(token.content)
        elif token.type in {"softbreak", "hardbreak", "code_inline"}:
            pieces.append(" ")
    return " ".join("".join(pieces).split())


def citation_notes(markdown: str) -> dict[str, list[str]]:
    """Index each CommonMark link by the prose that can describe its scope."""
    notes: dict[str, list[str]] = {}
    for token in MarkdownIt("commonmark").parse(markdown):
        if token.type != "inline":
            continue
        children = token.children or []
        links = [
            (index, child.attrGet("href"))
            for index, child in enumerate(children)
            if child.type == "link_open"
        ]
        for position, (start, url) in enumerate(links):
            if not url:
                continue
            if len(links) == 1:
                # A lone inline citation can follow or precede the supporting prose.
                note = children
            else:
                # With several citations, each link introduces its own scope.
                end = links[position + 1][0] if position + 1 < len(links) else len(children)
                note = children[start:end]
            notes.setdefault(canonical_url(url), []).append(inline_text(note))
    return notes


def citation_error(
    notes: dict[str, list[str]], url: str, scope: str, kind: str, identifier: str
) -> str | None:
    if url not in notes:
        return f"{kind} URL is not a Markdown link in Meaning: {identifier}"
    normalized_scope = " ".join(scope.split())
    if not any(normalized_scope in note for note in notes[url]):
        return f"{kind} scope is not readable beside its citation: {identifier}"
    return None


def registered_urls(reference: dict) -> list[str]:
    source_id = reference.get("sourceID")
    if source_id in ("wiktionary", "jawiktionary"):
        edition = "ja" if source_id == "jawiktionary" else "en"
        return [
            f"https://{edition}.wiktionary.org/w/index.php?title="
            + quote(reference["pageTitle"].replace(" ", "_"), safe="")
            + "&oldid="
            + str(reference["revision"])
        ]
    if source_id == "jlse":
        answer_id = reference.get("answerID")
        revision_number = reference.get("revisionNumber")
        urls = []
        if answer_id is not None and revision_number is not None:
            urls.append(f"{JLSE_SITE}/revisions/{answer_id}/{revision_number}")
        if answer_id is not None:
            urls.append(f"{JLSE_SITE}/a/{answer_id}")
        return urls
    if source_id == "ninjal":
        return [NINJAL_DOI]
    url = reference.get("sourceURL")
    return [url] if isinstance(url, str) and url else []


def registered_url(reference: dict) -> str | None:
    urls = registered_urls(reference)
    return urls[0] if urls else None


def registry_indexes(registry: dict) -> tuple[dict, dict]:
    return (
        {item["id"]: item for item in registry["references"]},
        {
            item["ruleID"]: set(item["references"])
            for item in registry["bindings"]
            if item["readerLanguage"] == "en"
        },
    )


def locale_registry_bindings(registry: dict) -> dict[tuple[str, str], set[str]]:
    return {
        (item["ruleID"], item["readerLanguage"]): set(item["references"])
        for item in registry["bindings"]
    }


def bind_example_reading_reviews(relative: str, record: dict, yaml_data: dict) -> dict:
    """Bind each review to one exact general-English example in this entry."""
    groups = record.get("exampleReadingReviews", [])
    if not isinstance(groups, list):
        raise ValueError(f"{relative}: exampleReadingReviews must be a list")
    if not groups:
        return {}
    sources = {
        source["id"]: source for source in record["sources"]
        if isinstance(source, dict) and isinstance(source.get("id"), str)
        and source.get("kind") in {"bound", "registry-reference", "independent"}
        and not source["id"].startswith("tatoeba:")
    }
    english_examples = [
        (item["sentence"], item["translations"]["en"])
        for item in yaml_data.get("exampleSentences", [])
        if "en" in item.get("translations", {})
    ]
    reviews = {}
    for number, group in enumerate(groups, 1):
        prefix = f"{relative}: example reading review {number}"
        if not isinstance(group, dict):
            raise ValueError(f"{prefix} must be an object")
        reading = group.get("reading")
        source_ids = group.get("sourceIDs")
        examples = group.get("examples")
        if not isinstance(reading, str) or not reading.strip():
            raise ValueError(f"{prefix} needs a reading")
        if (not isinstance(source_ids, list) or not source_ids
                or not all(isinstance(source_id, str) and source_id for source_id in source_ids)
                or len(source_ids) != len(set(source_ids))):
            raise ValueError(f"{prefix} needs unique source IDs")
        for source_id in source_ids:
            if source_id not in sources:
                raise ValueError(f"{prefix} refers to an unbound grammar source: {source_id}")
        if not isinstance(examples, dict) or not examples:
            raise ValueError(f"{prefix} needs reviewed examples")
        for sentence, english in examples.items():
            pair = sentence, english
            if not isinstance(english, str) or english_examples.count(pair) != 1:
                raise ValueError(f"{prefix} must match one exact YAML en example: {sentence!r}")
            if pair in reviews:
                raise ValueError(f"{prefix} duplicates a reviewed YAML example: {sentence!r}")
            reviews[pair] = {
                "reading": reading,
                "sources": [{key: sources[source_id][key] for key in ("id", "label", "url")}
                            for source_id in source_ids],
            }
    return reviews


def validate_record(
    relative: str,
    meaning: str,
    record: dict,
    yaml_data: dict,
    yaml_rule_id: str,
    bound_ids: set[str],
    reference_ids: dict[str, dict],
    trusted_hosts: dict[str, dict] | None = None,
) -> list[str]:
    errors = []
    if not isinstance(yaml_rule_id, str) or not yaml_rule_id or record.get("ruleID") != yaml_rule_id:
        errors.append(f"{relative}: inventory ruleID does not match its filename-bound YAML entry")
    digest = hashlib.sha256(meaning.encode("utf-8")).hexdigest()
    if record.get("meaningSHA256") != digest:
        errors.append(f"{relative}: Meaning changed; review evidence and update its inventory hash")
    if record.get("status") not in {"partial", "verified"}:
        errors.append(f"{relative}: evidence status must be partial or verified")
    if record.get("status") == "partial" and not record.get("uncovered"):
        errors.append(f"{relative}: partial evidence must describe its uncovered claims")
    if record.get("status") == "verified" and record.get("uncovered"):
        errors.append(f"{relative}: verified evidence must not declare uncovered claims")
    if record.get("status") == "verified":
        uncited = uncited_claim_blocks(meaning)
        if uncited:
            errors.append(
                f"{relative}: verified Meaning has {len(uncited)} uncited prose block(s); "
                f"first uncited claim: {uncited[0][:80]!r}"
            )
    if not record.get("exampleProvenance"):
        errors.append(f"{relative}: example provenance state must be recorded")

    sources = record.get("sources")
    if not isinstance(sources, list) or not sources:
        return errors + [f"{relative}: at least one scoped source is required"]
    attributions = record.get("exampleAttributions", [])
    if not isinstance(attributions, list):
        errors.append(f"{relative}: exampleAttributions must be a list")
        attributions = []

    source_urls = set()
    source_ids = set()
    attribution_ids = set()
    notes = citation_notes(meaning)
    yaml_examples = yaml_data.get("exampleSentences", [])
    provenance_records = {}
    license_urls = set()
    for example in yaml_examples:
        provenance = example.get("provenance")
        if not provenance or provenance.get("provider") != "Tatoeba":
            continue
        for role in ("original", "translation"):
            if role == "translation" and provenance.get("translationRelation") == "original-only":
                continue
            source_record = provenance[role]
            provenance_records[(source_record["language"], source_record["sentenceID"])] = (
                example,
                provenance,
                role,
                source_record,
            )
        license_urls.add(canonical_url(provenance["license"]["url"]))
    matched_provenance_records = set()
    for source in sources:
        if not isinstance(source, dict):
            errors.append(f"{relative}: source records must be objects")
            continue
        source_id = source.get("id")
        url = source.get("url")
        scope = source.get("scope")
        label = source.get("label")
        kind = source.get("kind")
        if not all(
            isinstance(value, str) and value.strip()
            for value in (source_id, url, scope, label, kind)
        ):
            errors.append(f"{relative}: source records need id, kind, label, URL, and scope")
            continue
        if not https_url(url):
            errors.append(f"{relative}: source URL must be a safe HTTPS URL: {source_id}")
        elif has_tracking_query(url):
            errors.append(f"{relative}: source URL must not contain tracking parameters: {source_id}")
        elif has_unsafe_path_segments(urlsplit(url).path):
            errors.append(f"{relative}: source URL path contains unsafe dot or backslash segments: {source_id}")
        if source_id in source_ids:
            errors.append(f"{relative}: duplicate source record {source_id}")
        source_ids.add(source_id)
        if record.get("status") == "verified" and source_id.startswith("tatoeba:"):
            errors.append(
                f"{relative}: verified Meaning must keep Tatoeba records in exampleAttributions, not sources: {source_id}"
            )
        canonical = canonical_url(url)
        source_urls.add(canonical)
        problem = citation_error(notes, canonical, scope, "source", source_id)
        if problem:
            errors.append(f"{relative}: {problem}")

        reference = reference_ids.get(source_id)
        if kind == "bound":
            if source_id not in bound_ids or reference is None:
                errors.append(f"{relative}: source is marked bound but not bound to this ruleID: {source_id}")
            else:
                expected_urls = [canonical_url(candidate) for candidate in registered_urls(reference)]
                if not expected_urls:
                    errors.append(f"{relative}: bound source has no resolvable registered URL: {source_id}")
                elif canonical not in expected_urls:
                    errors.append(f"{relative}: source URL disagrees with registry: {source_id}")
        elif kind == "registry-reference":
            if reference is None:
                errors.append(f"{relative}: registry reference does not resolve: {source_id}")
            else:
                expected_urls = [canonical_url(candidate) for candidate in registered_urls(reference)]
                if expected_urls and canonical not in expected_urls:
                    errors.append(f"{relative}: source URL disagrees with registry: {source_id}")
            if source_id in bound_ids:
                errors.append(f"{relative}: bound source is mislabeled as an additional registry reference: {source_id}")
        elif kind == "independent":
            if reference is not None:
                errors.append(f"{relative}: registry-backed source is mislabeled independent: {source_id}")
            elif trusted_hosts is not None and https_url(url):
                parsed = urlsplit(url)
                host = (parsed.hostname or "").lower()
                meta = trusted_hosts.get(host)
                if meta is None or meta.get("humanMade") is not True or meta.get("tier") == "corpus_provenance":
                    errors.append(f"{relative}: independent source host {host!r} is not an approved grammar source: {source_id}")
                else:
                    prefixes = meta.get("allowedPathPrefixes")
                    if prefixes and not any(path_matches_prefix(parsed.path, prefix) for prefix in prefixes):
                        errors.append(f"{relative}: independent source URL path is outside pinned prefixes: {source_id}")
        else:
            errors.append(f"{relative}: unknown source kind {kind!r}")

    if source_ids and not any(not sid.startswith("tatoeba:") for sid in source_ids):
        errors.append(f"{relative}: at least one non-Tatoeba grammar authority source is required")

    for attribution in attributions:
        if not isinstance(attribution, dict):
            errors.append(f"{relative}: example attribution records must be objects")
            continue
        attribution_id = attribution.get("id")
        url = attribution.get("url")
        scope = attribution.get("scope")
        label = attribution.get("label")
        if not all(
            isinstance(value, str) and value.strip()
            for value in (attribution_id, url, scope, label)
        ):
            errors.append(f"{relative}: example attribution records need id, label, URL, and scope")
            continue
        if attribution.get("kind") != "attribution":
            errors.append(f"{relative}: example attribution must use kind 'attribution': {attribution_id}")
        if attribution_id in source_ids or attribution_id in attribution_ids:
            errors.append(f"{relative}: duplicate source or attribution record {attribution_id}")
        attribution_ids.add(attribution_id)
        if not https_url(url):
            errors.append(f"{relative}: attribution URL must be a safe HTTPS URL: {attribution_id}")
        elif has_tracking_query(url):
            errors.append(f"{relative}: attribution URL must not contain tracking parameters: {attribution_id}")
        elif has_unsafe_path_segments(urlsplit(url).path):
            errors.append(f"{relative}: attribution URL path contains unsafe dot or backslash segments: {attribution_id}")
        canonical = canonical_url(url)
        source_urls.add(canonical)
        if attribution_id.startswith("tatoeba:") and "-sentence-" in attribution_id:
            language = attribution.get("language")
            sentence_id = attribution.get("sentenceID")
            key = (language, str(sentence_id))
            linked_record = provenance_records.get(key)
            if linked_record is None:
                errors.append(f"{relative}: Tatoeba attribution has no matching YAML provenance record: {attribution_id}")
            else:
                example, provenance, role, source_record = linked_record
                expected_id = f"tatoeba:{language}-sentence-{sentence_id}"
                if attribution_id != expected_id:
                    errors.append(f"{relative}: Tatoeba attribution ID disagrees with its language and native ID: {attribution_id}")
                for field in ("url", "currentOwner", "publishedText", "publishedTextSHA256"):
                    if attribution.get(field) != source_record.get(field):
                        errors.append(f"{relative}: Tatoeba attribution {field} disagrees with YAML provenance: {attribution_id}")
                if attribution.get("exampleSentence") != example.get("sentence"):
                    errors.append(f"{relative}: Tatoeba attribution is bound to the wrong example sentence: {attribution_id}")
                if role == "translation":
                    relation = provenance["translationRelation"]
                    if attribution.get("translationRelation") != relation:
                        errors.append(f"{relative}: Tatoeba translation relation disagrees with YAML provenance: {attribution_id}")
                    if relation == "alternative":
                        current_text = example.get("translations", {}).get(language)
                        if attribution.get("editorialText") != current_text:
                            errors.append(f"{relative}: alternate Tatoeba translation must retain the Manabi editorial text: {attribution_id}")
                matched_provenance_records.add(key)
        elif attribution_id == "tatoeba:cc-by-2.0-fr":
            if canonical not in license_urls:
                errors.append(f"{relative}: Tatoeba license attribution disagrees with YAML provenance")
        else:
            problem = citation_error(notes, canonical, scope, "attribution", attribution_id)
            if problem:
                errors.append(f"{relative}: {problem}")

    for language, sentence_id in sorted(set(provenance_records) - matched_provenance_records):
        errors.append(f"{relative}: YAML Tatoeba record is missing from example attributions: {language}:{sentence_id}")

    missing_bound = bound_ids - source_ids
    for source_id in sorted(missing_bound):
        errors.append(f"{relative}: bound reference is missing from the evidence notes: {source_id}")
    for url in sorted(notes.keys() - source_urls):
        errors.append(f"{relative}: linked source URL is absent from evidence inventory: {url}")
    if not errors:
        try:
            bind_example_reading_reviews(relative, record, yaml_data)
        except ValueError as error:
            errors.append(str(error))
    return errors


def validate(
    root: Path = ROOT,
    manifest_path: Path = MANIFEST,
    manifest_data: dict | None = None,
) -> list[str]:
    manifest = manifest_data if manifest_data is not None else json.loads(
        manifest_path.read_text(encoding="utf-8")
    )
    registry = json.loads((root / "references/registry.json").read_text(encoding="utf-8"))
    reference_ids, _ = registry_indexes(registry)
    locale_bindings = locale_registry_bindings(registry)
    trusted_hosts = load_optional_trusted_hosts(root)
    errors: list[str] = []
    if not isinstance(manifest, dict):
        return ["meaning evidence inventory must be an object"]
    if manifest.get("schemaVersion") != 1:
        errors.append("meaning evidence inventory must use schemaVersion 1")
    records = manifest.get("entries")
    if not isinstance(records, list):
        return errors + ["meaning evidence inventory entries must be a list"]

    indexed: dict[str, dict] = {}
    for record in records:
        if not isinstance(record, dict):
            errors.append("meaning evidence inventory record must be an object")
            continue
        path = record.get("path")
        if not isinstance(path, str) or path in indexed:
            errors.append(f"invalid or duplicate evidence path: {path!r}")
            continue
        indexed[path] = record

    current: set[str] = set()
    for directory in sorted(root.iterdir()):
        if not directory.is_dir():
            continue
        dir_match = LANG_DIR_RE.fullmatch(directory.name)
        if not dir_match:
            continue
        target_language = dir_match[1]
        for path in sorted(directory.glob("*.md")):
            file_match = LANG_FILE_RE.fullmatch(path.name)
            if not file_match:
                continue
            stem, reader_language = file_match["stem"], file_match["lang"]
            text = path.read_text(encoding="utf-8")
            relative = path.relative_to(root).as_posix()
            try:
                headword, _variant = entry_identity(stem)
                sections = parse_markdown_sections(text, headword, relative)
            except ValueError as error:
                errors.append(str(error))
                continue
            meaning = sections.get("Meaning")
            if meaning is None:
                continue
            current.add(relative)
            record = indexed.get(relative)
            if record is None:
                errors.append(f"{relative}: missing evidence inventory record")
                continue
            yaml_path = directory / f"{stem}.yaml"
            try:
                yaml_data = load_yaml(yaml_path.read_text(encoding="utf-8"), yaml_path)
            except (OSError, ValueError) as error:
                errors.append(f"{relative}: could not load bound YAML entry: {error}")
                continue
            try:
                validate_example_provenance(yaml_data, target_language, relative)
            except ValueError as error:
                errors.append(str(error))
                continue
            rule_id = yaml_data.get("ruleID")
            errors.extend(
                validate_record(
                    relative,
                    meaning,
                    record,
                    yaml_data,
                    rule_id,
                    locale_bindings.get((rule_id, reader_language), set()),
                    reference_ids,
                    trusted_hosts=trusted_hosts,
                )
            )

    for path in sorted(set(indexed) - current):
        errors.append(f"{path}: stale evidence inventory record; no Meaning section")
    return errors


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--export-bound-sources", action="store_true",
                        help="Emit validated English Meaning hashes and bound source identities as JSON")
    args = parser.parse_args()
    try:
        inventory = json.loads(MANIFEST.read_text(encoding="utf-8"))
        errors = validate(manifest_data=inventory)
    except (OSError, json.JSONDecodeError, ValueError) as error:
        print(f"::error::{error}")
        return 1
    if errors:
        for error in errors:
            print(f"::error::{error}")
        return 1
    if args.export_bound_sources:
        print(json.dumps([{
            "ruleID": record["ruleID"],
            "meaningSHA256": record["meaningSHA256"],
            "boundSources": [{"id": source["id"], "url": source["url"]}
                             for source in record["sources"] if source["kind"] == "bound"],
        } for record in inventory["entries"]], ensure_ascii=False))
    else:
        print("Validated scoped citations and review state for all English Meaning sections.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
