"""Check Storybooks Japan alignment, offline attribution and review holds."""
from copy import deepcopy
import hashlib
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

from audit_sentence_reviews import review_matches, sha
from content import ROOT, load_yaml, validate_example_provenance
import storybook_examples as stories


class StorybookTests(unittest.TestCase):
    def setUp(self):
        self.data = load_yaml((ROOT / "grammar-ja/〜かな.yaml").read_text())
        self.example = self.data["exampleSentences"][0]
        self.rule = self.data["ruleID"]
        self.pick = stories.catalog()["selections"][self.rule]
        self.rows = [(None, self.data)]

    def test_exact_credit_direction_and_selection(self):
        validate_example_provenance(self.data, "ja", "fixture")
        for key, value in [
            ("sentence", ""), ("translationOrigin", "human"), ("translationEvidence", ""),
            ("translations.en", ""), ("provenance.license.id", "CC-BY-4.0"),
            ("provenance.attribution", ""), ("provenance.edition.englishRange", [1, 18]),
            ("provenance.sentenceDB.reviewState", "reviewed"), ("provenance.original.language", "ja"),
            ("provenance.translation.url", self.example["provenance"]["original"]["url"]),
        ]:
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, "Storybooks Japan"):
                item = deepcopy(self.example)
                target = item
                *fields, last = key.split(".")
                for field in fields:
                    target = target[field]
                target[last] = value
                validate_example_provenance({"exampleSentences": [item]}, "ja", "fixture")

    def test_never_join_across_blocks(self):
        def block(name, en, ja):
            return (f'<div id="{name}" class="columns"><div class="column def"><h3>{en}</h3></div>'
                    f'<div class="column l1"><h3>{ja}</h3></div></div>')

        a = block("text03", self.example["translations"]["en"], self.example["sentence"])
        b = block("text04", "x", "y")
        self.assertEqual(stories.columns(a + b, "text03"),
                         (self.example["translations"]["en"], self.example["sentence"]))
        for html in (b, a + a, a.partition('<div class="column l1">')[0] + b, a.replace(" l1", " def")):
            with self.assertRaises(ValueError):
                stories.columns(html, "text03")

    def test_pin_checked_before_cache_write_and_on_reuse(self):
        with tempfile.TemporaryDirectory() as tmp, patch.object(stories, "urlopen") as opener:
            root = Path(tmp).resolve()
            page = root / "paired" / (self.pick["story"] + ".html")
            opener.return_value.__enter__.return_value.read.return_value = b"test"
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                stories.english_page(root, self.pick, True)
            self.assertFalse(page.exists())
            pick = {**self.pick, "englishPageSHA256": hashlib.sha256(b"test").hexdigest()}
            self.assertEqual(stories.english_page(root, pick, True), "test")
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                stories.english_page(root, self.pick, True)
            self.assertEqual(opener.call_count, 2)
            self.assertEqual(page.read_bytes(), b"test")

    def test_exact_lesson_binding(self):
        with patch.object(stories, "read_pairs", return_value={self.rule: self.example}):
            self.assertEqual(stories.verify(self.rows, None), 1)
            for updates in ({"exampleSentences": []}, {"ruleID": "wrong"},
                            {"exampleSentences": [self.example, self.example]},
                            {"exampleSentences": [{**self.example, "sentence": ""}]}):
                with self.assertRaises(ValueError):
                    stories.verify([(None, {**self.data, **updates})], None)

    def test_both_license_cohorts_honor_review_holds(self):
        for filename in ("〜かな", "たものだ"):
            data = load_yaml((ROOT / f"grammar-ja/{filename}.yaml").read_text())
            item = data["exampleSentences"][0]
            source = item["provenance"]["sentenceDB"]["sourceID"]
            holds = {(source, sha(item["sentence"]), en): "hold"
                     for en in ("-", sha(item["translations"]["en"]))}
            result = review_matches([(None, data)], holds)
            self.assertEqual([m["scope"] for m in result["holds"]], ["japanese", "pair"])
