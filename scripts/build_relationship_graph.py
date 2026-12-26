"""Index published JGram, NINJAL and Wiktionary relationships by sense and lesson."""
import argparse
import hashlib
import json
import re
import sqlite3
from pathlib import Path
from urllib.parse import unquote_plus
import xml.etree.ElementTree as ET

from build_jgram_history import JGRAM_PAGE, build_history, damaged, gloss_evidence
from build_ninjal_catalog import ARCHIVE, build_catalog
from build_source_catalog import build_source_catalog, write_catalog
import jgram_glosses
from wiktionary_relationships import reviewed_graph
from content import ROOT, load_registry, public_catalog


ANNOTATIONS_SHA256 = "ae50deb61159d522aa7896cc0aac1aec0a3a60e2025978a388fefe7c723e1af0"


def annotation_reviews(root, history):
    raw = (root / "references/jgram-annotations.json").read_bytes()
    if hashlib.sha256(raw).hexdigest() != ANNOTATIONS_SHA256:
        raise ValueError("JGram annotation review SHA-256 mismatch")
    review = json.loads(raw)
    source = history["source"]
    if (review["sourceID"] != source["id"]
            or review["archiveSHA256"] != source["release"]["assets"]["grammar.sqlite"]):
        raise ValueError("JGram annotation review release mismatch")
    return review


USAGE_SHA256 = "b92450ff8c027ac277988837cc82ce60c18e80da4cc5235769cb0ec07db50a6b"
USAGE_NOTICE = (" Indexed selected quoted lists in Japanese usage fields. Retained each complete field "
                "and linked reviewed terms to senses. Unassigned terms retain their original labels.")


def usage_reviews(root):
    raw = (root / "references/ninjal-usage-links.json").read_bytes()
    if hashlib.sha256(raw).hexdigest() != USAGE_SHA256:
        raise ValueError("NINJAL usage review SHA-256 mismatch")
    review = json.loads(raw)
    if review["schemaVersion"] != 1 or review["sourceID"] != "ninjal" or review["archiveSHA256"] != ARCHIVE:
        raise ValueError("Wrong NINJAL usage release")
    return review


def usage_lists(ninjal, review):
    """One reviewed quotation per sense. Retain the full field for context."""
    entries = {e["referenceID"]: e for e in ninjal["entries"]}
    for origin, pin in review["lists"].items():
        field, index = pin["field"], pin["quotePosition"]
        if origin not in entries or field not in ("usage", "usageNotes"):
            raise ValueError(f"Invalid NINJAL usage locator: {origin}")
        text = entries[origin][field]
        quotes = re.findall("「([^「」]+)」", text)
        if (hashlib.sha256(text.encode()).hexdigest() != pin["sha256"]
                or type(index) is not int or not 0 <= index < len(quotes)):
            raise ValueError(f"Changed NINJAL usage field: {origin}")
        terms = re.split("[・、]", quotes[index])
        if len(terms) != len(pin["targets"]) or not any(pin["targets"]) or not all(terms):
            raise ValueError(f"Invalid NINJAL usage list: {origin}")
        for label, target in zip(terms, pin["targets"]):
            if target is not None and (target == origin or target not in entries or
                    entries[target]["title"].replace("～", "〜") != label.replace("～", "〜")):
                raise ValueError(f"Invalid NINJAL usage destination: {origin}/{label}")
        citation = {"field": field, "text": text, "sha256": pin["sha256"],
                    "quotePosition": index, "reviewedAt": pin.get("reviewedAt", review["reviewedAt"])}
        yield origin, citation, list(zip(terms, pin["targets"]))


ALTERNATIVE_NOTICE = (" Indexed the published AlternativeForm fields in order. Linked exact titles in the "
                      "same category, requiring reciprocal evidence for ambiguous titles.")


