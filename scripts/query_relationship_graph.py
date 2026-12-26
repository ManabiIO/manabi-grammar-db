"""Look up the credited relationships of a lesson or a source reference in a built graph."""
import argparse
import json
from pathlib import Path


def lookup(graph, rule_id, kind=None):
    if graph.get("schemaVersion") != 1:
        raise ValueError("Expected a version 1 relationship graph")
    rules = graph["rules"]
    if rule_id not in rules:
        raise ValueError(f"Unknown lesson: {rule_id}")

    def lesson(key):
        return {field: rules[key][field] for field in ("ruleVersion", "targetLanguage", "headword", "variant")}

    result = {"ruleID": rule_id, "lesson": lesson(rule_id), "sources": {}, "positions": {}, "references": {}}
    for direction in ("outgoing", "incoming"):
        neighbors = {}
        unlinked = []
        for key in rules[rule_id][direction]:
            position = graph["positions"][key]
            if kind and position["kind"] != kind:
                continue
            result["positions"][key] = position
            origin = position["originReferenceID"]
            targets = position["targetReferenceIDs"]
            for ref in [origin, *targets, *position.get("candidateReferenceIDs", [])]:
                reference = graph["references"][ref]
                result["references"][ref] = reference
                source = reference["sourceID"]
                result["sources"][source] = graph["sources"][source]

            # Preserve source order when a group points to several senses of one lesson.
            endpoints = targets if direction == "outgoing" else [origin]
            found = set()
            for ref in endpoints:
                for binding in graph["references"][ref]["bindings"]:
                    other = binding["ruleID"]
                    if other == rule_id or other in found:
                        continue
                    found.add(other)
                    if other not in neighbors:
                        neighbors[other] = {**lesson(other), "positions": []}
                    neighbors[other]["positions"].append(key)
            if not found:
                unlinked.append(key)
        result[direction] = {"neighbors": neighbors, "withoutNeighbor": unlinked}
    return result


def index_references(graph):
    """Index actual endpoints, including sources with no current lesson."""
    if graph.get("schemaVersion") != 1:
        raise ValueError("Expected a version 1 relationship graph")
    index = {ref: {"outgoing": [], "incoming": []} for ref in graph["references"]}
    for key, link in graph["positions"].items():
        index[link["originReferenceID"]]["outgoing"].append(key)
        for target in dict.fromkeys(link["targetReferenceIDs"]):
            index[target]["incoming"].append(key)

    def query(reference_id, kind=None):
        if reference_id not in index:
            raise ValueError(f"Unknown graph reference: {reference_id}")
        result = {"referenceID": reference_id, "sources": {}, "positions": {}, "references": {}}

        def include(ref):
            record = graph["references"][ref]
            result["references"][ref] = record
            source = record["sourceID"]
            result["sources"][source] = graph["sources"][source]

        include(reference_id)
        for direction, keys in index[reference_id].items():
            result[direction] = []
            for key in keys:
                link = graph["positions"][key]
                if kind and link["kind"] != kind:
                    continue
                result[direction].append(key)
                result["positions"][key] = link
                include(link["originReferenceID"])
                for ref in [*link["targetReferenceIDs"], *link.get("candidateReferenceIDs", [])]:
                    include(ref)
        return result

    return query


def index_ninjal_categories(graph):
    """Index NINJAL's exact sense labels without deriving relationships from them."""
    if graph.get("schemaVersion") != 1:
        raise ValueError("Expected a version 1 relationship graph")
    rules, refs = graph["rules"], graph["references"]
    by_category = {}
    labels = {key: set() for key in rules}
    for key, ref in refs.items():
        if ref["sourceID"] != "ninjal":
            continue
        category = ref.get("category")
        if not isinstance(category, str) or not category.strip():
            raise ValueError(f"Missing NINJAL category: {key}")
        by_category.setdefault(category, []).append(key)
        seen = set()
        for binding in ref["bindings"]:
            rule_id = binding["ruleID"]
            rule = rules.get(rule_id)
            if (rule_id in seen or not rule or binding["ruleVersion"] != rule["ruleVersion"]
                    or key not in rule["referenceIDs"]):
                raise ValueError(f"Stale or duplicate NINJAL binding: {key}")
            seen.add(rule_id)
            labels[rule_id].add(category)

    def query(rule_id):
        if rule_id not in rules:
            raise ValueError(f"Unknown lesson: {rule_id}")
        groups, records, members = [], {}, {rule_id}
        for category in sorted(labels[rule_id]):
            keys = sorted(by_category[category])
            ids = {b["ruleID"] for key in keys for b in refs[key]["bindings"]}
            groups.append({"category": category, "referenceIDs": keys, "ruleIDs": sorted(ids)})
            records.update((key, refs[key]) for key in keys)
            members.update(ids)
        fields = ("ruleVersion", "targetLanguage", "headword", "variant")
        lessons = {key: {k: rules[key][k] for k in fields} for key in sorted(members)}
        return {"ruleID": rule_id, "categories": groups, "lessons": lessons, "references": records,
                "sources": {"ninjal": graph["sources"]["ninjal"]} if groups else {}}

    return query


