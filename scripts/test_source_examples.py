from contextlib import closing
from copy import deepcopy
import json
import sqlite3
import unittest
from unittest.mock import patch

from audit_coverage import with_source_examples
from build_companion_db import populate_companion_tables
from content import ROOT, load_yaml, parse_markdown_sections
import source_examples as source


class SupplementalExamplesTests(unittest.TestCase):
    def setUp(self):
        self.rows = []
        self.items = {}
        pins = {}
        for key, headword in ((source.GENJI, "〜まじき"), (source.JGRAM, "と伝えていただけませんか")):
            # These real lesson IDs also bind publisher ratings during the SQLite import.
            lesson = ROOT / "grammar-ja" / f"{headword}.yaml"
            row = load_yaml(lesson.read_text(encoding="utf-8"), lesson)
            self.assertEqual(row["ruleID"], key)
            version = row["ruleVersion"]
            path = ROOT / "grammar-ja" / f"{headword}.en.md"
            sections = parse_markdown_sections(path.read_text(encoding="utf-8"), headword, path)
            url = next(guide["url"] for guide in sections["Guides"] if guide.get("exampleLink"))
            item = {"sentence": key, "sourceUrl": url, "provenance": {"modifications": "fixture"}}
            if key == source.GENJI:
                item = source.genji_translation(item)
            self.items[key] = {"example": item, "ruleVersion": version}
            pins[key] = {"sha256": source.example_digest(item), "ruleVersion": version}
            self.rows.append(("ja", headword, 1, {**row, "info": {"en": sections}}))
        review = self.enterContext(patch.object(source, "REVIEW"))
        review.read_bytes.return_value = json.dumps(pins).encode()

    def test_only_reviewed_words_credits_and_placements_pass(self):
        source.validate(self.rows, self.items)
        for mutate in (
            lambda r: r.pop(source.JGRAM),
            lambda r: r.update(extra={}),
            lambda r: r[source.GENJI].update(ruleVersion=4),
            lambda r: r[source.GENJI]["example"].update(translationOrigin="human"),
            lambda r: r[source.GENJI]["example"]["translations"].update(en="unlabeled"),
            lambda r: r[source.JGRAM]["example"].update(sentence="changed"),
            lambda r: r[source.JGRAM]["example"]["provenance"].clear(),
        ):
            record = deepcopy(self.items)
            mutate(record)
            with self.assertRaises(ValueError):
                source.validate(self.rows, record)
        row = self.rows[0][-1]
        with patch.dict(row, exampleSentences=[{}]), self.assertRaises(ValueError):
            source.validate(self.rows, self.items)
        with patch.dict(row["info"]["en"], Guides=[]), self.assertRaises(ValueError):
            source.validate(self.rows, self.items)

    def test_combined_audit_preserves_base_rows_and_requires_matching_references(self):
        lessons = {}
        for *_, row in self.rows:
            key = row["ruleID"]
            lessons[key] = {"ruleVersion": row["ruleVersion"], "references": [key]}
            row["referenceBindings"] = [lessons[key]]
        bundle = {"schemaVersion": 1, "registrySHA256": "a" * 64, "lessons": lessons, "sourceExamples": self.items}
        result = with_source_examples(self.rows, bundle, "a" * 64)
        for *_, row in result:
            self.assertEqual(row["exampleSentences"], [self.items[row["ruleID"]]["example"]])
        self.assertTrue(all("exampleSentences" not in row for *_, row in self.rows))
        with self.assertRaisesRegex(ValueError, "registry"):
            with_source_examples(self.rows, bundle, "b" * 64)
        with patch.dict(lessons, {source.GENJI: {}}), self.assertRaisesRegex(ValueError, "Stale"):
            with_source_examples(self.rows, bundle, "a" * 64)

    def test_import_preserves_the_complete_records_and_ai_label(self):
        bundle = {"schemaVersion": 1, "sourceExamples": self.items}
        with closing(sqlite3.connect(":memory:")) as db:
            with self.assertRaisesRegex(ValueError, "registry digest"):
                populate_companion_tables(db, rows=self.rows, lesson_sources=bundle, registry_sha256="a" * 64)
            bundle["registrySHA256"] = "a" * 64
            with patch.dict(self.items[source.GENJI], ruleVersion=5), self.assertRaisesRegex(ValueError, "Stale"):
                populate_companion_tables(db, rows=self.rows, lesson_sources=bundle, registry_sha256="a" * 64)
            counts = populate_companion_tables(db, rows=self.rows, lesson_sources=bundle, registry_sha256="a" * 64)
            self.assertEqual(counts["lessonSourceExamples"], 2)
            restored = {key: {"ruleVersion": version, "example": json.loads(data)}
                        for key, version, data in db.execute("SELECT * FROM lesson_source_examples")}
            self.assertEqual(restored, self.items)
            rating = db.execute("SELECT sourceID, sourceJLPTLevel FROM grammar_jlpt_levels "
                                "WHERE ruleID=? AND citationIndex=0", (source.JGRAM,)).fetchone()
            self.assertEqual(rating, ("mazii.net", 4))
            en, = db.execute("SELECT exampleTranslationEN FROM display_metadata WHERE ruleID=?", (source.GENJI,)).fetchone()
            self.assertTrue(en.startswith("AI translation: "))
