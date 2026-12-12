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


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("graph", type=Path, help="JSON from build_relationship_graph.py")
    parser.add_argument("rule_id", help="stable lesson ID")
    parser.add_argument("--kind", choices=["related", "similar", "contrasting", "archived-related", "note-link"])
    args = parser.parse_args()
    try:
        graph = json.loads(args.graph.read_bytes())
        result = lookup(graph, args.rule_id, args.kind)
    except (OSError, ValueError, KeyError, TypeError, AttributeError) as error:
        parser.error(str(error))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