def alternative_forms(entries):
    """Keep the publisher's labels. Never split the middle dot in a compound title."""
    def normalize(text):
        return text.replace("～", "〜")

    titles = {}
    for entry in entries:
        titles.setdefault(normalize(entry["title"]), []).append(entry)

    for origin in entries:
        text = origin["alternativeForm"]
        if not text:
            continue
        for i, label in enumerate(text.split("、")):
            if not label.strip():
                raise ValueError(f"Empty NINJAL alternative form: {origin['referenceID']}")
            candidates = titles.get(normalize(label), [])
            same = [e for e in candidates if origin["category"] and e["category"] == origin["category"]
                    and e is not origin]
            resolution = "unmatched" if not candidates else "ambiguous"
            target = None
            if len(candidates) == len(same) == 1:
                target, resolution = same[0], "unique-category"
            elif candidates and len(same) == 1:
                reverse = normalize(same[0]["alternativeForm"]).split("、")
                title = normalize(origin["title"])
                peers = [e for e in titles[title] if e["category"] == origin["category"]]
                if title in reverse and len(peers) == 1:
                    target, resolution = same[0], "reciprocal-category"
            yield origin["referenceID"], i, label, [e["referenceID"] for e in candidates], target, resolution


def index_graph(rows, links, registry, ninjal, history=None, *, annotations=None, wiktionary=None, usage=None,
                include_alternative_forms=False, glosses=None):
    """Keep each publisher position once, including repeated and unresolved links."""
    jgram = next(s for s in registry["sources"] if s["id"] == "takoboto")
    sources = {
        "takoboto": {**jgram, "attributionURL": links[0]["attributionURL"], "archiveURL": links[0]["archiveURL"]},
        "ninjal": ninjal["source"],
    }
    rules = {}
    references = {}
    positions = {}
    for language, headword, variant, data in rows:
        rules[data["ruleID"]] = {
            "ruleVersion": data["ruleVersion"], "targetLanguage": language, "headword": headword,
            "variant": variant, "referenceIDs": [], "outgoing": [], "incoming": [],
        }

    def register(key, source, bindings, metadata):
        if key in references:
            raise ValueError(f"Duplicate graph reference: {key}")
        references[key] = {"sourceID": source, **metadata, "bindings": bindings}
        for binding in bindings:
            rule = rules.get(binding["ruleID"])
            if not rule or binding["ruleVersion"] != rule["ruleVersion"] or key in rule["referenceIDs"]:
                raise ValueError(f"Invalid graph binding: {key}")
            rule["referenceIDs"].append(key)

    by_ref = {key: {k: binding[k] for k in ("ruleID", "ruleVersion")}
              for binding in registry["bindings"] for key in binding["references"] if key.startswith("takoboto:")}
    for ref in registry["references"]:
        if ref["sourceID"] == "takoboto":
            register(ref["id"], "takoboto", [by_ref[ref["id"]]], {k: ref[k] for k in ("title", "sourceURL")})
    for entry in ninjal["entries"]:
        register(entry["referenceID"], "ninjal", entry["bindings"],
                 {k: entry[k] for k in ("title", "member", "memberSHA256", "sense", "category")})

    def add(source, origin, kind, position, targets, **evidence):
        # Link numbering restarts in each contributor note or comment.
        scope = ""
        if kind in ("note-link", "comment-link"):
            scope = "/" + str(evidence["notePosition" if kind == "note-link" else "commentPosition"])
        key = f"{origin}/{kind}{scope}/{position}"
        if key in positions:
            raise ValueError(f"Duplicate graph position: {key}")
        for ref in [origin, *targets, *evidence.get("candidateReferenceIDs", [])]:
            if source == "jgram-wayback" and ref in targets and ref in by_ref:
                continue
            if (kind == "gloss-mention" and ref in targets
                    and references.get(ref, {}).get("sourceID") == "ninjal"):
                continue
            if references.get(ref, {}).get("sourceID") != source:
                raise ValueError(f"Invalid graph endpoint: {ref}")
        positions[key] = {
            "sourceID": source, "originReferenceID": origin, "kind": kind, "position": position,
            "targetReferenceIDs": targets, **evidence,
        }
        for binding in references[origin]["bindings"]:
            rules[binding["ruleID"]]["outgoing"].append(key)
        # Several members of one publisher group can lead to the same lesson.
        for rule_id in {b["ruleID"] for ref in targets for b in references[ref]["bindings"]}:
            rules[rule_id]["incoming"].append(key)

    for link in links:
        add("takoboto", link["originReferenceID"], "related", link["position"], [link["targetReferenceID"]])
    if glosses is not None:
        sources["takoboto"]["modifications"] += jgram_glosses.NOTICE
        for origin, citation, mentions in glosses:
            references[origin]["glossCitation"] = citation
            for i, (start, label, target) in enumerate(mentions):
                if target == origin or not references.get(target, {}).get("bindings"):
                    raise ValueError(f"Unbound JGram gloss destination: {target}")
                add("takoboto", origin, "gloss-mention", i, [target], label=label, mentionStart=start)
    for entry in ninjal["entries"]:
        for link in entry["relationships"]:
            target = link["targetReferenceID"]
            targets = link.get("targetReferenceIDs", [target] if target else [])
            evidence = {k: link[k] for k in ("label", "resolution", "candidateReferenceIDs", "reviewedAt",
                                             "reviewedVia") if k in link}
            add("ninjal", entry["referenceID"], link["kind"], link["position"], targets, **evidence)
    if usage is not None:
        sources["ninjal"] = {**ninjal["source"], "modifications": ninjal["source"]["modifications"] + USAGE_NOTICE}
        for origin, citation, terms in usage_lists(ninjal, usage):
            references[origin]["usageCitation"] = citation
            for i, (label, target) in enumerate(terms):
                add("ninjal", origin, "usage-link", i, [target] if target else [], label=label)
    if include_alternative_forms:
        header = sources["ninjal"]
        sources["ninjal"] = {**header, "modifications": header["modifications"] + ALTERNATIVE_NOTICE}
        for entry in ninjal["entries"]:
            if entry["alternativeForm"]:
                references[entry["referenceID"]]["alternativeForm"] = entry["alternativeForm"]
        for origin, i, label, candidates, target, resolution in alternative_forms(ninjal["entries"]):
            add("ninjal", origin, "alternative-form", i, [target["referenceID"]] if target else [],
                label=label, candidateReferenceIDs=candidates, resolution=resolution)
    if wiktionary is not None:
        header, records, declarations = wiktionary
        sources["wiktionary"] = header
        bindings = {key: [] for key in records}
        for binding in registry["bindings"]:
            for key in binding["references"]:
                if key in bindings:
                    bindings[key].append({k: binding[k] for k in ("ruleID", "ruleVersion")})
        for key, metadata in records.items():
            if not bindings[key]:
                raise ValueError(f"Unbound Wiktionary relationship sense: {key}")
            register(key, "wiktionary", bindings[key], metadata)
        for declaration in declarations:
            add("wiktionary", **declaration)
    if history is not None:
        source = "jgram-wayback"
        header = history["source"]
        if header["id"] != source or header["release"] != jgram["release"]:
            raise ValueError("JGram history must match the pinned release")
        pending = dict(annotations["positions"]) if annotations is not None else {}
        notice = (" Graph includes selected whole contributor annotations and omits note bodies."
                  if annotations is not None else " Graph omits note and annotation text.")
        sources[source] = {**header, "modifications": header["modifications"] + notice}

        def checked_binding(binding):
            if binding is None:
                return []
            current = binding["referenceID"]
            identity = {k: binding[k] for k in ("ruleID", "ruleVersion")}
            if current != f"takoboto:{binding['entryID']}" or by_ref.get(current) != identity:
                raise ValueError(f"Invalid historical lesson binding: {current}")
            return [identity]

        def historical_ref(key):
            return f"{source}:{key}"

        for item in history["captures"]:
            metadata = {k: item[k] for k in (
                "captureKey", "sourceEntryID", "label", "title", "collection", "pageEntryPosition",
                "archiveURL", "archiveTimestamp", "sourceURL", "credits", "sourceSectionsComplete",
                "omittedSections", "omittedNoteLinkCount", "damagedTitle", "damagedLabel",
            )}
            if "bindingEvidence" in item:
                metadata["bindingEvidence"] = item["bindingEvidence"]
            if "commentLinks" in item:
                for field in ("omittedCommentLinkCount", "samePageCommentLinkCount"):
                    metadata[field] = item[field]
            if item["damagedTitle"]:
                metadata["title"] = None
            if item["damagedLabel"]:
                metadata["label"] = None
            register(historical_ref(item["captureKey"]), source, checked_binding(item["currentBinding"]), metadata)

        captures = {item["captureKey"]: item for item in history["captures"]}
        for item in history["captures"]:
            origin = historical_ref(item["captureKey"])
            for field, kind in (("relationships", "archived-related"), ("noteLinks", "note-link"),
                                ("commentLinks", "comment-link")):
                if field == "commentLinks" and field not in item:
                    continue
                for link in item[field]:
                    capture = link["targetCaptureKey"]
                    binding = link["targetBinding"]
                    expected = checked_binding(binding)
                    targets = []
                    if capture is not None:
                        ref = historical_ref(capture)
                        target = references.get(ref)
                        if (not target or target["collection"] != item["collection"]
                                or target["bindings"] != expected or target["label"] != link["targetLabel"]):
                            raise ValueError(f"Invalid historical destination: {ref}")
                        targets.append(ref)
                    elif binding:
                        # A label may identify a current lesson even without a replay in this collection.
                        targets.append(binding["referenceID"])
                    evidence = {k: link[k] for k in ("targetLabel", "targetCaptureKey", "credits")}
                    if link.get("targetBindingEvidence", {}).get("via") == "current-gloss":
                        proof = link["targetBindingEvidence"]
                        if kind != "archived-related" or proof != gloss_evidence(item, link, binding):
                            raise ValueError(f"Invalid historical gloss evidence: {origin}")
                        evidence["targetBindingEvidence"] = proof
                    elif "targetBindingEvidence" in link:
                        proof = link["targetBindingEvidence"]
                        peer = captures.get(proof["captureKey"])
                        current = item["currentBinding"]
                        if (kind != "archived-related" or capture is not None or not binding or not current
                                or proof["via"] != "parallel-declaration" or proof["position"] != link["position"]
                                or item["collection"] != "archivebot-2015-02" or not peer
                                or peer["collection"] != "latest-indexed" or peer["label"] != item["label"]
                                or peer["archiveURL"] != proof["archiveURL"] or peer["sourceURL"] != proof["sourceURL"]
                                or peer["currentBinding"] != current
                                or not any(other["position"] == proof["position"]
                                           and other["targetLabel"] == proof["targetLabel"]
                                           and other["credits"] == link["credits"]
                                           and other["targetCaptureKey"] and other["targetBinding"] == binding
                                           for other in peer["relationships"])):
                            raise ValueError(f"Invalid parallel declaration: {origin}")
                        present = positions.get(f"{current['referenceID']}/related/{proof['currentPosition']}")
                        if not present or present["targetReferenceIDs"] != targets:
                            raise ValueError(f"Missing corroborating current relationship: {origin}")
                        evidence["targetBindingEvidence"] = proof
                    locator = f"{item['captureKey']}/{link['position']}"
                    if kind == "archived-related" and locator in pending:
                        raw = link["annotation"]
                        credit = link["credits"]
                        current = item["currentBinding"]
                        if (not current or not binding or current["ruleID"] == binding["ruleID"]
                                or pending.pop(locator) != [current["entryID"], binding["entryID"]]
                                or not raw or link["annotationOmitted"] or damaged(raw) or "<" in raw
                                or not credit or not credit.strip() or damaged(credit)
                                or not raw.endswith(f" [{credit}]")):
                            raise ValueError(f"Invalid reviewed JGram annotation: {locator}")
                        evidence.update(annotation=raw, annotationReviewedAt=annotations["reviewedAt"])
                    elif kind == "note-link":
                        evidence["notePosition"] = link["notePosition"]
                    elif kind == "comment-link":
                        page = JGRAM_PAGE.fullmatch(link["targetPageURL"])
                        if (not page or unquote_plus(page[1]) != link["targetLabel"] or not link["credits"]
                                or not link["credits"].strip() or link["targetLabel"] == item["label"]
                                or type(link["commentPosition"]) is not int or link["commentPosition"] < 0):
                            raise ValueError(f"Invalid historical comment link: {origin}")
                        evidence["commentPosition"] = link["commentPosition"]
                        evidence["targetPageURL"] = link["targetPageURL"]
                    add(source, origin, kind, link["position"], targets, **evidence)
        if pending:
            raise ValueError(f"Missing reviewed JGram annotations: {sorted(pending)}")
    return {"schemaVersion": 1, "sources": sources, "rules": rules, "references": references, "positions": positions}


