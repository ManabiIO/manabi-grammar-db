import copy
import json
from pathlib import Path
import tempfile
import unittest
from urllib.parse import urlsplit

from audit_coverage import coverage
from audit_guide_fragments import PDF_PINS, targets
from content import (example_digest, collect_rows, collect_public_rows, public_catalog, parse_markdown_sections,
                     validate_guides, validate_source_content)
from create_stub_entry import build_markdown_stub


def write_example_fixture(path, rule_id, examples):
    data = {
        "ruleID": rule_id,
        "ruleVersion": 1,
        "examples": [],
        "exampleSentences": examples,
    }
    path.write_text(json.dumps(data, ensure_ascii=False), encoding="utf-8")


class LearnerContentTests(unittest.TestCase):
    def test_reference_backed_scaffold_has_no_fake_meaning_or_published_todo(self):
        text = build_markdown_stub("猫")
        self.assertEqual(text, "# 猫\n")
        self.assertEqual(parse_markdown_sections(text, "猫"), {})

    def test_reserved_private_headings_and_visible_implementation_prose_fail(self):
        for body in [
            "### Matching scope\nReviewed forms.",
            "### Recognized parts\nObserved ending.",
            "The current detector supports this form.",
            "The **matcher** returns a context component.",
            "This matcher checks the MeCab lemma.",
            "Confidence remains unassessed.",
            "Form evidence is tentative.",
            "Its JMdict identity supplies attachment evidence.",
        ]:
            with self.subTest(body=body), self.assertRaisesRegex(ValueError, "private matching notes"):
                parse_markdown_sections(f"# 猫\n## Meaning\n{body}\n", "猫")

    def test_genuine_usage_and_literal_fenced_examples_remain_lossless(self):
        meaning = "A detector is called 検出器. Context distinguishes a question from a statement.\n\n```md\n### Matching scope\nThis matcher uses MeCab.\n```"
        self.assertEqual(parse_markdown_sections(f"# 猫\n## Meaning\n{meaning}\n", "猫"), {"Meaning": meaning})

    def test_example_rows_reject_blank_text_and_exact_duplicates(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        path = root / "grammar-ja" / "猫.yaml"
        path.parent.mkdir()
        original = {"sentence": "猫です。", "translations": {"en": "A cat.", "fr": "Un chat."}}
        cases = (
            ({"sentence": "\t\n\u3000"}, r"\.sentence: must contain non-whitespace text"),
            ({"sentence": "猫です。", "translations": {"en-GB": "\t\n\u3000"}},
             r"\.translations\.en-GB: must contain non-whitespace text"),
            ({"translations": {"fr": "Un chat.", "en": "A cat."}, "sentence": "猫です。"},
             r": duplicate of exampleSentences\[0\]"),
        )
        for example, error in cases:
            with self.subTest(error=error):
                write_example_fixture(path, "grammar.ja.cat", [original, example])
                with self.assertRaisesRegex(ValueError, r"猫\.yaml: exampleSentences\[1\]" + error):
                    collect_rows(root)

    def test_distinct_and_cross_entry_example_rows_keep_exact_text(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        directory = root / "grammar-ja"
        directory.mkdir()
        original = {"sentence": "猫がいた。\n静かに眠っていた。", "translations": {
            "en": "There was a cat.\nIt was sleeping quietly.",
        }}
        examples = [
            original,
            {**original, "sentence": "猫がいた！\n静かに眠っていた。"},
            {**original, "sourceUrl": "https://example.org/example"},
        ]
        write_example_fixture(directory / "猫.yaml", "grammar.ja.cat", examples)
        write_example_fixture(directory / "眠る.yaml", "grammar.ja.sleep", [original])
        self.assertEqual(
            {data["ruleID"]: data["exampleSentences"] for _, _, _, data in collect_rows(root)},
            {"grammar.ja.cat": examples, "grammar.ja.sleep": [original]},
        )

    def test_catalog_has_a_source_for_each_point_and_only_credited_examples(self):
        rows = collect_public_rows()
        self.assertEqual(len(rows), 660)
        pdfs = {url: fragments for url, fragments in targets(rows, all_guides=True).items()
                if urlsplit(url).path.lower().endswith(".pdf")}
        pins = json.loads(PDF_PINS.read_text(encoding="utf-8"))
        self.assertEqual({url + ("#" + f if f else "") for url in pdfs for f in pdfs[url]}, set(pins))
        for digest in pins.values():
            self.assertRegex(digest, r"^[0-9a-f]{64}$")
        for _, _, _, data in rows:
            validate_guides(data)
            self.assertTrue(any(b["references"] for b in data.get("referenceBindings", [])), data["ruleID"])
            for example in data.get("exampleSentences", []):
                provenance = example["provenance"]
                self.assertTrue(provenance.get("sentenceDB") or provenance.get("publisherXML"), data["ruleID"])
            self.assertFalse(any("Meaning" in section for section in data["info"].values()))
        by_rule = {data["ruleID"]: data for _, _, _, data in rows}
        for rule, ja_id, en_id in [
            ("ga.subject", "5212", "1862"),
            ("ha.topic", "11600418", "55842"),
            ("souda.appearance", "875439", "519332"),
        ]:
            examples = by_rule["grammar.ja." + rule]["exampleSentences"]
            pair = next(e for e in examples if e["provenance"]["original"]["sentenceID"] == ja_id)
            self.assertEqual(pair["translationOrigin"], "source-unknown")
            self.assertEqual(pair["provenance"]["translation"]["sentenceID"], en_id)
            self.assertEqual(pair["translations"]["en"], pair["provenance"]["translation"]["publishedText"])

    def test_core_lessons_cannot_publish_matcher_fixtures_as_examples(self):
        data = {"ruleID": "grammar.ja.aidani.while", "info": {}, "examples": [],
                "exampleSentences": [{"sentence": "fixture"}]}
        with self.assertRaisesRegex(ValueError, "verified Sentence DB source"):
            validate_source_content([("ja", "あいだに", 1, data)])

    def test_public_catalog_rejects_entry_without_a_binding_or_guide(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        directory = root / "grammar-ja"
        directory.mkdir()
        (directory / "猫.yaml").write_text('{"ruleID":"grammar.ja.cat","ruleVersion":1,"examples":[]}', encoding="utf-8")
        (directory / "猫.en.md").write_text("# 猫\n", encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "grammar.ja.cat: missing focused guide"):
            public_catalog(root)

    def test_source_binding_cannot_replace_a_guide_or_supply_another_variants_link(self):
        data = {"ruleID": "grammar.ja.source.takoboto.474", "info": {"en": {}},
                "referenceBindings": [{"references": ["takoboto:474"]}]}
        with self.assertRaisesRegex(ValueError, "missing focused guide"):
            validate_guides(data)
        validate_guides(data, allow_missing=True)  # The coverage audit needs to list missing rows.
        link = {"url": "https://takoboto.jp/bunpo/264/"}
        data["info"]["ja"] = {"Guides": [link]}
        with self.assertRaisesRegex(ValueError, "variant"):
            validate_guides(data)
        link["url"] = "https://takoboto.jp/bunpo/474/"
        validate_guides(data)
        data["info"]["ja"]["Guides"] = [{"url": "https://www.takoboto.jp/Bunpo/264/"}]
        with self.assertRaisesRegex(ValueError, "variant"):
            validate_guides(data)
        data["info"]["ja"]["Guides"] = [{"url": "http://example.org/guide"}]
        with self.assertRaisesRegex(ValueError, "https"):
            validate_guides(data)
        data["info"]["ja"]["Guides"] = [{"url": "https://example.org/guide"}, {"url": "https://example.org/guide"}]
        with self.assertRaisesRegex(ValueError, "duplicate guide URL"):
            validate_guides(data)

    def test_markdown_rejects_duplicate_resource_urls_within_a_section(self):
        with self.assertRaisesRegex(ValueError, "duplicate Guides URL"):
            parse_markdown_sections("# 猫\n## Guides\n- [A](https://example.org/a)\n- [B](https://example.org/a)\n", "猫")
        with self.assertRaisesRegex(ValueError, "duplicate Related URL"):
            parse_markdown_sections("# 猫\n## Related\n### 犬\n- [A](https://example.org/a)\n- [B](https://example.org/a)\n", "猫")

    def test_report_distinguishes_duplicate_placements_variants_and_directed_edges(self):
        a = {"ruleID": "grammar.ja.first", "ruleVersion": 1,
             "info": {"ja": {"Guides": [{"url": "https://example.org/a#:~:text=one"}]}},
             "exampleSentences": [{"translationOrigin": "human", "provenance": {
                 "provider": "TALPCo", "original": {"sentenceID": "1"}, "translation": {"sentenceID": "1"},
             }}]}
        b = {**a, "ruleID": "grammar.ja.second", "info": {}}
        edge = {"originRuleID": a["ruleID"], "targetRuleID": b["ruleID"]}
        summary, points = coverage([("ja", "同", 1, a), ("ja", "同", 2, b)], [edge, edge])
        self.assertEqual(summary["distinctSourcePairs"], 1)
        self.assertEqual(summary["examplePlacements"], 2)
        self.assertEqual(summary["coveredPoints"]["humanTranslations"], 2)
        self.assertEqual(summary["guideTextFragments"], 1)
        self.assertEqual(summary["directedPairs"], 1)
        self.assertEqual(summary["relationshipPositions"], 2)
        self.assertEqual([(p["variant"], p["outgoingTargets"]) for p in points], [(1, 1), (2, 0)])

    def test_publisher_examples_are_separate_from_sentence_db_pairs(self):
        url = "https://example.org/lesson#example-1"
        text = f'# A\n\n## Guides\n- ⭐ [Publisher]({url} "Example")\n'
        info = parse_markdown_sections(text)
        self.assertEqual(info["Guides"], [{"name": "Publisher", "url": url, "recommended": True, "exampleLink": True}])
        data = {"ruleID": "a", "ruleVersion": 1, "info": {"en": info}}
        summary, points = coverage([("ja", "A", 1, data)], [])
        self.assertEqual(summary["externalExampleLinks"], 1)
        self.assertEqual(summary["externalExampleOnlyRules"], ["a"])
        self.assertEqual(summary["examplePlacements"], 0)
        self.assertEqual(summary["coveredPoints"]["examples"], 0)
        self.assertTrue(points[0]["exampleAccess"])
        for bad in (text.replace("Guides", "Q&A"), text.replace("#example-1", ""), text.replace("https:", "http:")):
            with self.assertRaisesRegex(ValueError, "Example requires"):
                parse_markdown_sections(bad)

    def test_reviewed_variant_slot_requires_both_literals_in_one_expression(self):
        from content import illustrates_form
        form = "甲〜乙"
        self.assertTrue(illustrates_form("甲あ乙", form))
        self.assertTrue(illustrates_form("甲片々乙", form))
        for text in ("甲乙", "乙あ甲", "甲あ。乙", "甲 あ乙", "甲〜乙", "甲あ", "あ乙"):
            self.assertFalse(illustrates_form(text, form))
        for bad in ("〜乙", "甲〜", "甲〜〜乙", ".〜乙"):
            self.assertFalse(illustrates_form("甲あ乙", bad))

    def test_variant_examples_need_literal_form_and_guides_from_the_same_rule(self):
        row = next(r for r in collect_public_rows() if r[3]["ruleID"] == "grammar.ja.source.takoboto.1792")
        summary, points = coverage([row], [])
        self.assertEqual(summary["variantOnlyRules"], [row[3]["ruleID"]])
        self.assertEqual(summary["variantExamplePlacements"], 1)
        self.assertEqual(points[0]["variantExamples"], 1)
        for case in ("unlisted", "absent", "other-guide", "no-guides"):
            item = copy.deepcopy(row)
            data = item[3]
            variant = data["exampleSentences"][0]["illustratedVariant"]
            if case == "unlisted":
                data.pop("alternativeForms")
            elif case == "absent":
                variant["form"] = data["alternativeForms"][0]
            else:
                variant["guideURLs"] = [] if case == "no-guides" else ["https://example.org/"]
            with self.subTest(case=case), self.assertRaisesRegex(ValueError, "documented alternative"):
                validate_source_content([item])
            if case != "unlisted":
                self.assertNotEqual(example_digest([item]), example_digest([row]))

    def test_verified_example_digest_tracks_writing_credits_and_sense(self):
        row = next(row for row in collect_public_rows() if row[3].get("exampleSentences"))
        before = example_digest([row])
        for change in (
            lambda d: d.update(ruleVersion=9999),
            lambda d: d["exampleSentences"][0]["translations"].update(en="changed"),
            lambda d: d["exampleSentences"][0]["provenance"]["original"].update(currentOwner="other"),
        ):
            item = copy.deepcopy(row)
            change(item[3])
            self.assertNotEqual(example_digest([item]), before)

    def test_source_policy_applies_even_when_an_inline_claim_has_a_citation(self):
        row = next(r for r in collect_public_rows() if r[3]["ruleID"] == "grammar.ja.ga.subject")
        row[3]["exampleSentences"] = [e for e in row[3]["exampleSentences"] if e["provenance"]["provider"] == "Tatoeba"]
        for change, message in [
            (lambda d: d["info"].update({"ja": {"Meaning": "[text](https://example.org/)"}}), "inline Meaning"),
            (lambda d: d["info"]["en"]["Guides"][0].update(description="added gloss"), "description"),
            (lambda d: d["info"].update({"fr": {}}), "English or Japanese"),
            (lambda d: d.update(levelLabel="N2"), "attributed levels"),
            (lambda d: d.update(examples=["https://example.org/#text=foo"]), "legacy"),
            (lambda d: d["exampleSentences"][0].pop("provenance"), "Sentence DB"),
            (lambda d: d["exampleSentences"][0].pop("translationOrigin"), "translationOrigin"),
            (lambda d: d["exampleSentences"][0].update(translationOrigin="human"), "require evidence"),
            (lambda d: d["exampleSentences"][0].update(translationOrigin="ai"), "AI wording"),
            (lambda d: d["exampleSentences"][0]["provenance"]["license"].update(id="other"), "license"),
            (lambda d: d["exampleSentences"][0]["translations"].update(fr="extra"), "single credited"),
        ]:
            item = copy.deepcopy(row)
            change(item[3])
            with self.subTest(message=message), self.assertRaisesRegex(ValueError, message):
                validate_source_content([item])
