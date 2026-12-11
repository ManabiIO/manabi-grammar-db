"""Synthetic fixtures exercise identity and field selection without vendoring source prose."""
from __future__ import annotations

import copy
import hashlib
import json
import unittest

from reference_openjlpt import REPOSITORY, resolve_openjlpt


class OpenJLPTReferenceTests(unittest.TestCase):
    def setUp(self):
        self.revision = "a" * 40
        self.entry = {
            "id": "fixture",
            "pattern": "試験用",
            "meaning": "Synthetic meaning.",
            "formation": "Synthetic formation.",
            "notes": "Omitted synthetic note.",
            "examples": [{"ja": "Synthetic example.", "en": "Not selected."}],
        }
        self.source = {
            "id": "openjlpt",
            "attribution": "Fixture author",
            "snapshot": {"revision": self.revision, "assets": {}},
        }
        self.blobs = {}
        self.add_asset("n5.json", [self.entry])
        self.reference = {
            "id": "openjlpt:fixture",
            "sourceID": "openjlpt",
            "targetLanguage": "ja",
            "contentLanguage": "en",
            "entryID": "fixture",
            "title": "試験用",
            "aliases": [],
            "asset": "n5.json",
            "sourceURL": f"{REPOSITORY}/blob/{self.revision}/data/json/grammar/n5.json",
            "reviewedAt": "2026-12-10",
            "selector": {"fields": ["meaning", "formation"]},
        }

    def add_asset(self, name, rows=None, raw=None):
        blob = raw if raw is not None else json.dumps(rows, ensure_ascii=False).encode("utf-8")
        self.blobs[name] = blob
        self.source["snapshot"]["assets"][name] = {
            "url": "https://example.org/fixture",
            "sha256": hashlib.sha256(blob).hexdigest(),
        }

    def resolve(self, references=None):
        return resolve_openjlpt(
            self.source, [self.reference] if references is None else references, self.blobs
        )

    def test_selection_preserves_provenance_and_excludes_unselected_content(self):
        summaries = self.resolve()
        self.assertEqual(len(summaries), 1)
        summary = summaries[0]
        self.assertEqual(summary["excerpt"],
                         "Meaning: Synthetic meaning.\n\nFormation: Synthetic formation.")
        self.assertEqual(summary["revision"], self.revision)
        self.assertEqual(summary["observedAt"], self.reference["reviewedAt"])
        self.assertEqual(summary["credits"], ["Fixture author"])
        self.assertEqual(summary["sourceSHA256"],
                         self.source["snapshot"]["assets"]["n5.json"]["sha256"])
        self.assertEqual(summary["nativeEntryID"], "fixture")
        self.assertEqual(summary["locator"], {
            "asset": "n5.json", "entryID": "fixture", "fields": ["meaning", "formation"],
        })
        self.assertEqual(summary["examples"], [])
        self.assertNotIn("Omitted", json.dumps(summary))
        self.assertNotIn("Synthetic example", json.dumps(summary))
        self.reference["selector"]["fields"].append("notes")
        self.assertEqual(summary["locator"]["fields"], ["meaning", "formation"])

    def test_duplicate_json_keys_fail_even_in_unselected_fields(self):
        self.add_asset("n5.json", raw=(
            b'[{"id":"fixture","pattern":"fixture","notes":"one","notes":"two"}]'
        ))
        with self.assertRaisesRegex(ValueError, "duplicate JSON key"):
            self.resolve()

    def test_duplicate_entry_ids_fail_within_and_across_levels(self):
        for other_asset in ("n5.json", "n4.json"):
            with self.subTest(asset=other_asset):
                self.setUp()
                rows = [self.entry, self.entry] if other_asset == "n5.json" else [self.entry]
                self.add_asset(other_asset, rows)
                with self.assertRaisesRegex(ValueError, "duplicate entry ID"):
                    self.resolve()

    def test_selector_rejects_unreviewed_fields_duplicates_and_empty_selections(self):
        for fields in ([], ["examples"], ["meaning", "meaning"], [None], "meaning"):
            with self.subTest(fields=fields):
                self.reference["selector"]["fields"] = fields
                with self.assertRaisesRegex(ValueError, "invalid selected fields"):
                    self.resolve()

    def test_selected_field_must_exist_and_contain_text(self):
        for value in (None, "", " \n ", [], 42):
            with self.subTest(value=value):
                entry = {**self.entry, "meaning": value}
                self.add_asset("n5.json", [entry])
                with self.assertRaisesRegex(ValueError, "fixture.meaning must be a nonempty string"):
                    self.resolve()
        entry = dict(self.entry)
        del entry["formation"]
        self.add_asset("n5.json", [entry])
        with self.assertRaisesRegex(ValueError, "fixture.formation must be a nonempty string"):
            self.resolve()

    def test_identity_title_asset_language_and_source_url_cannot_drift(self):
        original = copy.deepcopy(self.reference)
        changes = {
            "id": "openjlpt:different",
            "entryID": "missing",
            "sourceID": "other",
            "title": "Different title",
            "asset": "n4.json",
            "contentLanguage": "ja",
            "targetLanguage": "en",
            "sourceURL": f"{REPOSITORY}/blob/main/data/json/grammar/n5.json",
        }
        for key, value in changes.items():
            with self.subTest(key=key):
                self.reference = {**original, key: value}
                with self.assertRaises(ValueError):
                    self.resolve()
        self.reference = {**original, "id": "openjlpt:missing", "entryID": "missing"}
        with self.assertRaisesRegex(ValueError, "unknown entry ID"):
            self.resolve()

    def test_malformed_unverified_and_missing_data_fail_closed(self):
        for raw in (b"[", b"\xff", b"{}", b"[null]", b'[NaN]'):
            with self.subTest(raw=raw):
                self.add_asset("n5.json", raw=raw)
                with self.assertRaises(ValueError):
                    self.resolve()
        self.add_asset("n5.json", [self.entry])
        self.blobs["n5.json"] += b" "
        with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
            self.resolve()
        del self.blobs["n5.json"]
        with self.assertRaisesRegex(ValueError, "missing verified bytes"):
            self.resolve()

    def test_duplicate_references_fail_instead_of_emitting_duplicate_summaries(self):
        with self.assertRaisesRegex(ValueError, "duplicate reference ID"):
            self.resolve([self.reference, self.reference])


if __name__ == "__main__":
    unittest.main()
