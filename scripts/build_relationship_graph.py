"""Index directed JGram links and NINJAL comparisons by source sense and current lesson."""
import argparse
from pathlib import Path
import xml.etree.ElementTree as ET

from build_ninjal_catalog import build_catalog
from build_source_catalog import write_catalog
from content import ROOT, load_registry, public_catalog


def index_graph(rows, links, registry, ninjal):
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
        key = f"{origin}/{kind}/{position}"
        if key in positions:
            raise ValueError(f"Duplicate graph position: {key}")
        for ref in [origin, *targets, *evidence.get("candidateReferenceIDs", [])]:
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
    for entry in ninjal["entries"]:
        for link in entry["relationships"]:
            target = link["targetReferenceID"]
            targets = link.get("targetReferenceIDs", [target] if target else [])
            evidence = {k: link[k] for k in ("label", "resolution", "candidateReferenceIDs", "reviewedAt",
                                             "reviewedVia") if k in link}
            add("ninjal", entry["referenceID"], link["kind"], link["position"], targets, **evidence)
    return {"schemaVersion": 1, "sources": sources, "rules": rules, "references": references, "positions": positions}


def build_graph(archive, root=ROOT):
    rows, links = public_catalog(root)
    registry = load_registry(root / "references/registry.json")
    return index_graph(rows, links, registry, build_catalog(archive, root))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path, help="pinned NINJAL XML ZIP")
    parser.add_argument("--output", type=Path, required=True, help="new graph JSON path")
    args = parser.parse_args()
    try:
        write_catalog(args.output, build_graph(args.archive))
    except (OSError, ValueError, ET.ParseError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
