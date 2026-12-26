from contextlib import closing
from copy import deepcopy
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from audit_coverage import with_source_examples
import build_db
from build_companion_db import populate_companion_tables
from content import ROOT, load_yaml, parse_markdown_sections
import source_examples as source
import headword_examples as headwords


class SupplementalExamplesTests(unittest.TestCase):
    def setUp(self):
        self.rows = []
        self.items = {}
        self.pins = json.loads(source.REVIEW.read_bytes())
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
            self.pins[key] = {"sha256": source.example_digest(item), "ruleVersion": version}
            self.rows.append(("ja", headword, 1, {**row, "info": {"en": sections}}))
        review = self.enterContext(patch.object(source, "REVIEW"))
        review.read_bytes.side_effect = lambda: json.dumps(self.pins).encode()

    def add_variant_lessons(self):
        for head in ("今ごろになって ~も", "いかんによらず", "ようではないか", "と言ったらない"):
            lesson = ROOT / "grammar-ja" / f"{head}.yaml"
            row = load_yaml(lesson.read_text(encoding="utf-8"), lesson)
            key = row["ruleID"]
            entry = int(key.rsplit(".", 1)[1])
            example_id = source.JGRAM_PAIRS[entry][0]
            path = lesson.with_suffix(".en.md")
            row["info"] = {"en": parse_markdown_sections(path.read_text(encoding="utf-8"), head, path)}
            item = {"sentence": key, "sourceUrl": f"https://takoboto.jp/bunpo/{entry}/#editable_Phrase_{example_id}",
                    "translations": {"en": key}, "translationOrigin": "source-unknown"}
            self.pins[key]["sha256"] = source.example_digest(item)
            self.items[key] = {"ruleVersion": row["ruleVersion"], "example": item}
            self.rows.append(("ja", head, 1, row))

    def test_new_supplements_require_the_exact_sense_or_focused_guide(self):
        self.add_variant_lessons()
        previous = deepcopy(self.items)
        for head, key in (("〜に越したことは無いが", headwords.NINJAL), ("かけると", headwords.AOZORA)):
            path = ROOT / "grammar-ja" / f"{head}.yaml"
            row = load_yaml(path.read_text(), path)
            version = row["ruleVersion"]
            guide = path.with_suffix(".en.md")
            row["info"] = {"en": parse_markdown_sections(guide.read_text(), head, guide)}
            if key == headwords.NINJAL:
                row["referenceBindings"] = [{"readerLanguage": "en", "ruleVersion": version,
                                             "references": [headwords.REFERENCE]}]
                url = "https://doi.org/10.15084/0002000610"
            else:
                url, = [g["url"] for g in row["info"]["en"]["Guides"] if g.get("exampleLink")]
            item = {"sentence": key, "sourceUrl": url}
            self.pins[key]["sha256"] = source.example_digest(item)
            self.items[key] = {"example": item, "ruleVersion": version}
            self.rows.append(("ja", head, 1, row))
        source.validate(self.rows, previous)
        source.validate(self.rows, self.items)
        for key in (headwords.NINJAL, headwords.AOZORA):
            with self.assertRaisesRegex(ValueError, "Incomplete"):
                source.validate(self.rows, {k: item for k, item in self.items.items() if k != key})
        with patch.dict(self.rows[-2][-1], referenceBindings=[]), self.assertRaisesRegex(ValueError, "sense"):
            source.validate(self.rows, self.items)
        with patch.dict(self.rows[-1][-1]["info"]["en"], Guides=[]), self.assertRaisesRegex(ValueError, "guide"):
            source.validate(self.rows, self.items)

    def test_aozora_cache_fails_closed_before_any_download_or_write(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        cache = Path(directory).resolve()
        target = cache / headwords.CACHE_NAME
        with patch.object(headwords, "urlopen") as fetch:
            with self.assertRaises(FileNotFoundError):
                headwords.aozora_example(cache, True)
            fetch.assert_not_called()
            fetch.return_value.__enter__.return_value.read.return_value = b"modified"
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                headwords.aozora_example(cache, False)
            self.assertFalse(target.exists())
            target.write_bytes(b"modified")
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                headwords.aozora_example(cache, False)
            self.assertEqual(fetch.call_count, 1)

    def test_expansion_is_complete_and_requires_documented_variants(self):
        original = deepcopy(self.items)
        self.add_variant_lessons()
        source.validate(self.rows, original)
        source.validate(self.rows, self.items)
        row = self.rows[-1][-1]
        key = row["ruleID"]
        partial = {k: v for k, v in self.items.items() if k != key}
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            source.validate(self.rows, partial)
        with patch.dict(row, exampleSentences=[{"sentence": key}]), self.assertRaisesRegex(ValueError, "variant"):
            source.validate(self.rows, self.items)
        with patch.dict(row["info"]["en"], Guides=[]), self.assertRaisesRegex(ValueError, "guide"):
            source.validate(self.rows, self.items)
        with patch.dict(self.items[key]["example"], sentence="changed"), self.assertRaisesRegex(ValueError, "changed"):
            source.validate(self.rows, self.items)

    def test_variant_indices_survive_supplements_and_previews_use_headword(self):
        self.add_variant_lessons()
        bundle = {"schemaVersion": 1, "registrySHA256": "a" * 64, "sourceExamples": self.items}
        directory = self.enterContext(tempfile.TemporaryDirectory())
        out = Path(directory).resolve()
        db_path = out / "test.sqlite"
        with patch.multiple(build_db, OUTDIR=out, DBFILE=db_path):
            build_db.create_database(self.rows, [], companion_kwargs={
                "lesson_sources": bundle, "registry_sha256": bundle["registrySHA256"]})
        with closing(sqlite3.connect(db_path)) as db:
            for *_, row in self.rows[2:]:
                key = row["ruleID"]
                records = db.execute(
                    "SELECT sourceKind, exampleIndex, sentence FROM grammar_lesson_examples "
                    "WHERE ruleID=? ORDER BY exampleIndex", (key,)).fetchall()
                self.assertEqual(records, [("sentence-db", 0, row["exampleSentences"][0]["sentence"]),
                                           ("publisher", 1, key)])
                self.assertEqual(db.execute("SELECT exampleIndex FROM grammar_example_variants WHERE ruleID=?",
                                            (key,)).fetchall(), [(0,)])
                self.assertEqual(db.execute(
                    "SELECT sourceKind, exampleIndex, sentence, illustratedVariant FROM grammar_lesson_previews "
                    "WHERE ruleID=?", (key,)).fetchall(), [("publisher", 1, key, None)])
                self.assertEqual(db.execute("SELECT exampleSentencePreview FROM display_metadata WHERE ruleID=?",
                                            (key,)).fetchone(), (key,))

    def test_corpus_previews_are_complete_and_bound_to_the_displayed_record(self):
        directory = self.enterContext(tempfile.TemporaryDirectory())
        out = Path(directory).resolve()
        db_path = out / "preview.sqlite"
        rows = []
        for head in ("なくちゃ", "と言ったらない"):
            data = load_yaml((ROOT / "grammar-ja" / f"{head}.yaml").read_text())
            guide = ROOT / "grammar-ja" / f"{head}.en.md"
            data["info"] = {"en": parse_markdown_sections(guide.read_text(), head, guide)}
            rows.append(("ja", head, 1, data))
        self.assertGreater(len(rows[0][-1]["exampleSentences"][0]["translations"]["en"]), 160)
        with patch.multiple(build_db, OUTDIR=out, DBFILE=db_path):
            build_db.create_database(rows, [])
        with closing(sqlite3.connect(db_path)) as db:
            for *_, row in rows:
                record = row["exampleSentences"][0]
                result, = db.execute(
                    "SELECT sourceKind, exampleIndex, sentence, translations, provenance, illustratedVariant, "
                    "exampleSentencePreview, exampleTranslationEN FROM grammar_lesson_previews "
                    "JOIN display_metadata USING (ruleID, ruleVersion) WHERE ruleID=?", (row["ruleID"],))
                self.assertEqual(result[:3], ("sentence-db", 0, record["sentence"]))
                self.assertEqual(json.loads(result[3]), record["translations"])
                self.assertEqual(json.loads(result[4]), record["provenance"])
                self.assertEqual(json.loads(result[5] or "null"), record.get("illustratedVariant"))
                self.assertEqual(result[6:], (record["sentence"], record["translations"]["en"]))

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
        self.add_variant_lessons()
        lessons = {}
        for *_, row in self.rows:
            key = row["ruleID"]
            lessons[key] = {"ruleVersion": row["ruleVersion"], "references": [key]}
            row["referenceBindings"] = [lessons[key]]
        bundle = {"schemaVersion": 1, "registrySHA256": "a" * 64, "lessons": lessons, "sourceExamples": self.items}
        result = with_source_examples(self.rows, bundle, "a" * 64)
        for base, combined in zip(self.rows, result, strict=True):
            row = combined[-1]
            self.assertEqual(row["exampleSentences"], [*base[-1].get("exampleSentences", ()),
                                                       self.items[row["ruleID"]]["example"]])
        self.assertTrue(all("exampleSentences" not in row for *_, row in self.rows[:2]))
        self.assertTrue(all(len(row["exampleSentences"]) == 1 for *_, row in self.rows[2:]))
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