def index_citation_groups(graph):
    """Find lessons cited in the same source list without inferring pairwise links."""
    if graph.get("schemaVersion") != 1:
        raise ValueError("Expected a version 1 relationship graph")
    rules, refs = graph["rules"], graph["references"]
    lists = {}
    for key, link in graph["positions"].items():
        origin, kind = link["originReferenceID"], link["kind"]
        scope = {"note-link": "notePosition", "comment-link": "commentPosition",
                 "synonym": "sourceLine", "antonym": "sourceLine", "usage-mention": "sourceLine",
                 "see-also": "headingLine"}.get(kind)
        number = link[scope] if scope else None
        if scope and (type(number) is not int or number < 0):
            raise ValueError(f"Invalid citation scope: {key}")
        group = lists.setdefault((origin, kind, number), {
            "originReferenceID": origin, "kind": kind, **({scope: number} if scope else {}),
            "positions": [], "targets": {},
        })
        group["positions"].append(key)
        for ref in dict.fromkeys(link["targetReferenceIDs"]):
            if ref != origin and refs[ref]["bindings"]:
                group["targets"].setdefault(ref, []).append(key)

    groups = {key: [] for key in rules}
    for group in lists.values():
        members = {b["ruleID"] for ref in group["targets"] for b in refs[ref]["bindings"]}
        if len(group["targets"]) >= 2 and len(members) >= 2:
            for member in members:
                groups[member].append(group)

    def query(rule_id, kind=None):
        if rule_id not in rules:
            raise ValueError(f"Unknown lesson: {rule_id}")
        selected = [g for g in groups[rule_id] if not kind or g["kind"] == kind]
        result = {"ruleID": rule_id, "groups": selected, "lessons": {}, "sources": {},
                  "positions": {}, "references": {}}

        def lesson(key):
            result["lessons"][key] = {field: rules[key][field] for field in
                                      ("ruleVersion", "targetLanguage", "headword", "variant")}

        lesson(rule_id)
        for group in selected:
            for key in group["positions"]:
                link = graph["positions"][key]
                result["positions"][key] = link
                for ref in [link["originReferenceID"], *link["targetReferenceIDs"],
                            *link.get("candidateReferenceIDs", [])]:
                    result["references"][ref] = refs[ref]
                    source = refs[ref]["sourceID"]
                    result["sources"][source] = graph["sources"][source]
                    for binding in refs[ref]["bindings"]:
                        rule = rules[binding["ruleID"]]
                        if binding["ruleVersion"] != rule["ruleVersion"] or ref not in rule["referenceIDs"]:
                            raise ValueError(f"Stale relationship binding: {ref}")
            for ref in group["targets"]:
                for binding in refs[ref]["bindings"]:
                    lesson(binding["ruleID"])
        return result

    return query


def summarize(graph, kind=None):
    """Count publisher positions separately from navigable lesson pairs."""
    if graph.get("schemaVersion") != 1:
        raise ValueError("Expected a version 1 relationship graph")
    positions = {key: p for key, p in graph["positions"].items() if not kind or p["kind"] == kind}
    pairs = set()
    linked = set()
    outgoing = set()
    incoming = set()
    for key, position in positions.items():
        origin = graph["references"][position["originReferenceID"]]
        for ref in position["targetReferenceIDs"]:
            for target in graph["references"][ref]["bindings"]:
                for binding in origin["bindings"]:
                    a, b = binding["ruleID"], target["ruleID"]
                    if a != b:
                        pairs.add((a, b))
                        linked.add(key)
                        outgoing.add(a)
                        incoming.add(b)

    rules = graph["rules"]
    isolated = sorted(set(rules) - outgoing - incoming)
    return {
        "rules": len(rules), "positions": len(positions),
        "unresolvedPositions": sum(not p["targetReferenceIDs"] for p in positions.values()),
        "positionsBetweenLessons": len(linked), "directedPairs": len(pairs),
        "rulesWithOutgoing": len(outgoing), "rulesWithIncoming": len(incoming),
        "rulesWithNeighbors": len(rules) - len(isolated), "isolatedRuleIDs": isolated,
    }


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("graph", type=Path, help="JSON from build_relationship_graph.py")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("rule_id", nargs="?", help="stable lesson ID")
    mode.add_argument("--reference", help="source reference ID, including an unbound sense or capture")
    mode.add_argument("--categories", metavar="RULE_ID", help="browse exact NINJAL sense categories")
    mode.add_argument("--groups", metavar="RULE_ID", help="find source lists citing this and other lessons")
    mode.add_argument("--summary", action="store_true", help="count directed pairs and list isolated lessons")
    parser.add_argument("--kind", choices=["related", "gloss-mention", "similar", "contrasting", "archived-related", "note-link", "comment-link",
                                           "synonym", "antonym", "usage-mention", "see-also", "usage-link", "alternative-form"])
    args = parser.parse_args()
    try:
        graph = json.loads(args.graph.read_bytes())
        if args.reference is not None:
            result = index_references(graph)(args.reference, args.kind)
        elif args.categories is not None:
            if args.kind:
                raise ValueError("NINJAL categories have no relationship kind")
            result = index_ninjal_categories(graph)(args.categories)
        elif args.groups is not None:
            result = index_citation_groups(graph)(args.groups, args.kind)
        elif args.summary:
            result = summarize(graph, args.kind)
        else:
            result = lookup(graph, args.rule_id, args.kind)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        parser.error(str(error))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
