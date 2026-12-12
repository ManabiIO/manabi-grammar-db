"""Validate the pinned, prose-free JGram relationship snapshot for database builds."""

import hashlib
import json
from pathlib import Path

CANONICAL_RELATIONSHIP_ROWS_SHA256 = "5e8ff0d23670565258f3e2c7671b0ea0170d526d2d10c534dcf720445155ac77"


def relationship_rows_sha256(links):
    """Hash compact canonical JSON of relationship objects, independent of key order."""
    canonical = json.dumps(links, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def load_relationships(
    path, registry, *, expected_count=788,
    expected_rows_sha256=CANONICAL_RELATIONSHIP_ROWS_SHA256,
):
    """Load IDs and positions only, checking archive pin, endpoints, and canonical row digest."""
    path = Path(path)
    raw = json.loads(path.read_text(encoding="utf-8"))
    if set(raw) != {"schemaVersion", "archiveSHA256", "relatedEntries"} or raw["schemaVersion"] != 1:
        raise ValueError(f"{path}: unsupported JGram relationship snapshot")

    source = next((item for item in registry["sources"] if item["id"] == "takoboto"), None)
    if source is None or "release" not in source:
        raise ValueError("The reference registry has no pinned Takoboto archive")
    expected_sha256 = source["release"]["assets"]["grammar.sqlite"]
    if raw["archiveSHA256"] != expected_sha256:
        raise ValueError(f"{path}: JGram relationship archive SHA-256 does not match the registry pin")

    entry_references = {}
    for reference in registry["references"]:
        if reference["sourceID"] != "takoboto":
            continue
        entry_id = reference.get("entryID")
        if type(entry_id) is not int or entry_id in entry_references:
            raise ValueError(f"Duplicate or invalid Takoboto entry reference: {entry_id}")
        if reference["id"] != f"takoboto:{entry_id}":
            raise ValueError(f"Takoboto reference ID disagrees with entry ID: {reference['id']}")
        entry_references[entry_id] = reference

    positions = set()
    links = []
    for index, link in enumerate(raw["relatedEntries"]):
        if set(link) != {"originEntryID", "targetEntryID", "position"}:
            raise ValueError(f"{path}: relationship {index} must contain only endpoint IDs and position")
        origin, target, position = link["originEntryID"], link["targetEntryID"], link["position"]
        if type(origin) is not int or type(target) is not int or type(position) is not int or position < 0:
            raise ValueError(f"{path}: invalid relationship endpoint or position at row {index}")
        if origin not in entry_references or target not in entry_references:
            raise ValueError(f"{path}: relationship endpoint is missing from Takoboto references at row {index}")
        key = (origin, position)
        if key in positions:
            raise ValueError(f"{path}: duplicate relationship position {position} for entry {origin}")
        positions.add(key)
        links.append(link)
    if expected_count is not None and len(links) != expected_count:
        raise ValueError(f"{path}: expected {expected_count} relationships, found {len(links)}")
    if relationship_rows_sha256(links) != expected_rows_sha256:
        raise ValueError(f"{path}: JGram relationship rows do not match the canonical archive digest")
    return source, entry_references, links


def normalize_relationships(
    snapshot_path, registry, rows, *, expected_count=788,
    expected_rows_sha256=CANONICAL_RELATIONSHIP_ROWS_SHA256,
):
    """Resolve pinned archive entry IDs to current reference and grammar identities."""
    source, references, links = load_relationships(
        snapshot_path, registry, expected_count=expected_count,
        expected_rows_sha256=expected_rows_sha256,
    )
    bindings = {}
    bound_rules = set()
    for binding in registry["bindings"]:
        for reference_id in binding["references"]:
            if reference_id.startswith("takoboto:"):
                if reference_id in bindings:
                    raise ValueError(f"Multiple active Takoboto rule bindings for {reference_id}")
                if binding["ruleID"] in bound_rules:
                    raise ValueError(f"Multiple Takoboto entries for rule {binding['ruleID']}")
                bound_rules.add(binding["ruleID"])
                bindings[reference_id] = binding

    rules = {}
    for target_language, headword, variant, data in rows:
        rule_id = data.get("ruleID")
        if rule_id:
            if rule_id in rules:
                raise ValueError(f"Duplicate grammar rule ID {rule_id}")
            rules[rule_id] = (target_language, data.get("ruleVersion"), headword, variant)

    resolved = {}
    for entry_id, reference in references.items():
        reference_id = reference["id"]
        binding = bindings.get(reference_id)
        if binding is None:
            raise ValueError(f"Missing current Takoboto rule binding for {reference_id}")
        rule = rules.get(binding["ruleID"])
        if rule is None:
            raise ValueError(f"No current grammar row for Takoboto reference {reference_id}")
        if (rule[0] != reference["targetLanguage"] or rule[1] != binding["ruleVersion"]
                or binding["readerLanguage"] != reference["contentLanguage"]):
            raise ValueError(f"Stale Takoboto rule binding for {reference_id}/{binding['ruleID']}")
        resolved[entry_id] = (reference, binding, rule)

    release = source["release"]
    repository = release["repository"].rstrip("/")
    tag = release["tag"]
    archive_url = f"{repository}/releases/download/{tag}/grammar.sqlite"
    attribution_url = f"{repository}/releases/download/{tag}/ATTRIBUTION.md"
    archive_sha256 = release["assets"]["grammar.sqlite"]
    result = []
    for link in links:
        origin_id, target_id = link["originEntryID"], link["targetEntryID"]
        try:
            origin_ref, origin_binding, origin_rule = resolved[origin_id]
            target_ref, target_binding, target_rule = resolved[target_id]
        except KeyError as error:
            raise ValueError(f"Relationship endpoint lacks a current rule binding: {error.args[0]}") from error
        result.append({
            "originReferenceID": origin_ref["id"],
            "originRuleID": origin_binding["ruleID"],
            "originRuleVersion": origin_binding["ruleVersion"],
            "targetReferenceID": target_ref["id"],
            "targetRuleID": target_binding["ruleID"],
            "targetRuleVersion": target_binding["ruleVersion"],
            "position": link["position"],
            "sourceID": source["id"],
            "sourceName": source["name"],
            "attribution": source["attribution"],
            "licenseID": source["licenseID"],
            "licenseURL": source["licenseURL"],
            "sourceURL": target_ref["sourceURL"],
            "attributionURL": attribution_url,
            "archiveTag": tag,
            "archiveCommit": release["commit"],
            "archiveSHA256": archive_sha256,
            "archiveURL": archive_url,
        })
    return result
