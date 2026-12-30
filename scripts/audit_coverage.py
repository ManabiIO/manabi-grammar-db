"""Summarize source-backed coverage and list specific gaps by stable rule ID."""
import argparse
from collections import Counter, defaultdict
import hashlib
import json
from pathlib import Path
import re
import unicodedata
from urllib.parse import unquote, urldefrag, urlsplit

import jlpt_levels
import source_examples
from content import LANG_DIR_RE, ROOT, effective_jmdict_mappings, load_registry, load_yaml, public_catalog

HUMAN_TRANSLATIONS = {"human", "human-reviewed"}
HUMAN_ENGLISH = HUMAN_TRANSLATIONS | {"human-original"}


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
        guide_hosts = sorted({urlsplit(link["url"]).hostname.removeprefix("www.")
                              for link in resources if not link.get("exampleLink")})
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
            human += origin in HUMAN_TRANSLATIONS
            originals += origin == "human-original"
            if origin == "ai":
                ai_originals.add((provenance["provider"], provenance.get("article", {}).get("member"),
                                  provenance["original"]["sentenceID"]))
                continue
            distinct_pairs.add((provenance["provider"], provenance.get("article", {}).get("member"),
                                provenance.get("sentenceDB", {}).get("meetingID"), provenance["original"]["sentenceID"],
                                provenance["translation"]["sentenceID"]))
        jmdict_mappings = effective_jmdict_mappings(data)
        points.append({
            "ruleID": data["ruleID"], "ruleVersion": data["ruleVersion"], "targetLanguage": language,
            "headword": headword, "variant": variant, "references": references,
            "guides": len(guides), "examples": len(examples), "humanTranslations": human,
            "guideHosts": guide_hosts, "secondGuideHost": len(guide_hosts) >= 2,
            "linkedExamples": linked, "exampleAccess": bool(examples or linked),
            "humanOriginals": originals, "humanEnglish": human + originals,
            "variantExamples": sum("illustratedVariant" in e for e in examples),
            "outgoingTargets": len(targets.get(data["ruleID"], ())),
            "jmdictId": data.get("jmdictId") is not None,
            "jmdictMapped": bool(jmdict_mappings),
            "jmdictComboMapped": any(len(m["ids"]) >= 2 for m in jmdict_mappings),
            "jmdictMappingCount": len(jmdict_mappings),
            "alternativeForms": len(data.get("alternativeForms") or ()),
        })
    summary = {
        "points": len(points),
        "coveredPoints": {field: sum(bool(p[field]) for p in points)
                          for field in ("references", "guides", "secondGuideHost", "examples", "humanTranslations",
                                        "humanOriginals", "humanEnglish", "outgoingTargets",
                                        "linkedExamples", "exampleAccess", "jmdictId", "jmdictMapped", "jmdictComboMapped", "alternativeForms")},
        "jmdictMappings": sum(p["jmdictMappingCount"] for p in points),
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


def _guide_page_key(url: str) -> str:
    base, _ = urldefrag(url)
    parsed = urlsplit(base)
    if parsed.hostname and parsed.hostname.endswith("wiktionary.org"):
        if parsed.path.startswith("/wiki/"):
            return f"{parsed.hostname}:wiki:{unquote(parsed.path[6:])}"
        match = re.search(r"(?:^|&)title=([^&]+)", parsed.query)
        if match:
            return f"{parsed.hostname}:wiki:{unquote(match.group(1))}"
    return base


def quality_audit(rows, relationships=(), *, root=ROOT, registry=None):
    """Report non-AI structural and link quality signals across the catalog."""
    takoboto_only = []
    guide_url_rules = defaultdict(list)
    sentence_rules = defaultdict(list)
    variants_by_headword = defaultdict(list)
    duplicate_alt_forms = []
    self_headword_alt_forms = []
    non_nfc_examples = []
    human_english_not_first = []
    duplicate_guide_base_urls = []
    duplicate_guide_names = []
    non_ascii_guide_urls = []
    for language, headword, variant, data in rows:
        rule_id = data["ruleID"]
        variants_by_headword[(language, headword)].append(variant)
        alt_forms = data.get("alternativeForms") or []
        if len(alt_forms) != len(set(alt_forms)):
            duplicate_alt_forms.append({"ruleID": rule_id, "headword": headword, "alternativeForms": alt_forms})
        if headword in alt_forms:
            self_headword_alt_forms.append({"ruleID": rule_id, "headword": headword, "alternativeForms": alt_forms})
        guides = [link["url"] for sections in data["info"].values() for link in sections.get("Guides", ())]
        if guides and all(urlsplit(url).hostname in {"takoboto.jp", "www.takoboto.jp"} for url in guides):
            takoboto_only.append({"ruleID": rule_id, "headword": headword, "variant": variant})
        for url in guides:
            guide_url_rules[url].append({"ruleID": rule_id, "headword": headword, "variant": variant})
        for locale, sections in data["info"].items():
            by_page = defaultdict(list)
            by_name = defaultdict(list)
            for link in sections.get("Guides", ()):
                url = link["url"]
                if any(ord(ch) > 127 for ch in url):
                    non_ascii_guide_urls.append({"ruleID": rule_id, "locale": locale, "url": url})
                by_page[_guide_page_key(url)].append(url)
                name = link.get("name")
                if name:
                    by_name[name].append(url)
            for page_key, urls in sorted(by_page.items()):
                if len(urls) > 1 and not all(":~:text=" in urlsplit(u).fragment for u in urls):
                    duplicate_guide_base_urls.append({
                        "ruleID": rule_id, "headword": headword, "locale": locale, "page": page_key, "urls": urls,
                    })
            for name, urls in sorted(by_name.items()):
                if len(urls) > 1:
                    duplicate_guide_names.append({
                        "ruleID": rule_id, "headword": headword, "locale": locale, "name": name, "urls": urls,
                    })
        examples = data.get("exampleSentences", ())
        first_human = next((i for i, e in enumerate(examples) if e.get("translationOrigin") in HUMAN_ENGLISH), None)
        if first_human is not None and first_human > 0:
            human_english_not_first.append({
                "ruleID": rule_id, "exampleIndex": first_human,
                "previewOrigin": examples[0].get("translationOrigin"),
            })
        for index, example in enumerate(examples):
            sentence = example["sentence"]
            sentence_rules[sentence].append({"ruleID": rule_id, "headword": headword, "variant": variant})
            if unicodedata.normalize("NFC", sentence) != sentence or sentence != sentence.strip():
                non_nfc_examples.append({"ruleID": rule_id, "exampleIndex": index, "field": "sentence"})
            for locale, text in (example.get("translations") or {}).items():
                if unicodedata.normalize("NFC", text) != text or text != text.strip():
                    non_nfc_examples.append({"ruleID": rule_id, "exampleIndex": index, "field": f"translations.{locale}"})

    rel_counts = Counter((link["originRuleID"], link["targetRuleID"]) for link in relationships)
    duplicate_rel_targets = [
        {"originRuleID": origin, "targetRuleID": target, "count": count}
        for (origin, target), count in sorted(rel_counts.items())
        if count > 1
    ]

    shared_guides = [
        {"url": url, "count": len(entries), "rules": entries}
        for url, entries in sorted(guide_url_rules.items(), key=lambda item: (-len(item[1]), item[0]))
        if len(entries) > 1
    ]
    reused_sentences = [
        {"sentence": sentence, "count": len(entries), "rules": entries}
        for sentence, entries in sorted(sentence_rules.items(), key=lambda item: (-len(item[1]), item[0]))
        if len(entries) > 1
    ]
    variant_gaps = [
        {"targetLanguage": language, "headword": headword, "variants": sorted(variants)}
        for (language, headword), variants in sorted(variants_by_headword.items())
        if sorted(variants) != list(range(1, len(variants) + 1))
    ]
    redundant_yaml = []
    if root is not None:
        root = Path(root)
        for directory in sorted(root.iterdir()):
            if not directory.is_dir() or not LANG_DIR_RE.fullmatch(directory.name):
                continue
            for path in sorted(directory.glob("*.yaml")):
                raw = load_yaml(path.read_text(encoding="utf-8"), path)
                fields = sorted({"headword", "variant", "targetLanguage"} & raw.keys())
                if fields:
                    redundant_yaml.append({"path": path.relative_to(root).as_posix(), "fields": fields})
    unused_refs = []
    if registry is None and root is not None and (Path(root) / "references/registry.json").exists():
        registry = load_registry(Path(root) / "references/registry.json")
    if registry is not None:
        used = {ref for binding in registry["bindings"] for ref in binding["references"]}
        unused_refs = sorted({item["id"] for item in registry["references"]} - used)

    return {
        "takobotoOnlyGuides": takoboto_only,
        "sharedGuideUrlCount": len(shared_guides),
        "sharedGuideUrls": shared_guides,
        "reusedExampleSentenceCount": len(reused_sentences),
        "reusedExampleSentences": reused_sentences,
        "humanEnglishNotFirst": human_english_not_first,
        "variantGaps": variant_gaps,
        "redundantYamlIdentityFields": redundant_yaml,
        "unusedRegistryReferences": unused_refs,
        "duplicateAlternativeForms": duplicate_alt_forms,
        "selfHeadwordAlternativeForms": self_headword_alt_forms,
        "nonNfcOrPaddedExamples": non_nfc_examples,
        "duplicateRelationshipTargets": duplicate_rel_targets,
        "duplicateGuideBaseUrls": duplicate_guide_base_urls,
        "duplicateGuideNames": duplicate_guide_names,
        "nonAsciiGuideUrls": non_ascii_guide_urls,
    }


def with_source_examples(rows, bundle, registry_sha256):
    """Project only the verified supplemental records for a combined coverage report."""
    if (not isinstance(bundle, dict) or bundle.get("schemaVersion") != 1
            or bundle.get("registrySHA256") != registry_sha256):
        raise ValueError("Lesson sources require the matching reference registry")
    extra = bundle.get("sourceExamples")
    source_examples.validate(rows, extra)
    result = []
    for lang, head, variant, row in rows:
        key = row["ruleID"]
        if key in extra:
            if [bundle.get("lessons", {}).get(key)] != row.get("referenceBindings"):
                raise ValueError(f"Stale lesson source binding for {key}")
            row = {**row, "exampleSentences": [*row.get("exampleSentences", ()), extra[key]["example"]]}
        result.append((lang, head, variant, row))
    return result


def add_workbook_coverage(summary, points, appearances):
    """Count official answer placements independently of credited search ratings."""
    counted = Counter()
    by_level = Counter()
    by_type = Counter()
    questions = set()
    for item in appearances:
        questions.add((item["edition"], item["level"], item["questionID"]))
        counted[item["ruleID"]] += 1
        by_level[item["level"]] += 1
        by_type[item["questionType"]] += 1
    summary["coveredPoints"]["jlptWorkbook"] = len(counted)
    all_questions = jlpt_levels.workbook_questions()
    summary["workbookTotalQuestions"] = len(all_questions)
    summary["workbookDistinctQuestions"] = len(questions)
    summary["workbookAppearances"] = counted.total()
    summary["workbookAppearancesByLevel"] = dict(by_level)
    summary["workbookAppearancesByType"] = dict(by_type)
    for point in points:
        point["jlptWorkbook"] = counted[point["ruleID"]]
    return all_questions - questions


def workbook_links(edition, level, number):
    item = jlpt_levels.workbook_location(edition, level, number)
    question = item.pop("questionPDF")
    if passage := item.pop("passagePDF", None):
        item["passageURL"] = passage["url"]
    return {**item, "questionURL": question["url"], "printedPage": question["printedPage"],
            "answerKeyURL": jlpt_levels.workbook_url(edition, level)}


def workbook_review(points, levels, appearances, reported):
    """Compare credited estimates with actual keyed answers, newest booklet first."""
    by_rule = defaultdict(list)
    for item in appearances:
        by_rule[item["ruleID"]].append(item)
    review = []
    for point in points:
        rid = point["ruleID"]
        ratings = levels.get(rid, [])
        matches = sorted(by_rule[rid], key=lambda x: (-x["edition"], x["level"], x["questionID"]))
        latest = matches[0]["edition"] if matches else None
        questions = [{**workbook_links(x["edition"], x["level"], x["questionID"]),
                      "correctOption": x["correctOption"]} for x in matches]
        latest_levels = sorted({x["level"] for x in matches if x["edition"] == latest})
        cited = [{"level": f"N{r['sourceJLPTLevel']}", "publisher": r["source"]["name"],
                  "url": r["sourceURL"]} for r in ratings]
        review.append({
            "ruleID": rid, "ruleVersion": point["ruleVersion"], "headword": point["headword"],
            "latestEdition": latest, "latestLevels": latest_levels, "questions": questions,
            "ratings": cited, "reportedExams": reported.get(rid, []),
            "sharedLevels": sorted(set(latest_levels).intersection(r["level"] for r in cited)),
        })
    return sorted(review, key=lambda x: (-(x["latestEdition"] or 0), x["ruleID"]))


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--missing", choices=["references", "guides", "secondGuideHost", "examples",
                                               "humanTranslations", "humanOriginals", "humanEnglish",
                                               "outgoingTargets", "linkedExamples", "exampleAccess", "jlptLevel", "jlptWorkbook"],
                        help="include only points missing this field, with the full catalog summary")
    parser.add_argument("--quality", action="store_true",
                        help="include structural quality diagnostics (shared guides, reused examples, variant gaps, etc.)")
    parser.add_argument("--jlpt-review", action="store_true",
                        help="compare ratings, official answers and separately reported exam appearances")
    parser.add_argument("--lesson-sources", type=Path,
                        help="include credited publisher examples from a lesson bundle built with --example-cache")
    args = parser.parse_args()
    rows, relationships = public_catalog(allow_missing_guides=True)
    if args.lesson_sources:
        try:
            registry_digest = hashlib.sha256((ROOT / "references/registry.json").read_bytes()).hexdigest()
            rows = with_source_examples(rows, json.loads(args.lesson_sources.read_bytes()), registry_digest)
        except (OSError, ValueError) as error:
            parser.error(str(error))
    summary, points = coverage(rows, relationships)
    levels = jlpt_levels.load_evidence(rows, complete=True)
    appearances = list(jlpt_levels.workbook_appearances(rows, complete=True))
    unlinked = add_workbook_coverage(summary, points, appearances)
    summary["coveredPoints"]["jlptLevel"] = len(levels)
    summary["levelCitations"] = sum(map(len, levels.values()))
    summary["differentLevelRatings"] = sorted(k for k, records in levels.items()
                                              if len({r["sourceJLPTLevel"] for r in records}) > 1)
    for point in points:
        ratings = levels.get(point["ruleID"], [])
        point["jlptLevel"] = ratings[0]["sourceJLPTLevel"] if ratings else None
    if args.lesson_sources:
        summary["publisherExamplePlacements"] = sum(
            not {"sentenceDB", "publisherXML"}.intersection(item["provenance"])
            for *_, row in rows for item in row.get("exampleSentences", ())
        )
    report = {"summary": summary}
    if args.missing:
        report["missing"] = [point for point in points if not point[args.missing]]
    if args.jlpt_review:
        report["jlptReview"] = workbook_review(report.get("missing", points), levels, appearances,
                                               jlpt_levels.reported_exams(points))
    if args.quality:
        report["quality"] = quality_audit(rows, relationships)
        report["quality"]["unlinkedWorkbookQuestions"] = [
            workbook_links(*coord) for coord in sorted(unlinked, key=lambda q: (-q[0], q[1], q[2]))
        ]
    print(json.dumps(report, ensure_ascii=False, indent=2, sort_keys=True))


if __name__ == "__main__":
    main()
