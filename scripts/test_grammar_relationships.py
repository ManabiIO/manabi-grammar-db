import json
from pathlib import Path
import tempfile
import unittest

from grammar_relationships import (
    load_relationships,
    normalize_relationships,
    relationship_rows_sha256,
)


class GrammarRelationshipTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.path = Path(self.temp.name) / "jgram-relationships.json"
        self.pin = "a" * 64
        self.source = {
            "id": "takoboto", "name": "JGram via Takoboto", "licenseID": "CC-BY-SA-2.0",
            "licenseURL": "https://creativecommons.org/licenses/by-sa/2.0/",
            "attribution": "JGram contributors and Takoboto",
            "release": {
                "tag": "v0.2.0", "commit": "b" * 40,
                "repository": "https://example.org/archive",
                "assets": {"grammar.sqlite": self.pin},
            },
        }
        self.references = [
            {"id": "takoboto:17", "sourceID": "takoboto", "entryID": 17, "title": "same title",
             "targetLanguage": "ja", "contentLanguage": "en", "sourceURL": "https://example.org/17"},
            {"id": "takoboto:23", "sourceID": "takoboto", "entryID": 23, "title": "same title",
             "targetLanguage": "ja", "contentLanguage": "en", "sourceURL": "https://example.org/23"},
        ]
        self.registry = {
            "sources": [self.source], "references": self.references,
            "bindings": [
                {"ruleID": "grammar.ja.first", "ruleVersion": 2, "readerLanguage": "en", "references": ["takoboto:17"]},
                {"ruleID": "grammar.ja.second", "ruleVersion": 4, "readerLanguage": "en", "references": ["takoboto:23"]},
            ],
        }
        self.snapshot = {
            "schemaVersion": 1, "archiveSHA256": self.pin,
            "relatedEntries": [
                {"originEntryID": 17, "targetEntryID": 23, "position": 1},
                {"originEntryID": 17, "targetEntryID": 23, "position": 5},
            ],
        }
        self.save()
        self.rows = [
            ("ja", "一", 1, {"ruleID": "grammar.ja.first", "ruleVersion": 2}),
            ("ja", "二", 1, {"ruleID": "grammar.ja.second", "ruleVersion": 4}),
        ]
        self.rows_sha256 = relationship_rows_sha256(self.snapshot["relatedEntries"])

    def save(self):
        self.path.write_text(json.dumps(self.snapshot), encoding="utf-8")

    def test_positions_resolve_by_reference_id_and_include_source_revision(self):
        links = normalize_relationships(
            self.path, self.registry, self.rows, expected_count=2,
            expected_rows_sha256=self.rows_sha256,
        )
        self.assertEqual(len(links), 2)
        self.assertEqual([link["position"] for link in links], [1, 5])
        self.assertEqual({link["targetReferenceID"] for link in links}, {"takoboto:23"})
        self.assertEqual({link["targetRuleID"] for link in links}, {"grammar.ja.second"})
        self.assertEqual({link["targetRuleVersion"] for link in links}, {4})
        self.assertEqual({link["sourceURL"] for link in links}, {"https://example.org/23"})
        self.assertEqual({link["archiveTag"] for link in links}, {"v0.2.0"})
        self.assertEqual({link["archiveCommit"] for link in links}, {"b" * 40})
        self.assertEqual({link["archiveSHA256"] for link in links}, {self.pin})
        self.assertEqual({link["licenseURL"] for link in links}, {self.source["licenseURL"]})

    def test_archive_pin_and_unique_position_are_required(self):
        self.snapshot["archiveSHA256"] = "c" * 64
        self.save()
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            load_relationships(
                self.path, self.registry, expected_count=2,
                expected_rows_sha256=self.rows_sha256,
            )
        self.snapshot["archiveSHA256"] = self.pin
        self.snapshot["relatedEntries"].append(dict(self.snapshot["relatedEntries"][0]))
        self.save()
        with self.assertRaisesRegex(ValueError, "duplicate relationship position"):
            load_relationships(
                self.path, self.registry, expected_count=2,
                expected_rows_sha256=self.rows_sha256,
            )

    def test_dangling_endpoints_and_prose_are_rejected(self):
        self.snapshot["relatedEntries"][0]["targetEntryID"] = 99
        self.save()
        with self.assertRaisesRegex(ValueError, "endpoint"):
            load_relationships(
                self.path, self.registry, expected_count=2,
                expected_rows_sha256=self.rows_sha256,
            )

    def test_valid_endpoint_corruption_is_rejected_by_canonical_rows_digest(self):
        self.snapshot["relatedEntries"][0]["targetEntryID"] = 17
        self.save()
        with self.assertRaisesRegex(ValueError, "canonical archive digest"):
            load_relationships(
                self.path, self.registry, expected_count=2,
                expected_rows_sha256=self.rows_sha256,
            )
        self.snapshot["relatedEntries"][0]["targetEntryID"] = 23
        self.snapshot["relatedEntries"][0]["label"] = "source prose"
        self.save()
        with self.assertRaisesRegex(ValueError, "only endpoint IDs and position"):
            load_relationships(self.path, self.registry)

    def test_unlinked_archive_reference_must_still_have_its_own_rule(self):
        self.references.append({**self.references[0], "entryID": 99, "id": "takoboto:99"})
        with self.assertRaisesRegex(ValueError, "Missing current Takoboto rule binding for takoboto:99"):
            normalize_relationships(self.path, self.registry, self.rows, expected_count=2,
                                    expected_rows_sha256=self.rows_sha256)
        self.registry["bindings"][0]["references"].append("takoboto:99")
        with self.assertRaisesRegex(ValueError, "Multiple Takoboto entries for rule"):
            normalize_relationships(self.path, self.registry, self.rows, expected_count=2,
                                    expected_rows_sha256=self.rows_sha256)

    def test_stale_or_missing_rule_bindings_are_rejected(self):
        with self.assertRaisesRegex(ValueError, "No current grammar row"):
            normalize_relationships(
                self.path, self.registry, self.rows[:1], expected_count=2,
                expected_rows_sha256=self.rows_sha256,
            )
        self.rows[0][3]["ruleVersion"] = 3
        with self.assertRaisesRegex(ValueError, "Stale Takoboto rule binding"):
            normalize_relationships(
                self.path, self.registry, self.rows, expected_count=2,
                expected_rows_sha256=self.rows_sha256,
            )


if __name__ == "__main__":
    unittest.main()
