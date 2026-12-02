from __future__ import annotations

import copy
import json
import unittest

from validate_meaning_evidence import MANIFEST, validate


class MeaningEvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.inventory = json.loads(MANIFEST.read_text(encoding="utf-8"))

    def test_current_english_meaning_inventory_has_scoped_sources(self):
        self.assertEqual(validate(), [])

    def test_editing_a_meaning_requires_evidence_review(self):
        changed = copy.deepcopy(self.inventory)
        changed["entries"][0]["meaningSHA256"] = "0" * 64
        errors = validate(manifest_data=changed)
        self.assertTrue(any("Meaning changed" in error for error in errors), errors)

    def test_source_must_be_linked_and_match_registered_identity(self):
        changed = copy.deepcopy(self.inventory)
        source = changed["entries"][0]["sources"][0]
        source["url"] = "https://example.org/unrelated"
        errors = validate(manifest_data=changed)
        self.assertTrue(any("source URL is not linked" in error for error in errors), errors)
        self.assertTrue(any("source URL disagrees with registry" in error for error in errors), errors)


if __name__ == "__main__":
    unittest.main()
