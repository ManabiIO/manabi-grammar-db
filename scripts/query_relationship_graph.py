"""Look up the credited relationships of a lesson in a built graph."""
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
    mode.add_argument("--summary", action="store_true", help="count directed pairs and list isolated lessons")
    parser.add_argument("--kind", choices=["related", "similar", "contrasting", "archived-related", "note-link", "comment-link"])
    args = parser.parse_args()
    try:
        graph = json.loads(args.graph.read_bytes())
        result = summarize(graph, args.kind) if args.summary else lookup(graph, args.rule_id, args.kind)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        parser.error(str(error))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