def build_graph(archive, root=ROOT, *, jgram_archive=None, include_comment_links=False, include_annotations=False,
                wiktionary_cache=None, include_usage_links=False, include_alternative_forms=False,
                include_gloss_mentions=False, include_wiktionary_usage=False, include_wiktionary_see_also=False):
    if include_wiktionary_usage and wiktionary_cache is None:
        raise ValueError("--include-wiktionary-usage requires --wiktionary-cache")
    if include_wiktionary_see_also and wiktionary_cache is None:
        raise ValueError("--include-wiktionary-see-also requires --wiktionary-cache")
    if include_gloss_mentions and jgram_archive is None:
        raise ValueError("--include-gloss-mentions requires --jgram-archive")
    if include_annotations and jgram_archive is None:
        raise ValueError("--include-annotations requires --jgram-archive")
    if include_comment_links and jgram_archive is None:
        raise ValueError("--include-comment-links requires --jgram-archive")
    rows, links = public_catalog(root)
    registry = load_registry(root / "references/registry.json")
    history = None
    if jgram_archive is not None:
        history = build_history(jgram_archive, root, include_comment_links=include_comment_links)
    annotations = annotation_reviews(root, history) if include_annotations else None
    wiki = None
    if wiktionary_cache is not None:
        wiki = reviewed_graph(registry, wiktionary_cache, root, include_usage=include_wiktionary_usage,
                              include_see_also=include_wiktionary_see_also)
    glosses = None
    if include_gloss_mentions:
        review = jgram_glosses.load_review(root, registry)
        glosses = jgram_glosses.glosses(build_source_catalog(jgram_archive, root), review)
    return index_graph(rows, links, registry, build_catalog(archive, root), history, annotations=annotations,
                       wiktionary=wiki, usage=usage_reviews(root) if include_usage_links else None,
                       include_alternative_forms=include_alternative_forms, glosses=glosses)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path, help="pinned NINJAL XML ZIP")
    parser.add_argument("--wiktionary-cache", type=Path,
                        help="include reviewed synonym and antonym lists from the offline English Wiktionary cache")
    parser.add_argument("--include-wiktionary-usage", action="store_true",
                        help="include reviewed mentions in English Wiktionary usage notes")
    parser.add_argument("--include-wiktionary-see-also", action="store_true",
                        help="include reviewed reciprocal links in pinned English Wiktionary See also lists")
    parser.add_argument("--jgram-archive", type=Path, help="include historical links from pinned grammar.sqlite")
    parser.add_argument("--include-gloss-mentions", action="store_true",
                        help="include credited JGram Japanese glosses and reviewed links to source senses")
    parser.add_argument("--include-alternative-forms", action="store_true",
                        help="index alternative forms declared in the NINJAL XML, with sense candidates")
    parser.add_argument("--include-usage-links", action="store_true",
                        help="include reviewed citations from NINJAL usage and usage notes")
    parser.add_argument("--include-annotations", action="store_true",
                        help="include selected credited JGram annotations on historical relationships")
    parser.add_argument("--include-comment-links", action="store_true",
                        help="include credited cross-page mentions in archived JGram discussions")
    parser.add_argument("--output", type=Path, required=True, help="new graph JSON path")
    args = parser.parse_args()
    try:
        graph = build_graph(args.archive, jgram_archive=args.jgram_archive,
                            include_comment_links=args.include_comment_links, include_annotations=args.include_annotations,
                            wiktionary_cache=args.wiktionary_cache, include_usage_links=args.include_usage_links,
                            include_alternative_forms=args.include_alternative_forms,
                            include_gloss_mentions=args.include_gloss_mentions,
                            include_wiktionary_usage=args.include_wiktionary_usage,
                            include_wiktionary_see_also=args.include_wiktionary_see_also)
        write_catalog(args.output, graph)
    except (OSError, ValueError, sqlite3.Error, ET.ParseError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
