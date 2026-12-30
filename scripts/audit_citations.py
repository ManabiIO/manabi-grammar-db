#!/usr/bin/env python3
"""End-to-end audit of claim citations tracing back to trustworthy human-made sources."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import json
from pathlib import Path
import re
import sys
from urllib.parse import parse_qsl, unquote, urldefrag, urlsplit

import jlpt_levels
import jgram_glosses
import wiktionary_relationships
from audit_guide_fragments import PDF_PAGE, heading_key
from audit_coverage import _guide_page_key
from content import (
    ROOT,
    collect_public_rows,
    effective_jmdict_mappings,
    load_registry,
    public_catalog,
    validate_guides,
    web_url,
)
from validate_meaning_evidence import validate as validate_meaning_evidence

SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
ISO_DATE_RE = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}$")
JGRAM_ANNOT_KEY_RE = re.compile(r"^[0-9a-f]{64}/[0-9]+$")
NINJAL_ID_RE = re.compile(r"^ninjal:[0-9a-f]{16}\.[1-9][0-9]*$")
NINJAL_COMP_KEY_RE = re.compile(r"^ninjal:[0-9a-f]{16}\.[1-9][0-9]*/(similar|related|contrasting)/[0-9]+$")
TRACKING_QUERY_PREFIXES = ("utm_",)
TRACKING_QUERY_KEYS = frozenset({"fbclid", "gclid", "mc_cid", "mc_eid", "igshid"})
MANABI_DOC_PREFIX = "/ManabiIO/manabi-grammar-db/blob/main/"

VALID_TIERS = frozenset({
    "academic_institutional",
    "reference_lexicon",
    "community_qa",
    "human_authored_guide",
    "primary_attestation",
    "corpus_provenance",
})
EXTERNAL_LINK_TIERS = VALID_TIERS - {"corpus_provenance"}
HUMAN_EVIDENCE_TIERS = frozenset({"academic_institutional", "corpus_provenance"})


BAD_PERCENT_RE = re.compile(r"%(?![0-9a-fA-F]{2})")


def is_https_ascii_url(value: str) -> bool:
    if not isinstance(value, str) or not web_url(value):
        return False
    if any(ord(ch) > 127 for ch in value):
        return False
    if BAD_PERCENT_RE.search(value):
        return False
    return urlsplit(value).scheme == "https"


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


def has_tracking_query(url: str) -> bool:
    for key, _ in parse_qsl(urlsplit(url).query, keep_blank_values=True):
        lowered = key.lower()
        if lowered in TRACKING_QUERY_KEYS or any(lowered.startswith(prefix) for prefix in TRACKING_QUERY_PREFIXES):
            return True
    return False


def load_trusted_sources(path: Path) -> dict[str, dict]:
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or data.get("schemaVersion") != 1:
        raise ValueError(f"{path}: trusted-sources registry must use schemaVersion 1")
    hosts = data.get("hosts")
    if not isinstance(hosts, dict) or not hosts:
        raise ValueError(f"{path}: trusted-sources hosts must be a non-empty object")
    normalized: dict[str, dict] = {}
    for host, meta in hosts.items():
        if not isinstance(host, str) or host != host.lower() or not host.strip():
            raise ValueError(f"{path}: invalid host key {host!r}")
        if not isinstance(meta, dict):
            raise ValueError(f"{path}: host entry must be an object: {host}")
        if meta.get("tier") not in VALID_TIERS:
            raise ValueError(f"{path}: unknown tier {meta.get('tier')!r} for host {host}")
        if meta.get("humanMade") is not True:
            raise ValueError(f"{path}: host must be verified humanMade=true: {host}")
        if not isinstance(meta.get("name"), str) or not meta["name"].strip():
            raise ValueError(f"{path}: host needs a non-empty name: {host}")
        if not isinstance(meta.get("rationale"), str) or not meta["rationale"].strip():
            raise ValueError(f"{path}: host needs a non-empty rationale: {host}")
        allowed = meta.get("allowedURLs")
        if allowed is not None and (
            not isinstance(allowed, list) or not allowed
            or any(not is_https_ascii_url(url) or urlsplit(url).netloc != host for url in allowed)
            or len(set(allowed)) != len(allowed)
        ):
            raise ValueError(f"{path}: allowedURLs must list unique HTTPS URLs on {host}")
        prefixes = meta.get("allowedPathPrefixes")
        if prefixes is not None:
            if (
                not isinstance(prefixes, list)
                or not prefixes
                or not all(isinstance(p, str) and p.startswith("/") for p in prefixes)
            ):
                raise ValueError(f"{path}: allowedPathPrefixes must be a non-empty list of '/'-prefixed paths: {host}")
        rev_param = meta.get("requireRevisionParam")
        if rev_param is not None and (not isinstance(rev_param, str) or not rev_param.strip()):
            raise ValueError(f"{path}: requireRevisionParam must be a non-empty string: {host}")
        normalized[host] = meta
    return normalized


def check_trusted_url(
    url: str,
    trusted_hosts: dict[str, dict],
    *,
    allowed_tiers: frozenset[str] = VALID_TIERS,
    enforce_revision_param: bool = False,
) -> tuple[str | None, dict | None]:
    if not is_https_ascii_url(url):
        return f"URL must be ASCII HTTPS: {url}", None
    if has_tracking_query(url):
        return f"URL contains tracking query parameters: {url}", None
    parsed = urlsplit(url)
    if has_unsafe_path_segments(parsed.path):
        return f"URL path contains unsafe dot or backslash segments: {url}", None
    host = (parsed.hostname or "").lower()
    meta = trusted_hosts.get(host)
    if meta is None:
        return f"untrusted or unclassified source host {host!r} ({url})", None
    if meta["tier"] not in allowed_tiers:
        return f"source host {host!r} (tier {meta['tier']!r}) is not allowed in this citation role ({url})", meta
    prefixes = meta.get("allowedPathPrefixes")
    if "allowedURLs" in meta and url not in meta["allowedURLs"]:
        return f"URL on {host!r} is outside reviewed allowedURLs ({url})", meta
    if prefixes is not None and not any(path_matches_prefix(parsed.path, prefix) for prefix in prefixes):
        return f"URL path on {host!r} is outside pinned allowedPathPrefixes ({url})", meta
    if enforce_revision_param:
        rev_param = meta.get("requireRevisionParam")
        if rev_param:
            params = dict(parse_qsl(parsed.query, keep_blank_values=True))
            val = params.get(rev_param, "")
            if not val.isdecimal() or int(val) <= 0:
                return f"URL on {host!r} must pin a positive '{rev_param}' revision parameter ({url})", meta
    return None, meta


def _audit_registry_sources(registry: dict, rows: list, trusted_hosts: dict[str, dict]) -> tuple[list[str], dict]:
    errors: list[str] = []
    sources_by_id = {}
    for source in registry["sources"]:
        sid = source["id"]
        sources_by_id[sid] = source
        err, _ = check_trusted_url(source.get("licenseURL", ""), trusted_hosts)
        if err:
            errors.append(f"registry source {sid}: licenseURL {err}")
        if not isinstance(source.get("attribution"), str) or not source["attribution"].strip():
            errors.append(f"registry source {sid}: missing attribution text")
        if sid == "takoboto":
            release = source.get("release", {})
            repo_url = release.get("repository", "")
            err, _ = check_trusted_url(repo_url, trusted_hosts)
            if err:
                errors.append(f"registry source takoboto: release.repository {err}")
            sha = release.get("assets", {}).get("grammar.sqlite", "")
            if not SHA256_RE.fullmatch(sha):
                errors.append("registry source takoboto: missing valid grammar.sqlite SHA-256")
        elif sid == "ninjal":
            sha = source.get("archiveSHA256", "")
            if not SHA256_RE.fullmatch(sha):
                errors.append("registry source ninjal: missing valid archiveSHA256")

    ref_counts = Counter()
    for ref in registry["references"]:
        sid = ref["sourceID"]
        rid = ref["id"]
        ref_counts[sid] += 1
        if sid in ("wiktionary", "jawiktionary"):
            if type(ref.get("pageID")) is not int or ref["pageID"] <= 0:
                errors.append(f"registry reference {rid}: pageID must be a positive integer")
            if type(ref.get("revision")) is not int or ref["revision"] <= 0:
                errors.append(f"registry reference {rid}: revision must be a positive integer")
            if not SHA256_RE.fullmatch(str(ref.get("wikitextSHA256", ""))):
                errors.append(f"registry reference {rid}: missing valid wikitextSHA256")
            if not ISO_DATE_RE.fullmatch(str(ref.get("reviewedAt", ""))):
                errors.append(f"registry reference {rid}: missing ISO reviewedAt date")
        elif sid == "ninjal":
            if type(ref.get("sense")) is not int or ref["sense"] <= 0:
                errors.append(f"registry reference {rid}: sense must be a positive integer")
            if not SHA256_RE.fullmatch(str(ref.get("memberSHA256", ""))):
                errors.append(f"registry reference {rid}: missing valid memberSHA256")
            if not ISO_DATE_RE.fullmatch(str(ref.get("reviewedAt", ""))):
                errors.append(f"registry reference {rid}: missing ISO reviewedAt date")
        elif sid == "jlse":
            if type(ref.get("answerID")) is not int or ref["answerID"] <= 0:
                errors.append(f"registry reference {rid}: answerID must be a positive integer")
            if type(ref.get("revisionNumber")) is not int or ref["revisionNumber"] <= 0:
                errors.append(f"registry reference {rid}: revisionNumber must be a positive integer")
            if not isinstance(ref.get("author"), str) or not ref["author"].strip():
                errors.append(f"registry reference {rid}: missing author name")
            if not SHA256_RE.fullmatch(str(ref.get("bodySHA256", ""))):
                errors.append(f"registry reference {rid}: missing valid bodySHA256")
            if not ISO_DATE_RE.fullmatch(str(ref.get("reviewedAt", ""))):
                errors.append(f"registry reference {rid}: missing ISO reviewedAt date")
        elif sid == "takoboto":
            expected_url = f"https://takoboto.jp/bunpo/{ref.get('entryID')}/"
            if ref.get("sourceURL") != expected_url:
                errors.append(f"registry reference {rid}: sourceURL disagrees with entryID ({ref.get('sourceURL')!r})")
            err, _ = check_trusted_url(ref.get("sourceURL", ""), trusted_hosts, allowed_tiers=EXTERNAL_LINK_TIERS)
            if err:
                errors.append(f"registry reference {rid}: sourceURL {err}")

    used_refs = {ref for binding in registry["bindings"] for ref in binding["references"]}
    unused_refs = sorted({item["id"] for item in registry["references"]} - used_refs)
    for rid in unused_refs:
        errors.append(f"registry reference {rid}: unused (not bound to any grammar rule)")

    unbound_rules = []
    for *_, data in rows:
        refs = [r for b in data.get("referenceBindings", ()) for r in b.get("references", ())]
        if not refs:
            unbound_rules.append(data["ruleID"])
            errors.append(f"{data['ruleID']}: missing bound primary human source in references/registry.json")

    return errors, {
        "sources": len(sources_by_id),
        "references": len(registry["references"]),
        "referencesBySource": dict(ref_counts),
        "boundPoints": len(rows) - len(unbound_rules),
        "unboundPoints": len(unbound_rules),
        "unusedReferences": len(unused_refs),
    }


HOST_TO_REGISTRY_SOURCE = {
    "takoboto.jp": "takoboto",
    "en.wiktionary.org": "wiktionary",
    "ja.wiktionary.org": "jawiktionary",
    "japanese.stackexchange.com": "jlse",
    "www2.ninjal.ac.jp": "ninjal",
    "repository.ninjal.ac.jp": "ninjal",
}
HIGH_AUTHORITY_TIERS = frozenset({"academic_institutional", "reference_lexicon", "community_qa"})


def _answer_guide_errors(data, refs_by_id):
    """Every imported answer needs its own credited link in the same lesson and locale."""
    for binding in data.get("referenceBindings", ()):
        for key in binding["references"]:
            ref = refs_by_id.get(key)
            if not ref or ref["sourceID"] != "jlse":
                continue
            locale = binding["readerLanguage"]
            guides = data["info"].get(locale, {}).get("Guides", ())
            url = f"https://japanese.stackexchange.com/a/{ref.get('answerID')}"
            author = ref.get("author")
            prefix = f"Japanese Language Stack Exchange · {author} · "
            if not any(g["url"] == url and g.get("name", "").startswith(prefix) for g in guides):
                yield f"{data['ruleID']}/{locale}: missing answer guide credit for {author} ({url})"


def _audit_external_links(
    root: Path, rows: list, trusted_hosts: dict[str, dict], registry: dict
) -> tuple[list[str], dict]:
    errors: list[str] = []
    tier_counts = Counter()
    section_counts = Counter()
    used_pdfs: set[str] = set()
    used_headings: set[str] = set()
    used_hosts: set[str] = set()
    refs_by_id = {ref["id"]: ref for ref in registry["references"]}
    wikt_pinned = 0
    wikt_unpinned = 0
    multi_source_points = 0
    high_authority_points = 0

    for *_, data in rows:
        rule_id = data["ruleID"]
        errors.extend(_answer_guide_errors(data, refs_by_id))
        bound_refs = [
            refs_by_id[rid]
            for binding in data.get("referenceBindings", ())
            for rid in binding.get("references", ())
            if rid in refs_by_id
        ]
        bound_wikt_titles = {
            (
                "ja.wiktionary.org" if ref["sourceID"] == "jawiktionary" else "en.wiktionary.org",
                ref["pageTitle"],
            )
            for ref in bound_refs
            if ref["sourceID"] in ("wiktionary", "jawiktionary")
        }
        reg_sources = {ref["sourceID"] for ref in bound_refs}
        normalized_guide_sources: set[str] = set()
        point_guide_tiers: set[str] = set()
        for locale, sections in data["info"].items():
            by_page: dict[str, list[str]] = defaultdict(list)
            by_name: dict[str, list[str]] = defaultdict(list)
            for section_name in ("Guides", "Q&A", "Related"):
                if section_name == "Related":
                    links = [item for group in sections.get("Related", {}).values() for item in group]
                else:
                    links = sections.get(section_name, ())
                for link in links:
                    url = link["url"]
                    section_counts[section_name] += 1
                    err, meta = check_trusted_url(
                        url,
                        trusted_hosts,
                        allowed_tiers=EXTERNAL_LINK_TIERS,
                        enforce_revision_param=True,
                    )
                    if err or meta is None:
                        errors.append(f"{rule_id}/{locale}/{section_name}: {err}")
                        continue
                    parsed = urlsplit(url)
                    host = (parsed.hostname or "").lower()
                    used_hosts.add(host)
                    tier_counts[meta["tier"]] += 1
                    if section_name == "Guides":
                        if key := heading_key(url):
                            used_headings.add(key)
                        normalized_guide_sources.add(HOST_TO_REGISTRY_SOURCE.get(host, host))
                        point_guide_tiers.add(meta["tier"])
                    if host in ("en.wiktionary.org", "ja.wiktionary.org"):
                        params = dict(parse_qsl(parsed.query, keep_blank_values=True))
                        if params.get("oldid", "").isdecimal() and int(params["oldid"]) > 0:
                            wikt_pinned += 1
                        else:
                            wikt_unpinned += 1
                            if parsed.path.startswith("/wiki/"):
                                title = unquote(parsed.path.removeprefix("/wiki/")).replace("_", " ")
                                if (host, title) in bound_wikt_titles:
                                    errors.append(
                                        f"{rule_id}/{locale}/{section_name}: bound Wiktionary guide for "
                                        f"{title!r} must pin an 'oldid' revision ({url})"
                                    )
                    if meta.get("exampleLinkOnly"):
                        if section_name != "Guides" or not link.get("exampleLink") or not parsed.fragment:
                            errors.append(
                                f"{rule_id}/{locale}/{section_name}: primary attestation host {host!r} "
                                f"must be marked as an Example link with a fragment: {url}"
                            )
                    base_url, fragment = urldefrag(url)
                    if urlsplit(base_url).path.lower().endswith(".pdf"):
                        if fragment and not PDF_PAGE.fullmatch(fragment):
                            errors.append(f"{rule_id}/{locale}/{section_name}: unsupported PDF page fragment: {url}")
                        used_pdfs.add(url)
                    if section_name == "Guides":
                        by_page[_guide_page_key(url)].append(url)
                        name = link.get("name")
                        if name:
                            by_name[name].append(url)
            for page_key, urls in sorted(by_page.items()):
                if len(urls) > 1 and not all(":~:text=" in urlsplit(u).fragment for u in urls):
                    errors.append(f"{rule_id}/{locale}: duplicate guide base URL {page_key} ({urls})")
            for name, urls in sorted(by_name.items()):
                if len(urls) > 1:
                    errors.append(f"{rule_id}/{locale}: duplicate guide title {name!r} ({urls})")

        distinct_sources = reg_sources | normalized_guide_sources
        if len(distinct_sources) >= 2:
            multi_source_points += 1
        else:
            errors.append(
                f"{rule_id}: fewer than 2 independent human sources across registry and Guides "
                f"({sorted(distinct_sources)})"
            )
        if (reg_sources - {"takoboto"}) or (point_guide_tiers & HIGH_AUTHORITY_TIERS):
            high_authority_points += 1

    supplement = root / "references/supplement.json"
    if supplement.exists():
        for selection in json.loads(supplement.read_bytes()):
            for guide in selection["guides"]:
                if key := heading_key(guide["url"]):
                    used_headings.add(key)
    heading_file = root / "references/guide-headings.json"
    headings = json.loads(heading_file.read_bytes()) if heading_file.exists() else {}
    if not isinstance(headings, dict):
        errors.append("references/guide-headings.json: expected URL to heading SHA-256 mapping")
        headings = {}
    for key in sorted(used_headings):
        digest = headings.get(key)
        if not isinstance(digest, str) or not SHA256_RE.fullmatch(digest):
            errors.append(f"references/guide-headings.json: missing or invalid heading pin for {key}")
    for key in sorted(set(headings) - used_headings):
        errors.append(f"references/guide-headings.json: stale unused heading pin for {key}")

    pdf_pins_path = root / "references/guide-pdfs.json"
    pinned_pdfs = 0
    if pdf_pins_path.exists():
        pins = json.loads(pdf_pins_path.read_text(encoding="utf-8"))
        if not isinstance(pins, dict):
            errors.append("references/guide-pdfs.json: must be a JSON object mapping PDF URLs to SHA-256")
            pins = {}
        pinned_pdfs = len(pins)
        for url, digest in sorted(pins.items()):
            err, _ = check_trusted_url(url, trusted_hosts, allowed_tiers=EXTERNAL_LINK_TIERS)
            parsed = urlsplit(url)
            if (err or not parsed.path.lower().endswith(".pdf")
                    or (parsed.fragment and not PDF_PAGE.fullmatch(parsed.fragment))):
                errors.append(f"references/guide-pdfs.json: invalid PDF URL key: {url}")
            if not isinstance(digest, str) or not SHA256_RE.fullmatch(digest):
                errors.append(f"references/guide-pdfs.json: invalid SHA-256 pin for {url}")
        for missing in sorted(used_pdfs - set(pins)):
            errors.append(f"references/guide-pdfs.json: unpinned PDF guide URL: {missing}")
        for orphan in sorted(set(pins) - used_pdfs):
            errors.append(f"references/guide-pdfs.json: stale unused PDF pin: {orphan}")
    elif used_pdfs:
        for missing in sorted(used_pdfs):
            errors.append(f"references/guide-pdfs.json: missing PDF pin file for {missing}")

    return errors, {
        "totalLinks": sum(section_counts.values()),
        "bySection": dict(section_counts),
        "byTrustTier": dict(tier_counts),
        "distinctHostsUsed": len(used_hosts),
        "pinnedPDFs": pinned_pdfs,
        "pinnedHeadings": len(headings),
        "usedPDFs": len(used_pdfs),
        "wiktionaryGuidesPinned": wikt_pinned,
        "wiktionaryGuidesUnpinned": wikt_unpinned,
        "multiSourceCorroboratedPoints": multi_source_points,
        "institutionalOrLexiconBackedPoints": high_authority_points,
    }


def _audit_examples(root: Path, rows: list, trusted_hosts: dict[str, dict]) -> tuple[list[str], dict]:
    errors: list[str] = []
    by_provider = Counter()
    by_origin = Counter()
    human_evidence_urls = Counter()

    for *_, data in rows:
        rule_id = data["ruleID"]
        for index, example in enumerate(data.get("exampleSentences", ())):
            prefix = f"{rule_id}: exampleSentences[{index}]"
            provenance = example.get("provenance")
            if not isinstance(provenance, dict) or not provenance.get("provider"):
                errors.append(f"{prefix}: missing verified provider provenance")
                continue
            by_provider[provenance["provider"]] += 1
            origin = example.get("translationOrigin")
            if origin:
                by_origin[origin] += 1
            if origin in {"human", "human-reviewed", "human-original"}:
                evidence = example.get("translationEvidence", "")
                err, _ = check_trusted_url(evidence, trusted_hosts, allowed_tiers=HUMAN_EVIDENCE_TIERS)
                if err:
                    errors.append(f"{prefix}: {origin} translationEvidence {err}")
                else:
                    human_evidence_urls[evidence] += 1
            source_url = example.get("sourceUrl")
            if source_url is not None:
                err, _ = check_trusted_url(source_url, trusted_hosts)
                if err:
                    errors.append(f"{prefix}: sourceUrl {err}")
                else:
                    parsed = urlsplit(source_url)
                    if (parsed.hostname or "").lower() == "github.com" and parsed.path.startswith(MANABI_DOC_PREFIX):
                        rel_doc = parsed.path[len(MANABI_DOC_PREFIX):]
                        resolved_doc = (root / rel_doc).resolve()
                        if not resolved_doc.is_relative_to(root.resolve()) or not resolved_doc.is_file():
                            errors.append(f"{prefix}: sourceUrl references missing repo document {rel_doc!r}")
            for field_path, url_val in (
                ("provenance.original.url", (provenance.get("original") or {}).get("url")),
                ("provenance.translation.url", (provenance.get("translation") or {}).get("url")),
                ("provenance.license.url", (provenance.get("license") or {}).get("url")),
            ):
                if url_val is None:
                    continue
                err, _ = check_trusted_url(url_val, trusted_hosts)
                if err:
                    errors.append(f"{prefix}: {field_path} {err}")

    return errors, {
        "totalExamples": sum(by_provider.values()),
        "byProvider": dict(by_provider),
        "byTranslationOrigin": dict(by_origin),
        "humanEvidenceURLs": dict(human_evidence_urls),
    }


def _audit_claim_ledgers(root: Path, registry: dict) -> tuple[list[str], dict]:
    errors: list[str] = []
    sources_by_id = {s["id"]: s for s in registry["sources"]}
    ref_ids = {r["id"] for r in registry["references"]}
    takoboto_entry_ids = {r["entryID"] for r in registry["references"] if r["sourceID"] == "takoboto"}
    takoboto_sha = sources_by_id.get("takoboto", {}).get("release", {}).get("assets", {}).get("grammar.sqlite")
    ninjal_sha = sources_by_id.get("ninjal", {}).get("archiveSHA256")
    checked = {}

    def load_ledger(name: str):
        path = root / "references" / name
        if not path.exists():
            return None
        return json.loads(path.read_text(encoding="utf-8"))

    for name, expected_sha, require_date in (
        ("jgram-relationships.json", takoboto_sha, False),
        ("jgram-gloss-mentions.json", takoboto_sha, True),
        ("jgram-annotations.json", takoboto_sha, True),
        ("jgram-renames.json", takoboto_sha, True),
        ("ninjal-comparisons.json", ninjal_sha, True),
        ("ninjal-usage-links.json", ninjal_sha, True),
    ):
        ledger = load_ledger(name)
        if ledger is None:
            if root == ROOT and name == "jgram-gloss-mentions.json":
                errors.append(f"references/{name}: missing pinned review")
            continue
        if not isinstance(ledger, dict):
            errors.append(f"references/{name}: must be a JSON object")
            continue
        if expected_sha and ledger.get("archiveSHA256") != expected_sha:
            errors.append(f"references/{name}: archiveSHA256 disagrees with registry.json")
        if require_date and not ISO_DATE_RE.fullmatch(str(ledger.get("reviewedAt", ""))):
            errors.append(f"references/{name}: missing ISO reviewedAt date")
        checked[name] = True

    if "jgram-gloss-mentions.json" in checked:
        try:
            jgram_glosses.load_review(root, registry)
        except ValueError as error:
            errors.append(f"references/jgram-gloss-mentions.json: {error}")

    annot = load_ledger("jgram-annotations.json")
    if isinstance(annot, dict):
        positions = annot.get("positions")
        if not isinstance(positions, dict):
            errors.append("references/jgram-annotations.json: positions must be an object")
        else:
            for key, targets in positions.items():
                if not JGRAM_ANNOT_KEY_RE.fullmatch(str(key)):
                    errors.append(f"references/jgram-annotations.json: invalid position key {key!r}")
                if (
                    not isinstance(targets, list)
                    or not targets
                    or any(type(eid) is not int or eid not in takoboto_entry_ids for eid in targets)
                ):
                    errors.append(f"references/jgram-annotations.json: invalid target entry IDs for {key!r}")

    renames = load_ledger("jgram-renames.json")
    if isinstance(renames, dict):
        captures = renames.get("captures")
        if not isinstance(captures, dict):
            errors.append("references/jgram-renames.json: captures must be an object")
        else:
            for key, cap in captures.items():
                if not SHA256_RE.fullmatch(str(key)):
                    errors.append(f"references/jgram-renames.json: invalid capture SHA-256 key {key!r}")
                if (
                    not isinstance(cap, dict)
                    or cap.get("entryID") not in takoboto_entry_ids
                    or not isinstance(cap.get("via"), str)
                    or not cap["via"].strip()
                ):
                    errors.append(f"references/jgram-renames.json: invalid capture record for {key!r}")

    comparisons = load_ledger("ninjal-comparisons.json")
    if isinstance(comparisons, dict):
        comp_targets = comparisons.get("targets")
        if not isinstance(comp_targets, dict):
            errors.append("references/ninjal-comparisons.json: targets must be an object")
        else:
            for key, target in comp_targets.items():
                if not NINJAL_COMP_KEY_RE.fullmatch(str(key)):
                    errors.append(f"references/ninjal-comparisons.json: invalid comparison target key {key!r}")
                if target is not None and not NINJAL_ID_RE.fullmatch(str(target)):
                    errors.append(f"references/ninjal-comparisons.json: invalid target ID {target!r} for {key!r}")
        comp_forms = comparisons.get("forms")
        if not isinstance(comp_forms, dict):
            errors.append("references/ninjal-comparisons.json: forms must be an object")
        else:
            for key, form in comp_forms.items():
                if not NINJAL_COMP_KEY_RE.fullmatch(str(key)):
                    errors.append(f"references/ninjal-comparisons.json: invalid comparison form key {key!r}")
                if (
                    not isinstance(form, dict)
                    or not isinstance(form.get("label"), str)
                    or not form["label"].strip()
                    or not ISO_DATE_RE.fullmatch(str(form.get("reviewedAt", comparisons.get("reviewedAt", ""))))
                    or not isinstance(form.get("targets"), list)
                    or not form["targets"]
                    or any(t is not None and not NINJAL_ID_RE.fullmatch(str(t)) for t in form["targets"])
                ):
                    errors.append(f"references/ninjal-comparisons.json: invalid form record for {key!r}")

    usage = load_ledger("ninjal-usage-links.json")
    if isinstance(usage, dict):
        lists = usage.get("lists", {})
        if not isinstance(lists, dict):
            errors.append("references/ninjal-usage-links.json: lists must be an object")
        else:
            for origin, pin in lists.items():
                if origin not in ref_ids:
                    errors.append(f"references/ninjal-usage-links.json: unknown origin {origin}")
                if (
                    not isinstance(pin, dict)
                    or pin.get("field") not in ("usage", "usageNotes")
                    or not ISO_DATE_RE.fullmatch(str(pin.get("reviewedAt", usage.get("reviewedAt", ""))))
                    or type(pin.get("quotePosition")) is not int
                    or pin["quotePosition"] < 0
                    or not SHA256_RE.fullmatch(str(pin.get("sha256", "")))
                    or not isinstance(pin.get("targets"), list)
                    or not any(pin["targets"])
                    or any(t is not None and not NINJAL_ID_RE.fullmatch(str(t)) for t in pin["targets"])
                ):
                    errors.append(f"references/ninjal-usage-links.json: invalid usage list record for {origin}")

    if root == ROOT or (root / "references/wiktionary-usage-links.json").exists():
        try:
            review = wiktionary_relationships.usage_review(root, registry)
            if not ISO_DATE_RE.fullmatch(review["reviewedAt"]):
                raise ValueError("missing ISO reviewedAt date")
            checked["wiktionary-usage-links.json"] = True
        except (ValueError, OSError) as error:
            errors.append(f"references/wiktionary-usage-links.json: {error}")

    see_also = "wiktionary-see-also.json"
    if root == ROOT or (root / "references" / see_also).exists():
        try:
            wiktionary_relationships.see_also_review(root, registry)
            checked[see_also] = True
        except (ValueError, OSError) as error:
            errors.append(f"references/{see_also}: {error}")

    wikt = load_ledger("wiktionary-relationships.json")
    if isinstance(wikt, dict):
        if not ISO_DATE_RE.fullmatch(str(wikt.get("reviewedAt", ""))):
            errors.append("references/wiktionary-relationships.json: missing ISO reviewedAt date")
        for ref_id, digest in (wikt.get("senses") or {}).items():
            if ref_id not in ref_ids:
                errors.append(f"references/wiktionary-relationships.json: unknown sense ref {ref_id}")
            if not SHA256_RE.fullmatch(str(digest)):
                errors.append(f"references/wiktionary-relationships.json: invalid sense digest for {ref_id}")
        for ref_id, group in (wikt.get("groups") or {}).items():
            if ref_id not in ref_ids:
                errors.append(f"references/wiktionary-relationships.json: unknown group ref {ref_id}")
            items = group if isinstance(group, list) else [group]
            for item in items:
                if (
                    not isinstance(item, dict)
                    or item.get("kind") not in ("synonym", "antonym")
                    or type(item.get("line")) is not int
                    or item["line"] <= 0
                    or not isinstance(item.get("targets"), list)
                    or not item["targets"]
                    or any(
                        t is not None and (not isinstance(t, str) or t == ref_id or t not in ref_ids)
                        for t in item["targets"]
                    )
                    or not SHA256_RE.fullmatch(str(item.get("termsSHA256", "")))
                ):
                    errors.append(f"references/wiktionary-relationships.json: invalid group record for {ref_id}")
        checked["wiktionary-relationships.json"] = True

    kyoto_excl = load_ledger("kyoto-exclusions.json")
    if kyoto_excl is not None:
        if not isinstance(kyoto_excl, list):
            errors.append("references/kyoto-exclusions.json: must be a JSON array")
        else:
            for idx, item in enumerate(kyoto_excl):
                if (
                    not isinstance(item, list)
                    or len(item) != 5
                    or not isinstance(item[0], str)
                    or not item[0].endswith(".xml")
                    or type(item[1]) is not int
                    or item[1] <= 0
                    or not SHA256_RE.fullmatch(str(item[2]))
                    or not SHA256_RE.fullmatch(str(item[3]))
                    or not isinstance(item[4], str)
                    or not item[4].strip()
                ):
                    errors.append(f"references/kyoto-exclusions.json[{idx}]: malformed exclusion record")
        checked["kyoto-exclusions.json"] = True

    return errors, {"verifiedLedgers": sorted(checked)}


def audit_citations(
    root: Path = ROOT,
    *,
    trusted_sources_path: Path | None = None,
    registry: dict | None = None,
    rows: list | None = None,
    relationships: list | None = None,
) -> tuple[list[str], dict]:
    root = Path(root)
    trusted_path = trusted_sources_path or (root / "references/trusted-sources.json")
    errors: list[str] = []

    try:
        trusted_hosts = load_trusted_sources(trusted_path)
    except (OSError, json.JSONDecodeError, ValueError) as exc:
        return [str(exc)], {"ok": False}

    if registry is None:
        registry = load_registry(root / "references/registry.json")
    if rows is None or relationships is None:
        if root.resolve() == ROOT.resolve() or (root / "references/jgram-relationships.json").exists():
            rows, relationships = public_catalog(root)
        else:
            rows = collect_public_rows(root, registry=registry)
            for *_, data in rows:
                validate_guides(data)
            relationships = []

    reg_errors, reg_summary = _audit_registry_sources(registry, rows, trusted_hosts)
    link_errors, link_summary = _audit_external_links(root, rows, trusted_hosts, registry)
    example_errors, example_summary = _audit_examples(root, rows, trusted_hosts)
    ledger_errors, ledger_summary = _audit_claim_ledgers(root, registry)
    if root == ROOT or (root / "references/jgram-levels.json").exists():
        try:
            levels = jlpt_levels.load_evidence(rows, registry=registry, root=root, complete=True)
            ledger_summary["workbookAppearances"] = len(list(jlpt_levels.workbook_appearances(
                rows, root=root, complete=True)))
            ledger_summary["verifiedLedgers"].extend(["jgram-levels.json", "guide-levels.json", "jlpt-workbooks.json"])
            ledger_summary["classifiedLessons"] = len(levels)
            ledger_summary["levelCitations"] = sum(map(len, levels.values()))
        except (ValueError, OSError) as error:
            ledger_errors.append(f"JLPT levels: {error}")
    meaning_errors = validate_meaning_evidence(root=root, manifest_path=root / "docs/meaning-evidence.json")

    unmapped_jmdict = [
        d["ruleID"] for *_, d in rows
        if not effective_jmdict_mappings(d)
    ]
    jmdict_errors = [f"{rid}: missing JMdict lexical mapping" for rid in unmapped_jmdict]

    errors.extend(reg_errors)
    errors.extend(link_errors)
    errors.extend(example_errors)
    errors.extend(ledger_errors)
    errors.extend(meaning_errors)
    errors.extend(jmdict_errors)

    report = {
        "ok": not errors,
        "errorCount": len(errors),
        "points": len(rows),
        "relationships": len(relationships),
        "registry": reg_summary,
        "externalLinks": link_summary,
        "examples": example_summary,
        "claimLedgers": ledger_summary,
        "jmdict": {
            "mappedPoints": len(rows) - len(unmapped_jmdict),
            "unmappedPoints": len(unmapped_jmdict),
        },
        "meaningEvidenceErrors": len(meaning_errors),
    }
    return errors, report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--json", action="store_true", help="Print the structured JSON audit summary")
    args = parser.parse_args(argv)
    errors, report = audit_citations(ROOT)
    if args.json:
        print(json.dumps({**report, "errors": errors}, ensure_ascii=False, indent=2, sort_keys=True))
    elif errors:
        for error in errors:
            print(f"::error::{error}")
    else:
        print(
            f"Verified citations for {report['points']} grammar points: "
            f"{report['registry']['references']} pinned human references, "
            f"{report['externalLinks']['totalLinks']} external links across "
            f"{report['externalLinks']['distinctHostsUsed']} trusted hosts "
            f"({report['externalLinks']['pinnedPDFs']} pinned PDFs, "
            f"{report['externalLinks']['pinnedHeadings']} pinned headings), "
            f"{report['examples']['totalExamples']} provenance-checked examples, "
            f"and {len(report['claimLedgers']['verifiedLedgers'])} pinned claim ledgers."
        )
    return 1 if errors else 0


if __name__ == "__main__":
    sys.exit(main())
