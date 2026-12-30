from pathlib import Path
import tempfile
import unittest

from audit_coverage import add_workbook_coverage, coverage, quality_audit, workbook_links, workbook_review


class AuditCoverageQualityTests(unittest.TestCase):
    def test_flags_previews_that_hide_documented_human_english(self):
        def lesson(key, origins):
            return ("ja", key, 1, {"ruleID": key, "info": {}, "exampleSentences": [
                {"sentence": str(i), "translationOrigin": origin} for i, origin in enumerate(origins)]})

        rows = [lesson("hidden", ["source-unknown", "ai", "human-original"]),
                lesson("visible", ["human-reviewed", "source-unknown", "human"]),
                lesson("none", ["source-unknown", "ai"]), lesson("empty", [])]
        self.assertEqual(quality_audit(rows, root=None)["humanEnglishNotFirst"], [
            {"ruleID": "hidden", "exampleIndex": 2, "previewOrigin": "source-unknown"},
        ])

    def test_human_english_combines_origins_once_per_lesson(self):
        def lesson(key, *origins):
            examples = []
            for i, origin in enumerate(origins):
                provenance = {"provider": "fixture", "original": {"sentenceID": str(i)},
                              "translation": {"sentenceID": str(i)}}
                example = {"provenance": provenance}
                if origin:
                    example["translationOrigin"] = origin
                examples.append(example)
            return ("ja", key, 1, {"ruleID": key, "ruleVersion": 1, "info": {},
                                  "exampleSentences": examples})

        rows = [lesson("both", "human", "human-reviewed", "human-original"),
                lesson("original", "human-original"), lesson("other", "source-unknown", "ai", None),
                lesson("empty")]
        summary, points = coverage(rows, [])
        self.assertEqual([p["humanEnglish"] for p in points], [3, 1, 0, 0])
        self.assertEqual(summary["coveredPoints"]["humanEnglish"], 2)
        self.assertEqual(summary["coveredPoints"]["humanTranslations"], 1)
        self.assertEqual(summary["coveredPoints"]["humanOriginals"], 2)

    def test_second_guide_host_excludes_examples_fragments_and_www_aliases(self):
        guides = [{"url": "https://example.org/a#one"}, {"url": "https://example.org/a#two"},
                  {"url": "https://www.example.org/b"}, {"url": "https://other.org/e", "exampleLink": True}]
        rows = [("ja", "猫", 1, {"ruleID": "grammar.ja.cat", "ruleVersion": 1,
                                "info": {"en": {"Guides": guides}}})]
        summary, (point,) = coverage(rows, [])
        self.assertEqual(point["guideHosts"], ["example.org"])
        self.assertEqual(point["linkedExamples"], 1)
        self.assertFalse(point["secondGuideHost"])
        self.assertEqual(summary["coveredPoints"]["secondGuideHost"], 0)

        guides.append({"url": "https://other.org/lesson"})
        summary, (point,) = coverage(rows, [])
        self.assertEqual(point["guideHosts"], ["example.org", "other.org"])
        self.assertTrue(point["secondGuideHost"])
        self.assertEqual(summary["coveredPoints"]["secondGuideHost"], 1)

    def test_quality_audit_flags_takoboto_only_shared_guides_reused_examples_gaps_and_redundant_yaml(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        directory = root / "grammar-ja"
        directory.mkdir()
        (directory / "猫.yaml").write_text("ruleID: grammar.ja.cat\nruleVersion: 1\nexamples: []\nvariant: 1\n", encoding="utf-8")
        (directory / "猫.v3.yaml").write_text("ruleID: grammar.ja.cat.v3\nruleVersion: 1\nexamples: []\n", encoding="utf-8")

        rows = [
            ("ja", "猫", 1, {
                "ruleID": "grammar.ja.cat",
                "info": {"en": {"Guides": [{"url": "https://takoboto.jp/bunpo/1/"}]}},
                "exampleSentences": [{"sentence": "猫がいる。"}],
            }),
            ("ja", "猫", 3, {
                "ruleID": "grammar.ja.cat.v3",
                "info": {"en": {"Guides": [{"url": "https://example.org/shared"}, {"url": "https://takoboto.jp/bunpo/2/"}]}},
                "exampleSentences": [{"sentence": "猫がいる。"}],
            }),
            ("ja", "犬", 1, {
                "ruleID": "grammar.ja.dog",
                "alternativeForms": ["犬", "いぬ", "いぬ"],
                "info": {"en": {"Guides": [{"url": "https://example.org/shared"}]}},
                "exampleSentences": [{"sentence": " カ\u3099", "translations": {"en": "dog "}}],
            }),
        ]
        relationships = [
            {"originRuleID": "grammar.ja.cat", "targetRuleID": "grammar.ja.dog", "position": 0},
            {"originRuleID": "grammar.ja.cat", "targetRuleID": "grammar.ja.dog", "position": 1},
        ]
        registry = {
            "references": [{"id": "takoboto:1"}, {"id": "takoboto:999"}],
            "bindings": [{"ruleID": "grammar.ja.cat", "references": ["takoboto:1"]}],
        }

        report = quality_audit(rows, relationships, root=root, registry=registry)
        self.assertEqual(report["takobotoOnlyGuides"], [{"ruleID": "grammar.ja.cat", "headword": "猫", "variant": 1}])
        self.assertEqual(report["sharedGuideUrlCount"], 1)
        self.assertEqual(report["sharedGuideUrls"][0]["url"], "https://example.org/shared")
        self.assertEqual(report["reusedExampleSentenceCount"], 1)
        self.assertEqual(report["reusedExampleSentences"][0]["sentence"], "猫がいる。")
        self.assertEqual(report["variantGaps"], [{"targetLanguage": "ja", "headword": "猫", "variants": [1, 3]}])
        self.assertEqual(report["redundantYamlIdentityFields"], [{"path": "grammar-ja/猫.yaml", "fields": ["variant"]}])
        self.assertEqual(report["unusedRegistryReferences"], ["takoboto:999"])
        self.assertEqual(len(report["duplicateAlternativeForms"]), 1)
        self.assertEqual(len(report["selfHeadwordAlternativeForms"]), 1)
        self.assertEqual(len(report["nonNfcOrPaddedExamples"]), 2)
        self.assertEqual(report["duplicateRelationshipTargets"], [
            {"originRuleID": "grammar.ja.cat", "targetRuleID": "grammar.ja.dog", "count": 2},
        ])
        self.assertEqual(report["duplicateGuideBaseUrls"], [])
        self.assertEqual(report["duplicateGuideNames"], [])
        self.assertEqual(report["nonAsciiGuideUrls"], [])

    def test_quality_audit_flags_duplicate_guide_pages_names_and_non_ascii_urls(self):
        rows = [
            ("ja", "得る", 1, {
                "ruleID": "grammar.ja.uru",
                "info": {"en": {"Guides": [
                    {"name": "Bunpro “得る”", "url": "https://bunpro.jp/grammar_points/%E5%BE%97%E3%82%8B#about"},
                    {"name": "Bunpro “得る”", "url": "https://bunpro.jp/grammar_points/%E5%BE%97%E3%82%8B"},
                    {"name": "Kotobank", "url": "https://kotobank.jp/word/得る-123"},
                ]}},
            }),
        ]
        report = quality_audit(rows, [], root=None, registry=None)
        self.assertEqual(len(report["duplicateGuideBaseUrls"]), 1)
        self.assertEqual(len(report["duplicateGuideNames"]), 1)
        self.assertEqual(len(report["nonAsciiGuideUrls"]), 1)

    def test_review_keeps_edition_levels_and_publisher_evidence_separate(self):
        points = [dict(ruleID=rid, ruleVersion=1, headword=rid) for rid in ("a", "b", "c")]
        levels = {"a": [dict(sourceJLPTLevel=2, source={"name": "A"}, sourceURL="https://example.org/a")]}
        matches = [dict(ruleID=rid, edition=year, level=level, questionID=num, correctOption=choice)
                   for rid, year, level, num, choice in [
                       ("a", 2012, "N2", 35, 4), ("b", 2018, "N2", 50, 3),
                       ("b", 2018, "N1", 45, 2), ("b", 2012, "N3", 6, 1)]]
        reports = {"c": [{"level": "N1", "role": "readingPassage"}]}
        latest, older, none = workbook_review(points, levels, matches, reports)
        self.assertEqual(latest["latestLevels"], ["N1", "N2"])
        self.assertFalse(latest["ratings"])
        self.assertEqual(latest["sharedLevels"], [])
        self.assertEqual(older["sharedLevels"], ["N2"])
        levels["b"] = [dict(levels["a"][0], sourceJLPTLevel=3)]
        self.assertEqual(workbook_review(points, levels, matches, reports)[0]["sharedLevels"], [])
        self.assertEqual([q["edition"] for q in latest["questions"]], [2018, 2018, 2012])
        self.assertEqual(latest["questions"][0]["correctOption"], 2)
        self.assertTrue(latest["questions"][0]["passageURL"].endswith("/N1G.pdf#page=5"))
        self.assertEqual(older["ratings"][0]["url"], "https://example.org/a")
        self.assertEqual(older["latestEdition"], 2012)
        self.assertIsNone(none["latestEdition"])
        self.assertEqual(none["questions"], [])
        self.assertEqual(none["reportedExams"], reports["c"])
        self.assertFalse(none["ratings"] or none["sharedLevels"])
        self.assertEqual(workbook_review(points[2:], levels, matches, reports), [none])

    def test_workbook_counts_do_not_fill_missing_ratings(self):
        summary = {"coveredPoints": {"jlptLevel": 1}}
        points = [{"ruleID": "a", "jlptLevel": None}, {"ruleID": "b", "jlptLevel": 5}]
        unlinked = add_workbook_coverage(summary, points, [
            {"ruleID": "a", "edition": 2012, "level": "N1", "questionID": 35, "questionType": "formSelection"},
            {"ruleID": "a", "edition": 2012, "level": "N2", "questionID": 35, "questionType": "formSelection"},
            {"ruleID": "b", "edition": 2012, "level": "N2", "questionID": 35, "questionType": "formSelection"},
        ])
        self.assertEqual(summary["coveredPoints"], {"jlptLevel": 1, "jlptWorkbook": 2})
        self.assertEqual(summary["workbookTotalQuestions"], 232)
        self.assertEqual(summary["workbookDistinctQuestions"], 2)
        self.assertEqual(len(unlinked), 230)
        self.assertIn((2018, "N1", 35), unlinked)
        self.assertNotIn((2012, "N1", 35), unlinked)
        self.assertEqual(summary["workbookAppearances"], 3)
        self.assertEqual(summary["workbookAppearancesByType"], {"formSelection": 3})
        self.assertEqual(summary["workbookAppearancesByLevel"], {"N1": 1, "N2": 2})
        self.assertEqual([(p["jlptLevel"], p["jlptWorkbook"]) for p in points], [(None, 2), (5, 1)])

    def test_workbook_review_links_distinguish_passage_and_choices(self):
        question = workbook_links(2012, "N2", 50)
        self.assertEqual((question["questionType"], question["mondai"], question["printedPage"]),
                         ("textGrammar", 9, 17))
        self.assertTrue(question["passageURL"].endswith("N2G.pdf#page=6"))
        self.assertTrue(question["questionURL"].endswith("N2G.pdf#page=7"))
        self.assertTrue(question["answerKeyURL"].endswith("N2answer.pdf#page=1"))
        self.assertNotIn("passageURL", workbook_links(2012, "N2", 49))

    def test_coverage_tracks_jmdict_id_and_alternative_forms(self):
        rows = [
            ("ja", "猫", 1, {
                "ruleID": "grammar.ja.cat", "ruleVersion": 1, "jmdictId": 1467640,
                "alternativeForms": ["ねこ"],
                "info": {"en": {"Guides": [{"url": "https://example.org/a"}]}},
                "referenceBindings": [{"references": ["takoboto:1"]}],
            }),
            ("ja", "犬", 1, {
                "ruleID": "grammar.ja.dog", "ruleVersion": 1,
                "jmdictMappings": [{"ids": [2028990, 1404750], "form": "に + 足る"}],
                "info": {"en": {"Guides": [{"url": "https://example.org/b"}]}},
                "referenceBindings": [{"references": ["takoboto:2"]}],
            }),
        ]
        summary, _ = coverage(rows, [])
        self.assertEqual(summary["coveredPoints"]["jmdictId"], 1)
        self.assertEqual(summary["coveredPoints"]["jmdictMapped"], 2)
        self.assertEqual(summary["coveredPoints"]["jmdictComboMapped"], 1)
        self.assertEqual(summary["jmdictMappings"], 2)
        self.assertEqual(summary["coveredPoints"]["alternativeForms"], 1)


if __name__ == "__main__":
    unittest.main()
