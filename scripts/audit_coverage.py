"""Summarize source-backed coverage and list specific gaps by stable rule ID."""
import argparse
from collections import Counter, defaultdict
import json
from urllib.parse import urlsplit

from content import public_catalog


def coverage(rows, relationships):
    targets = defaultdict(set)
    for link in relationships:
        targets[link["originRuleID"]].add(link["targetRuleID"])
    points = []
    credits = Counter()
    methods = Counter()
    distinct_pairs = set()
    ai_originals = set()
    untranslated = set()
    untranslated_count = 0
    hosts = Counter()
    fragments = 0
    for language, headword, variant, data in rows:
        resources = [link for sections in data["info"].values() for link in sections.get("Guides", ())]
        guides = [link["url"] for link in resources]
        linked = sum(bool(link.get("exampleLink")) for link in resources)
        hosts.update(urlsplit(url).hostname for url in guides)
        fragments += sum(":~:text=" in urlsplit(url).fragment for url in guides)
        references = sorted({ref for binding in data.get("referenceBindings", ()) for ref in binding["references"]})
        examples = data.get("exampleSentences", ())
        human = originals = 0
        for example in examples:
            provenance = example["provenance"]
            credits[provenance["provider"]] += 1
            # The validated origin also survives metadata-only projections.
            if "translationOrigin" not in example:
                untranslated_count += 1
                untranslated.add((provenance["provider"], provenance["original"]["sentenceID"]))
                continue
            origin = example["translationOrigin"]
            methods[origin] += 1
            human += origin in {"human", "human-reviewed"}
            originals += origin == "human-original"
            if origin == "ai":
                ai_originals.add((provenance["provider"], provenance.get("article", {}).get("member"),
                                  provenance["original"]["sentenceID"]))
                continue
            distinct_pairs.add((provenance["provider"], provenance.get("article", {}).get("member"),
                                provenance.get("sentenceDB", {}).get("meetingID"), provenance["original"]["sentenceID"],
                                provenance["translation"]["sentenceID"]))
        points.append({
            "ruleID": data["ruleID"], "ruleVersion": data["ruleVersion"], "targetLanguage": language,
            "headword": headword, "variant": variant, "references": references,
            "guides": len(guides), "examples": len(examples), "humanTranslations": human,
            "linkedExamples": linked, "exampleAccess": bool(examples or linked),
            "humanOriginals": originals,
            "variantExamples": sum("illustratedVariant" in e for e in examples),
            "outgoingTargets": len(targets.get(data["ruleID"], ())),
        })
    summary = {
        "points": len(points),
        "coveredPoints": {field: sum(bool(p[field]) for p in points)
                          for field in ("references", "guides", "examples", "humanTranslations", "humanOriginals", "outgoingTargets",
                                        "linkedExamples", "exampleAccess")},
        "examplePlacements": sum(credits.values()), "distinctSourcePairs": len(distinct_pairs),
        "externalExampleLinks": sum(p["linkedExamples"] for p in points),
        "externalExampleOnlyRules": [p["ruleID"] for p in points if p["linkedExamples"] and not p["examples"]],
        "variantExamplePlacements": sum(p["variantExamples"] for p in points),
        "variantOnlyRules": [p["ruleID"] for p in points if p["examples"] and p["examples"] == p["variantExamples"]],
        "distinctAITranslatedOriginals": len(ai_originals),
        "untranslatedPlacements": untranslated_count, "distinctUntranslatedSentences": len(untranslated),
        "byProvider": dict(credits), "byTranslationOrigin": dict(methods),
        "guideLinks": sum(hosts.values()), "guideTextFragments": fragments, "byGuideHost": dict(hosts),
        "directedPairs": sum(map(len, targets.values())), "relationshipPositions": len(relationships),
    }
    return summary, points


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--missing", choices=["references", "guides", "examples", "humanTranslations", "humanOriginals",
                                               "outgoingTargets", "linkedExamples", "exampleAccess"],
                        help="include only points missing this field, with the full catalog summary")
    args = parser.parse_args()
    summary, points = coverage(*public_catalog(allow_missing_guides=True))
    report = {"summary": summary}
    if args.missing:
        report["missing"] = [point for point in points if not point[args.missing]]
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
