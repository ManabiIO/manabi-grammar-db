from contextlib import closing
from pathlib import Path
import os
import shutil
import stat
import json
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

import yaml

import build_db


class DatabasePublicationTests(unittest.TestCase):
    def setUp(self):
        self.work = Path(tempfile.mkdtemp(prefix="manabi-db-publication-")).resolve()
        self.output = self.work / "dist"
        self.output.mkdir()
        self.database = self.output / "manabi-grammar.sqlite"
        self.patches = [
            patch.object(build_db, "DBROOT", self.work),
            patch.object(build_db, "OUTDIR", self.output),
            patch.object(build_db, "DBFILE", self.database),
            patch.object(Path, "home", return_value=self.work),
        ]
        for item in self.patches:
            item.start()
        self.addCleanup(self.clean_up)

    def clean_up(self):
        for item in reversed(self.patches):
            item.stop()
        trash = Path.home() / ".Trash"
        self.assertEqual(trash.resolve(), trash)
        trash.mkdir(exist_ok=True)
        shutil.move(str(self.work), str(trash / self.work.name))

    def test_failed_insert_preserves_previous_complete_snapshot(self):
        original = [("ja", "猫", 1, {"ruleID": "grammar.ja.cat"})]
        build_db.create_database(original)
        before = self.database.read_bytes()
        with self.assertRaises(sqlite3.IntegrityError):
            build_db.create_database(original + original)
        self.assertEqual(self.database.read_bytes(), before)
        self.assertEqual(list(self.output.glob(".grammar-*.sqlite")), [])
        with closing(sqlite3.connect(self.database)) as connection:
            self.assertEqual(connection.execute("PRAGMA integrity_check").fetchone(), ("ok",))
            self.assertEqual(connection.execute("SELECT headword FROM grammar").fetchall(), [("猫",)])

    def test_successful_replacement_publishes_new_rows_and_preserves_backup(self):
        build_db.create_database([("ja", "猫", 1, {})])
        before = self.database.read_bytes()
        build_db.create_database([("ja", "犬", 1, {})])
        with closing(sqlite3.connect(self.database)) as connection:
            self.assertEqual(connection.execute("SELECT headword FROM grammar").fetchall(), [("犬",)])
            self.assertEqual(connection.execute("PRAGMA journal_mode").fetchone(), ("delete",))
        backups = list((self.work / ".Trash").glob("manabi-grammar-*.sqlite"))
        self.assertEqual(len(backups), 1)
        self.assertEqual(backups[0].read_bytes(), before)

    def test_output_symlink_is_rejected_without_changing_its_target(self):
        target = self.work / "unrelated.sqlite"
        target.write_bytes(b"preserve")
        self.database.symlink_to(target)
        with self.assertRaisesRegex(ValueError, "Unexpected database output"):
            build_db.create_database([])
        self.assertEqual(target.read_bytes(), b"preserve")

    def test_backup_and_replacement_failures_preserve_previous_database(self):
        build_db.create_database([("ja", "猫", 1, {})])
        before = self.database.read_bytes()
        for fault in [patch.object(shutil, "copy2", side_effect=OSError("backup failed")),
                      patch.object(Path, "replace", side_effect=OSError("replace failed"))]:
            with fault, self.assertRaises(OSError):
                build_db.create_database([("ja", "犬", 1, {})])
            self.assertEqual(self.database.read_bytes(), before)
            self.assertEqual(list(self.output.glob(".grammar-*.sqlite")), [])

    def test_rule_ids_are_unique_and_payload_identity_matches_path(self):
        directory = self.work / "grammar-ja"
        directory.mkdir()
        record = {
            "ruleID": "grammar.ja.fixture", "ruleVersion": 1, "examples": [],
        }
        (directory / "猫.yaml").write_text(yaml.safe_dump(record), encoding="utf-8")
        self.assertEqual(build_db.collect_rows()[0][:3], ("ja", "猫", 1))
        second = directory / "犬.yaml"
        second.write_text(yaml.safe_dump(record), encoding="utf-8")
        with self.assertRaisesRegex(SystemExit, "duplicate ruleID"):
            build_db.collect_rows()
        record["ruleID"] = "grammar.ja.dog"
        record["headword"] = "鳥"
        second.write_text(yaml.safe_dump(record), encoding="utf-8")
        with self.assertRaisesRegex(SystemExit, "identity must match"):
            build_db.collect_rows()

    def test_stable_rule_lookup_is_indexed_and_duplicate_ids_cannot_publish(self):
        rows = [("ja", "猫", 1, {"ruleID": "grammar.ja.cat"})]
        build_db.create_database(rows)
        before = self.database.read_bytes()
        with closing(sqlite3.connect(self.database)) as connection:
            query = "SELECT headword FROM grammar WHERE json_extract(data, '$.ruleID') = ?"
            self.assertEqual(connection.execute(query, ("grammar.ja.cat",)).fetchall(), [("猫",)])
            plan = connection.execute("EXPLAIN QUERY PLAN " + query, ("grammar.ja.cat",)).fetchall()
            self.assertTrue(any("grammar_rule_id" in row[3] for row in plan))
        with self.assertRaises(sqlite3.IntegrityError):
            build_db.create_database(rows + [("ja", "犬", 1, {"ruleID": "grammar.ja.cat"})])
        self.assertEqual(self.database.read_bytes(), before)

    def test_jmdict_id_lookup_uses_partial_index(self):
        rows = [
            ("ja", "猫", 1, {"ruleID": "grammar.ja.cat", "jmdictId": 1467640}),
            ("ja", "犬", 1, {"ruleID": "grammar.ja.dog"}),
        ]
        build_db.create_database(rows)
        with sqlite3.connect(self.database) as connection:
            query = (
                "SELECT headword FROM grammar "
                "WHERE json_extract(data, '$.jmdictId') = ? "
                "AND json_extract(data, '$.jmdictId') IS NOT NULL"
            )
            self.assertEqual(connection.execute(query, (1467640,)).fetchall(), [("猫",)])
            plan = connection.execute("EXPLAIN QUERY PLAN " + query, (1467640,)).fetchall()
            self.assertTrue(any("grammar_jmdict_id" in row[3] for row in plan), plan)

    def test_learning_equivalence_is_preserved_in_the_public_row(self):
        marked = {"ruleID": "grammar.ja.cat", "jmdictId": 1467640, "learningEquivalentJmdictId": 1467640}
        unmarked = {"ruleID": "grammar.ja.dog", "jmdictId": 1264380}
        build_db.create_database([("ja", "猫", 1, marked), ("ja", "犬", 1, unmarked)])
        with closing(sqlite3.connect(self.database)) as connection:
            rows = connection.execute("SELECT data FROM grammar ORDER BY headword").fetchall()
            self.assertEqual([json.loads(data) for data, in rows], [unmarked, marked])

    def test_jmdict_mappings_table_indexes_singles_and_combos(self):
        rows = [
            ("ja", "猫", 1, {"ruleID": "grammar.ja.cat", "ruleVersion": 2, "jmdictId": 1467640}),
            ("ja", "〜に足る", 1, {
                "ruleID": "grammar.ja.nitaru",
                "ruleVersion": 3,
                "jmdictMappings": [{"ids": [2028990, 1404750], "form": "に + 足る"}],
            }),
            ("ja", "としたら", 1, {
                "ruleID": "grammar.ja.toshitara",
                "ruleVersion": 1,
                "jmdictId": 2100750,
                "jmdictMappings": [
                    {"ids": [2100750], "form": "としたら"},
                    {"ids": [2100740], "form": "とすれば"},
                ],
            }),
        ]
        build_db.create_database(rows)
        with closing(sqlite3.connect(self.database)) as connection:
            combo_query = "SELECT DISTINCT ruleID FROM grammar_jmdict_mappings WHERE comboKey = ?"
            self.assertEqual(connection.execute(combo_query, ("2028990+1404750",)).fetchall(), [("grammar.ja.nitaru",)])
            plan = connection.execute("EXPLAIN QUERY PLAN " + combo_query, ("2028990+1404750",)).fetchall()
            self.assertTrue(any("grammar_jmdict_mappings_combo" in row[3] for row in plan), plan)
            single_rows = connection.execute(
                "SELECT ruleID, mappingIndex, comboKey, form FROM grammar_jmdict_mappings ORDER BY ruleID, mappingIndex, position"
            ).fetchall()
            self.assertEqual(single_rows, [
                ("grammar.ja.cat", 0, "1467640", None),
                ("grammar.ja.nitaru", 0, "2028990+1404750", "に + 足る"),
                ("grammar.ja.nitaru", 0, "2028990+1404750", "に + 足る"),
                ("grammar.ja.toshitara", 0, "2100750", "としたら"),
                ("grammar.ja.toshitara", 1, "2100740", "とすれば"),
            ])

    def test_guide_view_keeps_fragments_order_and_variant_boundaries(self):
        first = {"name": "A", "url": "https://example.org/a#:~:text=a%20b", "recommended": True, "exampleLink": True}
        second = {"name": "B", "url": "https://example.org/b#section"}
        build_db.create_database([
            ("ja", "A", 1, {"ruleID": "a", "ruleVersion": 3,
                            "info": {"en": {"Guides": [first, second]}, "ja": {"Q&A": [second]}}}),
            ("ja", "A", 2, {"ruleID": "b", "ruleVersion": 4, "info": {"ja": {"Guides": [second]}}}),
        ])
        with closing(sqlite3.connect(self.database)) as connection:
            rows = connection.execute("""
                SELECT variant, ruleID, ruleVersion, contentLocale, guideIndex, name, url, recommended, exampleLink
                FROM grammar_guides ORDER BY variant, guideIndex
            """).fetchall()
        self.assertEqual(rows, [
            (1, "a", 3, "en", 0, "A", first["url"], 1, 1),
            (1, "a", 3, "en", 1, "B", second["url"], 0, 0),
            (2, "b", 4, "ja", 0, "B", second["url"], 0, 0),
        ])

    def test_shared_references_require_exact_sense_language_and_locale(self):
        def row(lang, variant, rule, locale, refs):
            return lang, "A", variant, {
                "ruleID": rule, "ruleVersion": variant,
                "referenceBindings": [{"readerLanguage": locale, "ruleVersion": variant, "references": refs}],
            }

        build_db.create_database([
            row("ja", 1, "a", "en", ["x:1.1", "x:1.2"]),
            row("ja", 2, "b", "en", ["x:1.2"]),
            row("ja", 3, "c", "en", ["x:1.3"]),
            row("ja", 4, "d", "ja", ["x:1.2"]),
            row("en", 5, "e", "en", ["x:1.2"]),
        ])
        with closing(sqlite3.connect(self.database)) as connection:
            pairs = connection.execute("""
                SELECT ruleID, ruleVersion, referenceID, otherRuleID, otherRuleVersion
                FROM grammar_shared_references ORDER BY ruleID
            """).fetchall()
        self.assertEqual(pairs, [("a", 1, "x:1.2", "b", 2), ("b", 2, "x:1.2", "a", 1)])

    def test_variant_view_keeps_original_example_index_and_guide_order(self):
        urls = ["https://example.org/2", "https://example.org/1"]
        data = {"ruleID": "grammar.ja.fixture", "exampleSentences": [
            {"sentence": "A"}, {"sentence": "B", "illustratedVariant": {"form": "B", "guideURLs": urls}},
        ]}
        build_db.create_database([("ja", "A", 2, data)])
        with closing(sqlite3.connect(self.database)) as connection:
            self.assertEqual(connection.execute(
                "SELECT ruleID, variant, exampleIndex, form, guideURLs FROM grammar_example_variants"
            ).fetchall(), [("grammar.ja.fixture", 2, 1, "B", json.dumps(urls, separators=(",", ":")))])

    def test_untranslated_examples_remain_visible_without_a_translation_row(self):
        data = {"ruleID": "grammar.ja.fixture", "exampleSentences": [
            {"sentence": "A", "provenance": {"provider": "fixture"}},
            {"sentence": "B", "translations": {"en": "C"}},
        ]}
        build_db.create_database([("ja", "A", 1, data)])
        with closing(sqlite3.connect(self.database)) as connection:
            self.assertEqual(connection.execute(
                "SELECT sentence, provider, translationOrigin FROM grammar_examples ORDER BY exampleIndex"
            ).fetchall(), [("A", "fixture", None), ("B", None, None)])
            self.assertEqual(connection.execute(
                "SELECT exampleIndex, translation FROM grammar_example_translations"
            ).fetchall(), [(1, "C")])

    def test_translation_view_exposes_credit_link_and_provider_license(self):
        data = {"ruleID": "grammar.ja.fixture", "exampleSentences": [{
            "sentence": "A", "translations": {"en": "B"}, "sourceUrl": "https://example.org/credits",
            "provenance": {"provider": "fixture", "license": {"id": "fixture-id", "url": "https://example.org/license"}},
        }]}
        build_db.create_database([("ja", "A", 1, data)])
        with closing(sqlite3.connect(self.database)) as connection:
            self.assertEqual(connection.execute(
                "SELECT sourceUrl, provider, licenseID, licenseURL FROM grammar_example_translations"
            ).fetchall(), [("https://example.org/credits", "fixture", "fixture-id", "https://example.org/license")])

    def test_multilingual_views_keep_one_grammar_identity_and_separate_actual_locales(self):
        data = {"ruleID": "grammar.ja.synthetic", "ruleVersion": 4,
            "info": {"en": {"Meaning": "Synthetic English explanation"}, "zh-Hant": {"Meaning": "合成說明"}, "ar": {"Meaning": "شرح تجريبي"}},
            "exampleSentences": [{
                "sentence": "猫が来る。",
                "translations": {"en": "Synthetic example", "pt-BR": "Exemplo sintético"},
                "illustratedVariant": {"form": "猫がくる", "guideURLs": ["https://example.org/a"]},
            }],
            "referenceBindings": [{"ruleVersion": 4, "readerLanguage": "zh-Hant", "references": ["wiktionary:synthetic"]}]}
        build_db.create_database([("ja", "猫", 1, data)])
        with closing(sqlite3.connect(self.database)) as connection:
            self.assertEqual(connection.execute("SELECT count(*) FROM grammar").fetchone(), (1,))
            rows = connection.execute("SELECT contentLocale, sections FROM grammar_explanations WHERE ruleID = ? ORDER BY contentLocale", ("grammar.ja.synthetic",)).fetchall()
            self.assertEqual({locale: json.loads(sections) for locale, sections in rows}, data["info"])
            self.assertEqual(connection.execute("SELECT contentLocale, translation FROM grammar_example_translations ORDER BY contentLocale").fetchall(), [("en", "Synthetic example"), ("pt-BR", "Exemplo sintético")])
            self.assertEqual(connection.execute("SELECT ruleVersion FROM grammar_examples").fetchall(), [(4,)])
            self.assertEqual(connection.execute("SELECT DISTINCT ruleVersion FROM grammar_example_translations").fetchall(), [(4,)])
            self.assertEqual(connection.execute("SELECT ruleVersion, form FROM grammar_example_variants").fetchall(), [(4, "猫がくる")])
            self.assertEqual(connection.execute("SELECT explanationLocale, referenceID FROM grammar_reference_bindings").fetchall(), [("zh-Hant", "wiktionary:synthetic")])
            ref_plan = connection.execute(
                "EXPLAIN QUERY PLAN SELECT ruleID FROM grammar_reference_bindings WHERE referenceID = ?",
                ("wiktionary:synthetic",),
            ).fetchall()
            self.assertTrue(any("SEARCH grammar_reference_bindings USING PRIMARY KEY" in row[3] for row in ref_plan))

    def test_snapshot_publishes_readable_compact_delete_journal_and_indexes_incoming_relationships(self):
        link = {
            "originReferenceID": "takoboto:1", "originRuleID": "grammar.ja.origin", "originRuleVersion": 1,
            "targetReferenceID": "takoboto:2", "targetRuleID": "grammar.ja.target", "targetRuleVersion": 2,
            "position": 0, "sourceID": "takoboto", "sourceName": "JGram via Takoboto",
            "attribution": "JGram contributors", "licenseID": "CC-BY-SA-2.0",
            "licenseURL": "https://creativecommons.org/licenses/by-sa/2.0/",
            "sourceURL": "https://takoboto.jp/bunpo/2/",
            "attributionURL": "https://example.org/ATTRIBUTION.md",
            "archiveTag": "v0.2.0", "archiveCommit": "a" * 40,
            "archiveSHA256": "b" * 64, "archiveURL": "https://example.org/grammar.sqlite",
        }
        build_db.create_database(
            [("ja", "猫", 1, {"ruleID": "grammar.ja.origin", "ruleVersion": 1})],
            relationships=[link],
        )
        self.assertEqual(stat.S_IMODE(os.stat(self.database).st_mode), 0o644)
        header = self.database.read_bytes()[:100]
        self.assertEqual(header[:16], b"SQLite format 3\0")
        self.assertEqual(header[18:20], b"\x01\x01")
        with sqlite3.connect(self.database) as connection:
            raw_data = connection.execute("SELECT data FROM grammar").fetchone()[0]
            self.assertEqual(raw_data, '{"ruleID":"grammar.ja.origin","ruleVersion":1}')
            plan = connection.execute(
                "EXPLAIN QUERY PLAN SELECT originRuleID FROM grammar_relationships WHERE targetRuleID = ?",
                ("grammar.ja.target",),
            ).fetchall()
            self.assertTrue(any("grammar_relationships_target_rule" in row[3] for row in plan))

    def test_embeds_companion_tables_in_single_database(self):
        rows = [
            ("ja", "〜に足る", 1, {"ruleID": "grammar.ja.nitaru", "ruleVersion": 8}),
        ]
        build_db.create_database(rows)
        with closing(sqlite3.connect(self.database)) as connection:
            tables = {r[0] for r in connection.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            self.assertTrue(
                {"grammar", "companion_metadata", "display_metadata", "companion_blobs"}.issubset(tables)
            )
            meta = dict(connection.execute("SELECT key, value FROM companion_metadata").fetchall())
            self.assertEqual(meta["schemaVersion"], "2")
            self.assertEqual(meta["rowCount"], "1")
            title, rv = connection.execute(
                "SELECT displayTitle, ruleVersion FROM display_metadata WHERE ruleID = ?",
                ("grammar.ja.nitaru",),
            ).fetchone()
            self.assertEqual((title, rv), ("〜に足る", 8))
            blobs = {r[0] for r in connection.execute("SELECT key FROM companion_blobs").fetchall()}
            self.assertEqual(blobs, {"searchIndex", "jmdictMatcher"})


class DistributionCopyTests(unittest.TestCase):
    def setUp(self):
        self.work = Path(tempfile.mkdtemp(prefix="manabi-distribution-copy-")).resolve()
        self.output = self.work / "dist"
        self.output.mkdir()
        self.source = self.work / "source.zip"
        self.target = self.output / "asset.zip"
        self.source.write_bytes(b"new complete asset")
        self.target.write_bytes(b"old complete asset")

    def tearDown(self):
        shutil.rmtree(self.work)

    def test_atomic_copy_publishes_complete_bytes(self):
        build_db.copy_file_atomically(self.source, self.target)
        self.assertEqual(self.target.read_bytes(), self.source.read_bytes())
        self.assertEqual(list(self.output.glob(".distribution-*")), [])

    def test_interrupted_copy_preserves_previous_asset(self):
        original = self.target.read_bytes()

        def interrupted(source, staged):
            Path(staged).write_bytes(b"partial")
            raise OSError("copy interrupted")

        with patch.object(build_db.shutil, "copy2", side_effect=interrupted), self.assertRaises(OSError):
            build_db.copy_file_atomically(self.source, self.target)
        self.assertEqual(self.target.read_bytes(), original)
        self.assertEqual(list(self.output.glob(".distribution-*")), [])

    def test_symlink_target_is_rejected_without_touching_link_target(self):
        unrelated = self.work / "unrelated.zip"
        unrelated.write_bytes(b"preserve")
        self.target.unlink()
        self.target.symlink_to(unrelated)
        with self.assertRaisesRegex(ValueError, "Unexpected distribution output target"):
            build_db.copy_file_atomically(self.source, self.target)
        self.assertEqual(unrelated.read_bytes(), b"preserve")


if __name__ == "__main__":
    unittest.main()
