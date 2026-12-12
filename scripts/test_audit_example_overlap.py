from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from audit_example_overlap import audit_example_overlap, find_overlaps, read_archive_examples


class ExampleOverlapAuditTests(unittest.TestCase):
    def test_matches_include_all_archive_ids_without_disclosing_wording(self):
        rows = [
            ("ja", "例", 1, {"ruleID": "grammar.ja.z", "exampleSentences": [
                {"sentence": "！？\u3000"},
                {"sentence": "「Ａ、猫！」"},
                {"sentence": "山です。", "sourceUrl": "https://example.org/synthetic"},
                {"sentence": "川です。", "provenance": {"provider": "Tatoeba"}},
            ]}),
            ("fr", "exemple", 1, {"ruleID": "grammar.fr.example", "exampleSentences": [
                {"sentence": "山です。"},
            ]}),
            ("ja", "山", 1, {"ruleID": "grammar.ja.a", "exampleSentences": [
                {"sentence": "山です。"},
            ]}),
            ("ja", "川", 1, {"ruleID": "grammar.ja.no-examples"}),
        ]
        archive_examples = [
            (1, 1, "！？\u3000"),
            (1, 2, None),
            (1, 3, ""),
            (2, 7, "A\t猫｡"),
            (2, 8, "「Ａ、猫！」"),
            (3, 7, "「Ａ、猫！」"),
            (4, 9, "山です。"),
            (4, 10, "川です。"),
        ]
        expected = [
            ("grammar.ja.a", 1, 4, 9, "exact", False),
            ("grammar.ja.z", 2, 2, 7, "normalized", False),
            ("grammar.ja.z", 2, 2, 8, "exact", False),
            ("grammar.ja.z", 2, 3, 7, "exact", False),
            ("grammar.ja.z", 3, 4, 9, "exact", True),
            ("grammar.ja.z", 4, 4, 10, "exact", True),
        ]
        fields = (
            "ruleID", "exampleIndex", "archiveEntryID", "archiveExampleID", "match", "hasRecordedSource",
        )
        self.assertEqual(find_overlaps(rows, archive_examples), [
            dict(zip(fields, match, strict=True)) for match in expected
        ])

    def test_audits_validated_rows_against_a_synthetic_archive(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        path = root / "synthetic # archive.sqlite"
        with closing(sqlite3.connect(path)) as database, database:
            database.execute(
                "CREATE TABLE examples (entry_id INTEGER, source_id INTEGER, japanese TEXT)"
            )
            database.executemany("INSERT INTO examples VALUES (?, ?, ?)", [
                (10, 8, "星が出た。"),
                (10, 2, "星が出た。"),
            ])
        pin = hashlib.sha256(path.read_bytes()).hexdigest()
        registry = {"sources": [{
            "id": "takoboto",
            "release": {"assets": {"grammar.sqlite": pin}},
        }], "references": [], "bindings": []}
        grammar = root / "grammar-ja"
        grammar.mkdir()
        entry = grammar / "星.yaml"
        fixture = {
            "ruleID": "grammar.ja.star",
            "ruleVersion": 1,
            "examples": [],
            "exampleSentences": [{"sentence": "星が出た。"}],
        }
        entry.write_text(json.dumps(fixture, ensure_ascii=False), encoding="utf-8")
        with patch("audit_example_overlap.load_registry", return_value=registry):
            report = audit_example_overlap(path, root)
            fixture["ruleVersion"] = 0
            entry.write_text(json.dumps(fixture, ensure_ascii=False), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "ruleVersion"):
                audit_example_overlap(path, root)

        self.assertEqual([match["archiveExampleID"] for match in report["matches"]], [2, 8])
        self.assertNotIn("星が出た。", json.dumps(report, ensure_ascii=False))

    def test_missing_and_mismatched_archives_fail_before_sqlite_connects(self):
        root = Path(self.enterContext(tempfile.TemporaryDirectory()))
        path = root / "grammar.sqlite"
        with patch("audit_example_overlap.sqlite3.connect") as connect:
            with self.assertRaisesRegex(ValueError, "expected a local copy"):
                read_archive_examples(path, "0" * 64)
            path.write_bytes(b"synthetic incorrect archive")
            with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
                read_archive_examples(path, "0" * 64)
            connect.assert_not_called()


if __name__ == "__main__":
    unittest.main()
