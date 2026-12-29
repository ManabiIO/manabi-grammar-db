from pathlib import Path
import tempfile
import unittest

import yaml

from content import collect_rows
from validate_jmdict_mappings import validate_mappings


class LearningEquivalenceValidationTests(unittest.TestCase):
    def collect(self, *entries):
        with tempfile.TemporaryDirectory() as temporary:
            root = Path(temporary).resolve()
            grammar = root / "grammar-ja"
            grammar.mkdir()
            for index, entry in enumerate(entries):
                data = {"ruleID": f"grammar.ja.rule{index}", "ruleVersion": 1, "examples": [], **entry}
                (grammar / f"rule{index}.yaml").write_text(yaml.safe_dump(data), encoding="utf-8")
            return collect_rows(root, registry={"references": [], "bindings": []})

    def test_requires_a_positive_integer_and_matching_primary_id(self):
        for value in (0, -1, 2147483648, True, "101", 101.0, None):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "learningEquivalentJmdictId"):
                self.collect({"jmdictId": 101, "learningEquivalentJmdictId": value})
        with self.assertRaisesRegex(ValueError, "jmdictId"):
            self.collect({"learningEquivalentJmdictId": 101, "jmdictMappings": [{"ids": [101]}]})
        with self.assertRaisesRegex(ValueError, "must match the primary jmdictId"):
            self.collect({"jmdictId": 101, "learningEquivalentJmdictId": 102})

    def test_rejects_alternative_mappings_on_the_marked_rule(self):
        for alternative in ({"ids": [102]}, {"ids": [101, 102]}):
            with self.subTest(alternative=alternative), self.assertRaisesRegex(ValueError, "exactly one JMdict mapping"):
                self.collect({"jmdictId": 101, "learningEquivalentJmdictId": 101,
                              "jmdictMappings": [alternative]})

    def test_rejects_multiple_claims_and_conflicting_standalone_mappings(self):
        reviewed = {"jmdictId": 101, "learningEquivalentJmdictId": 101}
        with self.assertRaisesRegex(ValueError, "already claimed by grammar.ja.rule0"):
            self.collect(reviewed, reviewed)
        for other in ({"jmdictId": 101}, {"jmdictMappings": [{"ids": [101]}]}):
            with self.subTest(other=other), self.assertRaisesRegex(ValueError, "standalone mapping on grammar.ja.rule0"):
                self.collect(other, reviewed)

    def test_accepts_explicit_primary_mapping_and_multi_entry_occurrences(self):
        rows = self.collect(
            {"jmdictId": 101, "learningEquivalentJmdictId": 101,
             "jmdictMappings": [{"ids": [101], "form": "word"}]},
            {"jmdictMappings": [{"ids": [102, 101]}]},
        )
        self.assertEqual(rows[0][3]["learningEquivalentJmdictId"], 101)
        self.assertNotIn("learningEquivalentJmdictId", rows[1][3])
        self.assertEqual(validate_mappings(rows, {101, 102})["errors"], [])

    def test_reference_validator_checks_marked_word_id(self):
        rows = self.collect({"jmdictId": 101, "learningEquivalentJmdictId": 101})
        self.assertEqual(validate_mappings(rows, {102})["errors"], [
            "grammar.ja.rule0 (rule0): learningEquivalentJmdictId references unknown JMdict ID 101",
        ])
