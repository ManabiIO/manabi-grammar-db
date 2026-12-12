import json
from pathlib import Path
import tempfile
import unittest

from content import collect_rows, parse_markdown_sections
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

    def test_all_public_rows_keep_their_identities_locales_and_real_explanations(self):
        rows = collect_rows()
        self.assertEqual(len(rows), 647)
        self.assertTrue(all("en" in data["info"] for _, _, _, data in rows))
        by_rule = {data["ruleID"]: data for _, _, _, data in rows}
        self.assertNotIn("Meaning", by_rule["grammar.ja.source.takoboto.1667"]["info"]["en"])
        self.assertIn("as if", by_rule["grammar.ja.source.takoboto.1316"]["info"]["en"]["Meaning"])
        self.assertIn("Guides", by_rule["grammar.ja.ga.subject"]["info"]["en"])
        self.assertIn("なけりゃ", by_rule["grammar.ja.nakya.negative-conditional"]["info"]["en"]["Meaning"])
