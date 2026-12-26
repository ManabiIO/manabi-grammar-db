"""Unit tests for build_companion_db and validate_jmdict_mappings."""
from contextlib import closing
import argparse
import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from build_companion_db import (
    _clean_summary_preview,
    add_companion_arguments,
    load_companion_inputs,
    build_companion_database,
    clean_display_title,
    compress_json_blob,
    extract_sense_hint,
    merge_reference_catalog_and_details,
    merge_source_catalogs_into_lesson_sources,
    normalized_duplicate_key,
    parse_jlpt_level,
    populate_companion_tables,
)
from build_search_index import (
    JMDICT_MATCHER_MAGIC,
    MAGIC,
    build_binary_jmdict_matcher,
    build_binary_search_index,
    extract_exact_forms,
    fnv1a_64,
    fold_search_text,
)
from validate_jmdict_mappings import load_jmdict_metadata, validate_mappings


class CompanionDatabaseTests(unittest.TestCase):
    def test_clean_display_title_normalizes_legacy_jgram_headwords(self):
        self.assertEqual(clean_display_title("あまり　+　動詞(否定形)"), "あまり〜ない")
        self.assertEqual(clean_display_title("掛かる　２"), "掛かる")
        self.assertEqual(
            normalized_duplicate_key(clean_display_title("あまり　+　動詞(否定形)")),
            normalized_duplicate_key(clean_display_title("あまり〜（動詞）〜ない")),
        )
        self.assertEqual(
            normalized_duplicate_key(clean_display_title("stem + 出す")),
            normalized_duplicate_key(clean_display_title("~出す")),
        )
        self.assertEqual(clean_display_title("かい。"), "かい")
        self.assertEqual(clean_display_title("て形+しまう (て仕舞う・て終う・て了う)"), "てしまう")
        self.assertEqual(clean_display_title("stem + 出す"), "〜出す")
        self.assertEqual(clean_display_title("ほど-2"), "ほど")
        self.assertEqual(clean_display_title("~に基づいて"), "〜に基づいて")
        self.assertEqual(clean_display_title("(よ)うが, (よ)うと　ようが　ようと"), "(よ)うが / (よ)うと")
        self.assertEqual(clean_display_title("た形 積もりで"), "た積もりで")
        self.assertEqual(clean_display_title("〜ことに　「は」"), "〜ことに(は)")
        self.assertEqual(clean_display_title("わけには　いかない"), "わけにはいかない")
        self.assertEqual(clean_display_title("極まりない・　極まる"), "極まりない・極まる")
        self.assertEqual(clean_display_title("あまり〜（動詞）〜ない"), "あまり〜ない")
        self.assertEqual(clean_display_title("じゅう／ちゅう"), "じゅう / ちゅう")
        self.assertEqual(clean_display_title("た形ところで"), "たところで")
        self.assertEqual(_clean_summary_preview("Vm, despite;while, can`t ____ing"), "despite; while, can't …ing")
        self.assertEqual(_clean_summary_preview("Vte (Continuing states)"), "(Continuing states)")
        self.assertEqual(_clean_summary_preview("Vru, since;now that"), "since; now that")
        self.assertEqual(clean_display_title("かたがた(旁)"), "かたがた")
        self.assertEqual(clean_display_title("これ(此・是・之・惟)、それ(其), あれ(彼)"), "これ・それ・あれ")
        self.assertEqual(clean_display_title("不調法 or 無調法"), "不調法 / 無調法")
        self.assertEqual(clean_display_title("てしょうがない; てたまらない"), "てしょうがない / てたまらない")
        self.assertEqual(clean_display_title("〜（で）すら"), "〜(で)すら")
        self.assertEqual(clean_display_title("そばから, 傍から"), "そばから")
        self.assertEqual(clean_display_title("今ごろになって ~も"), "今ごろになって〜も")
        self.assertEqual(clean_display_title("ば～ほど"), "ば〜ほど")
        self.assertEqual(clean_display_title("くらいなら〜〜ほうがいい"), "くらいなら〜ほうがいい")
        self.assertEqual(clean_display_title("必ずしも・・・でない"), "必ずしも〜でない")
        self.assertEqual(parse_jlpt_level(1), 1)
        self.assertEqual(parse_jlpt_level("N3"), 3)
        self.assertEqual(parse_jlpt_level("n5"), 5)
        self.assertEqual(parse_jlpt_level("2"), 2)
        self.assertIsNone(parse_jlpt_level(True))
        self.assertIsNone(parse_jlpt_level(0))
        self.assertIsNone(parse_jlpt_level("N6"))
        # Interior 〜 distinguishes 〜つ〜つ from つつ
        self.assertNotEqual(normalized_duplicate_key("〜つ〜つ"), normalized_duplicate_key("つつ"))
        self.assertEqual(normalized_duplicate_key("〜たい"), normalized_duplicate_key("たい"))
        self.assertEqual(extract_sense_hint("grammar.ja.souda.appearance"), "appearance")
        self.assertEqual(extract_sense_hint("grammar.ja.kotoninaru.arrangement-outcome"), "arrangement outcome")
        self.assertIsNone(extract_sense_hint("grammar.ja.source.takoboto.1332"))

    def test_ninjal_categories_keep_unbound_senses_and_original_credit(self):
        rows = [("ja", "甲", 1, {"ruleID": "a", "ruleVersion": 1, "jmdictId": 2017560})]
        graph = {
            "schemaVersion": 1, "rules": {"a": {"ruleVersion": 1}}, "positions": {},
            "sources": {"ninjal": {"attribution": "test"}},
            "references": {
                "ninjal:1": {"sourceID": "ninjal", "category": "時｜期間", "title": "甲",
                             "bindings": [{"ruleID": "a", "ruleVersion": 1}]},
                "ninjal:2": {"sourceID": "ninjal", "category": "時｜期間", "title": "乙", "bindings": []},
            },
        }
        with closing(sqlite3.connect(":memory:")) as db:
            populate_companion_tables(db, rows=rows, graph=graph)
            records = db.execute("""
                SELECT referenceID, title, ruleID, ruleVersion, json_extract(sourceData, '$.attribution')
                FROM ninjal_sense_categories WHERE category = '時｜期間' ORDER BY referenceID
            """).fetchall()
            self.assertEqual(records, [("ninjal:1", "甲", "a", 1, "test"), ("ninjal:2", "乙", None, None, "test")])
            self.assertEqual(db.execute("SELECT count(*) FROM relationship_edges").fetchone(), (0,))

    def test_builds_indexed_companion_sqlite_with_sources_graph_and_editorial(self):
        rows = [
            ("ja", "〜たい", 1, {"ruleID": "grammar.ja.tai.1", "ruleVersion": 2, "jmdictId": 2017560}),
            ("ja", "たい", 1, {"ruleID": "grammar.ja.tai.2", "ruleVersion": 1, "jmdictId": 2017560}),
            ("ja", "〜に足る", 1, {
                "ruleID": "grammar.ja.nitaru",
                "ruleVersion": 3,
                "jmdictMappings": [{"ids": [2028990, 1404750], "form": "に + 足る"}],
            }),
        ]
        lesson_sources = {
            "schemaVersion": 1,
            "registrySHA256": "a" * 64,
            "sources": {
                "takoboto": {
                    "id": "takoboto",
                    "name": "JGram via Takoboto",
                    "licenseID": "CC-BY-SA-2.0",
                    "licenseURL": "https://creativecommons.org/licenses/by-sa/2.0/",
                    "attribution": "JGram contributors",
                },
            },
            "entries": {
                "takoboto:1538": {
                    "sourceID": "takoboto",
                    "contentLanguage": "en",
                    "title": "〜たい",
                    "sourceJLPTLevel": 5,
                    "english": "want to",
                },
            },
            "lessons": {
                "grammar.ja.tai.1": {"ruleVersion": 2, "readerLanguage": "en", "references": ["takoboto:1538"]},
            },
        }
        graph = {
            "sources": {
                "ninjal": {
                    "id": "ninjal",
                    "name": "NINJAL",
                    "licenseID": "CC-BY-4.0",
                    "licenseURL": "https://creativecommons.org/licenses/by/4.0/",
                    "attribution": "NINJAL",
                },
            },
            "references": {
                "takoboto:1538": {"bindings": [{"ruleID": "grammar.ja.tai.1", "ruleVersion": 2}]},
                "takoboto:757": {"bindings": [{"ruleID": "grammar.ja.tai.2", "ruleVersion": 1}]},
            },
            "positions": {
                "takoboto:1538|related|0": {
                    "originReferenceID": "takoboto:1538",
                    "targetReferenceIDs": ["takoboto:757"],
                    "kind": "related",
                    "position": 0,
                    "label": "たい",
                    "resolution": "direct",
                    "sourceID": "takoboto",
                },
            },
        }
        editorial = {
            "entries": {
                "grammar.ja.nitaru": {
                    "ruleVersion": 3,
                    "displayTitle": "〜に足る",
                    "summaryEN": "Worth doing or deserving of something.",
                    "formation": "Verb (dictionary) / Noun + に足る",
                    "register": "formal",
                    "jlptLevel": 1,
                    "frequencyRank": 420,
                    "analysisStatus": "active",
                },
            },
        }
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "companion.sqlite"
            counts = build_companion_database(
                out,
                rows=rows,
                registry_sha256="a" * 64,
                lesson_sources=lesson_sources,
                lesson_sources_sha256="b" * 64,
                graph=graph,
                graph_sha256="c" * 64,
                editorial=editorial,
            )
            self.assertEqual(counts["displayMetadata"], 3)
            self.assertEqual(counts["lessonSourcePlacements"], 1)
            self.assertEqual(counts["relationshipEdges"], 1)
            self.assertEqual(counts["editorialEntries"], 1)

            with closing(sqlite3.connect(out)) as conn:
                tai_meta = conn.execute(
                    "SELECT displayTitle, duplicateCluster, sourceJLPTLevel, summaryPreview, hasSingleJmdict, hasComboJmdict "
                    "FROM display_metadata WHERE ruleID = 'grammar.ja.tai.1'"
                ).fetchone()
                # Fixture-only metadata cannot establish the actual source binding.
                self.assertEqual(tai_meta, ("〜たい", "たい", None, "want to", 1, 0))
                blob = conn.execute("SELECT data FROM companion_blobs WHERE key = 'searchIndex'").fetchone()[0]
                self.assertTrue(blob.startswith(b"MBGFTS01"))
                jm_blob = conn.execute("SELECT data FROM companion_blobs WHERE key = 'jmdictMatcher'").fetchone()[0]
                self.assertTrue(jm_blob.startswith(b"MBGJMD01"))
                self.assertEqual(counts["jmdictMatcher"]["mappingCount"], 3)
                self.assertGreater(counts["searchIndex"]["tokenCount"], 5)
                self.assertGreater(counts["searchIndex"]["postingCount"], 5)
                nitaru_meta = conn.execute(
                    "SELECT hasSingleJmdict, hasComboJmdict FROM display_metadata WHERE ruleID = 'grammar.ja.nitaru'"
                ).fetchone()
                self.assertEqual(nitaru_meta, (0, 1))
                edge = conn.execute(
                    "SELECT originRuleID, targetRuleID, kind, label FROM relationship_edges"
                ).fetchone()
                self.assertEqual(edge, ("grammar.ja.tai.1", "grammar.ja.tai.2", "related", "たい"))
                self.assertEqual(counts["lessonSources"], 2)

    def test_combined_graph_keeps_credits_and_unbound_endpoints(self):
        rows = [("ja", "甲", 1, {"ruleID": "a", "ruleVersion": 2})]
        lessons = {"schemaVersion": 1, "sources": {"s": {"modifications": "excerpts"}},
                   "entries": {"s:1": {"sourceID": "s"}},
                   "lessons": {"a": {"ruleVersion": 2, "references": ["s:1"]}}}
        graph = {
            "schemaVersion": 1, "rules": {"a": {"ruleVersion": 2}},
            "sources": {"s": {"modifications": "comparisons"}},
            "references": {
                "s:1": {"sourceID": "s", "bindings": [{"ruleID": "a", "ruleVersion": 2}]},
                "s:2": {"sourceID": "s", "bindings": [], "sourceURL": "https://example.org/2"},
            },
            "positions": {"s:1/related/0": {
                "sourceID": "s", "originReferenceID": "s:1", "targetReferenceIDs": ["s:2"],
                "kind": "related", "position": 0,
            }},
        }
        with closing(sqlite3.connect(":memory:")) as db:
            populate_companion_tables(db, rows=rows, lesson_sources=lessons, graph=graph)
            edge = db.execute("""
                SELECT e.positionKey, e.targetRuleID, r.data, s.data, l.data
                FROM relationship_edges e
                JOIN relationship_references r ON r.referenceID = e.targetReferenceID
                JOIN relationship_sources s ON s.sourceID = e.sourceID
                JOIN lesson_sources l ON l.sourceID = e.sourceID
            """).fetchone()
            self.assertEqual(edge[:2], ("s:1/related/0", None))
            self.assertEqual(json.loads(edge[2]), graph["references"]["s:2"])
            self.assertEqual(json.loads(edge[3]), graph["sources"]["s"])
            self.assertEqual(json.loads(edge[4]), lessons["sources"]["s"])

        for obj, field, value, error in (
            (lessons["lessons"]["a"], "ruleVersion", 1, "stale lesson"),
            (lessons["lessons"]["a"], "references", ["s:9"], "Unknown lesson reference"),
            (lessons["entries"]["s:1"], "sourceID", "other", "mismatched source"),
            (graph["rules"]["a"], "ruleVersion", 1, "stale graph rule"),
            (graph["references"]["s:1"]["bindings"][0], "ruleVersion", 1, "stale s:1"),
            (graph["positions"]["s:1/related/0"], "targetReferenceIDs", ["s:9"], "Unknown graph reference"),
        ):
            with self.subTest(field=field, error=error), closing(sqlite3.connect(":memory:")) as db:
                old = obj[field]
                obj[field] = value
                with self.assertRaisesRegex(ValueError, error):
                    populate_companion_tables(db, rows=rows, lesson_sources=lessons, graph=graph)
                obj[field] = old

    def test_validate_jmdict_mappings_detects_unknown_ids_and_counts_combos(self):
        rows = [
            ("ja", "A", 1, {"ruleID": "grammar.ja.a", "jmdictId": 100}),
            ("ja", "B", 1, {"ruleID": "grammar.ja.b", "jmdictMappings": [{"ids": [100, 200], "form": "a + b"}]}),
            ("ja", "C", 1, {"ruleID": "grammar.ja.c", "jmdictMappings": [{"ids": [999]}]}),
        ]
        report = validate_mappings(rows, valid_ids={100, 200})
        self.assertEqual(report["mappedPoints"], 3)
        self.assertEqual(report["singleIdPoints"], 2)
        self.assertEqual(report["comboOnlyPoints"], 1)
        self.assertEqual(len(report["errors"]), 1)
        self.assertIn("999", report["errors"][0])

    def test_validate_jmdict_mappings_flags_non_grammatical_homograph_warnings(self):
        rows = [
            ("ja", "がする", 1, {"ruleID": "grammar.ja.gasuru", "jmdictId": 1625180}),
        ]
        meta = {
            1625180: {"kanji": "臥する", "kana": ["がする"], "pos": {"vs-s"}, "glosses": "to lie down"},
            9999999: {"kanji": "", "kana": ["がする"], "pos": {"exp"}, "glosses": "to feel; to smell"},
        }
        by_kana = {"がする": [1625180, 9999999]}
        report = validate_mappings(rows, valid_ids={1625180, 9999999}, entry_metadata=meta, by_kana=by_kana)
        self.assertEqual(report["errors"], [])
        self.assertEqual(len(report["warnings"]), 1)
        self.assertEqual(report["warnings"][0]["jmdictId"], 1625180)
        self.assertEqual(report["warnings"][0]["grammaticalHomographs"], [9999999])

    def test_binary_search_index_format_folding_and_exact_forms(self):
        self.assertEqual(fold_search_text("Ｎ１　ニタル"), "n1 にたる")
        # Correlative frame ば〜ほど keeps its combined form without polluting bare ほど.
        self.assertEqual(extract_exact_forms("ば〜ほど"), {"ばほど"})
        self.assertEqual(extract_exact_forms("ありうる / ありえる"), {"ありうる", "ありえる"})

        docs = [
            {
                "ruleID": "grammar.ja.nitaru",
                "displayTitle": "〜に足る",
                "headword": "〜に足る",
                "alternativeForms": ["にたる"],
                "jmdictForms": ["に + 足る"],
                "summaryText": "Worth doing.",
                "exampleText": "He is trustworthy.",
                "jlptLevel": 1,
            },
        ]
        raw_blob, raw_stats = build_binary_search_index(docs, compress=False)
        comp_blob, comp_stats = build_binary_search_index(docs, compress=True)
        self.assertTrue(raw_blob.startswith(MAGIC))
        self.assertTrue(comp_blob.startswith(MAGIC))
        self.assertEqual(raw_stats["rawBytes"], comp_stats["rawBytes"])
        self.assertEqual(fnv1a_64(raw_blob[24:]), int.from_bytes(raw_blob[16:24], "little"))

    def test_merge_source_catalogs_populates_jlpt_and_sources_without_all_five_archives(self):
        merged = merge_source_catalogs_into_lesson_sources([{
            "schemaVersion": 1,
            "source": {"id": "takoboto", "name": "JGram", "licenseID": "CC-BY-SA-2.0"},
            "entries": [{
                "referenceID": "takoboto:1332",
                "ruleID": "grammar.ja.nitaru",
                "ruleVersion": 8,
                "title": "〜に足る",
                "sourceJLPTLevel": 1,
                "meaning": "worth doing",
            }],
        }])
        self.assertEqual(merged["lessons"]["grammar.ja.nitaru"]["references"], ["takoboto:1332"])
        self.assertEqual(merged["entries"]["takoboto:1332"]["sourceJLPTLevel"], 1)

    def test_standalone_catalog_does_not_relabel_shared_entries(self):
        first = {"referenceID": "s:1", "ruleID": "a", "ruleVersion": 3, "excerpt": "X"}
        second = dict(first, ruleID="b", ruleVersion=5)
        catalog = {"schemaVersion": 1, "source": {"id": "s"}, "entries": [first, second]}
        merged = merge_source_catalogs_into_lesson_sources([catalog])
        self.assertEqual(merged["entries"]["s:1"], {"sourceID": "s", "referenceID": "s:1", "excerpt": "X"})
        self.assertEqual({k: v["ruleVersion"] for k, v in merged["lessons"].items()}, {"a": 3, "b": 5})
        for changed in (first, dict(second, excerpt="Y"), dict(first, ruleVersion=4, referenceID="s:2")):
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                merge_source_catalogs_into_lesson_sources([dict(catalog, entries=[first, changed])])
        rows = [("ja", "甲", 1, {"ruleID": "a", "ruleVersion": 3, "referenceBindings": [
            {"readerLanguage": "en", "references": ["s:2"]},
        ]})]
        with closing(sqlite3.connect(":memory:")) as db, self.assertRaisesRegex(ValueError, "Unapproved"):
            populate_companion_tables(db, rows=rows, lesson_sources=merged)

    def test_binary_jmdict_matcher_format_and_checksum(self):
        records = [
            {"ruleID": "grammar.ja.nitaru", "ruleVersion": 8, "mappingIndex": 0, "ids": [2028990, 1404750], "form": "に + 足る"},
            {"ruleID": "grammar.ja.da", "ruleVersion": 2, "mappingIndex": 0, "ids": [2089020], "form": None},
        ]
        raw_blob, raw_stats = build_binary_jmdict_matcher(records, compress=False)
        comp_blob, comp_stats = build_binary_jmdict_matcher(records, compress=True)
        self.assertTrue(raw_blob.startswith(JMDICT_MATCHER_MAGIC))
        self.assertTrue(comp_blob.startswith(JMDICT_MATCHER_MAGIC))
        self.assertEqual(raw_stats["mappingCount"], 2)
        self.assertEqual(raw_stats["uniqueRuleCount"], 2)
        self.assertEqual(raw_stats["uniqueFormCount"], 1)
        self.assertEqual(raw_stats["rawBytes"], comp_stats["rawBytes"])
        self.assertEqual(fnv1a_64(raw_blob[24:]), int.from_bytes(raw_blob[16:24], "little"))

    def test_v2_details_cannot_cross_catalog_snapshots(self):
        catalog = {"schemaVersion": 2, "entries": [{"id": "s:1", "title": "甲"}]}
        encoded = json.dumps(catalog, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
        catalog["identity"] = hashlib.sha256(encoded).hexdigest()
        details = {"schemaVersion": 2, "catalogIdentity": catalog["identity"],
                   "entries": [{"id": "s:1", "level": 3}]}
        sources, _ = merge_reference_catalog_and_details(catalog, details)
        self.assertEqual(sources["entries"]["s:1"]["level"], 3)
        for changed in (dict(details, catalogIdentity="b" * 64), {"schemaVersion": 2},
                        dict(details, entries=[{"id": "s:2"}]), dict(details, entries=details["entries"] * 2)):
            with self.subTest(changed=changed), self.assertRaises(ValueError):
                merge_reference_catalog_and_details(catalog, changed)
        with self.assertRaisesRegex(ValueError, "identity"):
            merge_reference_catalog_and_details(dict(catalog, entries=[]), details)

    def test_rejects_stale_or_invalid_legacy_placements_before_merging(self):
        link = {"ruleID": "a", "ruleVersion": 3, "references": ["s:1"]}
        for changed in ({"ruleVersion": 2}, {"ruleVersion": True}, {"ruleVersion": "3"},
                        {"ruleVersion": None}, {"ruleID": "missing"}, {"readerLanguage": "ja"}):
            catalog = {"schemaVersion": 2, "ruleLinks": [link, dict(link, **changed)]}
            with self.subTest(changed=changed), self.assertRaisesRegex(ValueError, "reference-catalog"):
                merge_reference_catalog_and_details(catalog, row_versions={"a": 3})

    def test_portable_bundle_needs_registry_digest_and_exact_order(self):
        parser = argparse.ArgumentParser()
        add_companion_arguments(parser)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "bundle.json"
            path.write_text('{"schemaVersion":1}')
            with self.assertRaisesRegex(ValueError, "registrySHA256"):
                load_companion_inputs(parser.parse_args(["--lesson-sources", str(path)]), {})
        link = {"ruleVersion": 1, "readerLanguage": "en", "references": ["s:1", "s:2"]}
        rows = [("ja", "甲", 1, {"ruleID": "a", "referenceBindings": [link]})]
        bundle = {"schemaVersion": 1, "registrySHA256": "a" * 64,
                  "lessons": {"a": dict(link, references=["s:2", "s:1"])}}
        with closing(sqlite3.connect(":memory:")) as db, self.assertRaisesRegex(ValueError, "reordered"):
            populate_companion_tables(db, rows=rows, registry_sha256="a" * 64, lesson_sources=bundle)

    def test_graph_only_import_cannot_move_current_or_archived_references(self):
        rows = [("ja", name, 1, {"ruleID": name, "ruleVersion": 1, "referenceBindings": [
            {"readerLanguage": "en", "ruleVersion": 1, "references": [ref]},
        ]}) for name, ref in [("a", "takoboto:1"), ("b", "takoboto:2")]]
        graph = {"schemaVersion": 1, "sources": {"takoboto": {}, "jgram-wayback": {}},
                 "rules": {key: {"ruleVersion": 1} for key in ("a", "b")}, "positions": {}}
        for key in ["takoboto:1", "jgram-wayback:archive"]:
            graph["references"] = {key: {"sourceID": key.partition(":")[0], "sourceEntryID": 1,
                                         "bindings": [{"ruleID": "b", "ruleVersion": 1}]}}
            with self.subTest(key=key), closing(sqlite3.connect(":memory:")) as db:
                with self.assertRaisesRegex(ValueError, "disagree with approved"):
                    populate_companion_tables(db, rows=rows, graph=graph)
                graph["references"][key]["bindings"][0]["ruleID"] = "a"
                populate_companion_tables(db, rows=rows, graph=graph)

    def test_merge_reference_catalog_and_details_builds_sources_and_graph(self):
        catalog = {
            "schemaVersion": 2,
            "sources": [{"id": "takoboto", "name": "JGram", "licenseID": "CC-BY-SA-2.0"}],
            "entries": [
                {"id": "takoboto:55", "sourceID": "takoboto", "title": "おかげで", "excerpt": "thanks to", "contentLanguage": "en"},
                {"id": "takoboto:1583", "sourceID": "takoboto", "title": "せいで", "excerpt": "because of", "contentLanguage": "en"},
            ],
            "ruleLinks": [
                {"ruleID": "grammar.ja.okagede", "ruleVersion": 4, "readerLanguage": "en", "references": ["takoboto:55"]},
                {"ruleID": "grammar.ja.seide", "ruleVersion": 2, "readerLanguage": "en", "references": ["takoboto:1583"]},
            ],
        }
        details = {
            "schemaVersion": 2,
            "entries": [
                {
                    "id": "takoboto:55",
                    "level": 3,
                    "formations": ["Noun + の + おかげで"],
                    "related": [{"label": "せいで", "target_id": 1583, "source_url": "https://takoboto.jp/bunpo/1583"}],
                },
            ],
        }
        ls, graph = merge_reference_catalog_and_details(
            catalog,
            details,
            row_versions={"grammar.ja.okagede": 4, "grammar.ja.seide": 2},
        )
        self.assertEqual(ls["lessons"]["grammar.ja.okagede"]["ruleVersion"], 4)
        self.assertEqual(ls["entries"]["takoboto:55"]["level"], 3)
        self.assertEqual(ls["entries"]["takoboto:55"]["excerpt"], "thanks to")
        self.assertIsNotNone(graph)
        pos = graph["positions"]["takoboto:55#related#0"]
        self.assertEqual(pos["targetReferenceIDs"], ["takoboto:1583"])
        self.assertEqual(pos["resolution"], "resolved")

        # Verify compress_json_blob framing (0x01 deflate for compressible payloads, 0x00 raw for tiny payloads).
        big_blob = compress_json_blob({"text": "thanks to " * 50})
        self.assertEqual(big_blob[0], 1)
        tiny_blob = compress_json_blob({"a": 1})
        self.assertEqual(tiny_blob[0], 0)
        self.assertEqual(json.loads(tiny_blob[1:].decode("utf-8")), {"a": 1})

        # Verify omit_comments strips forum comments cleanly.
        det_with_comments = {
            "schemaVersion": 2,
            "entries": [{
                "id": "takoboto:55",
                "level": 3,
                "comments": [{"credit": "u1", "text": "forum chatter"}],
            }],
        }
        ls_no_comments, _ = merge_reference_catalog_and_details(catalog, det_with_comments, omit_comments=True)
        self.assertNotIn("comments", ls_no_comments["entries"]["takoboto:55"])

    def test_clean_summary_preview_truncates_on_word_boundary_without_unclosed_quote(self):
        long_text = (
            'even though ~ try / want to ~; although ~ be thinking of doing; '
            'A conjunctive phrase that indicates concession: '
            '"even though s.o. tries to do s.t., he/she cannot do it for some reason."'
        )
        preview = _clean_summary_preview(long_text, max_len=180)
        self.assertIsNotNone(preview)
        assert preview is not None
        self.assertLessEqual(len(preview), 180)
        self.assertTrue(preview.endswith("…"))
        self.assertEqual(preview.count('"') % 2, 0)
        self.assertNotIn("re…", preview)
        self.assertEqual(_clean_summary_preview("Vm、N slight tendency toward, seems like"), "slight tendency toward, seems like")
        self.assertEqual(_clean_summary_preview("Vte something has been purposely put into a state"), "something has been purposely put into a state")
        self.assertEqual(_clean_summary_preview("Vm na (positive command)"), "na (positive command)")

    def test_editorial_overlay_validation_fails_closed(self):
        rows = [("ja", "〜に足る", 1, {"ruleID": "grammar.ja.nitaru", "ruleVersion": 8, "jmdictMappings": [{"ids": [2028990, 1404750]}]})]
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "comp.sqlite"
            # Unknown ruleID
            with self.assertRaisesRegex(ValueError, "unknown ruleID"):
                build_companion_database(out, rows=rows, editorial={"schemaVersion": 1, "entries": {"grammar.ja.missing": {"ruleVersion": 1}}})
            # Stale ruleVersion
            with self.assertRaisesRegex(ValueError, "Stale editorial overlay ruleVersion"):
                build_companion_database(out, rows=rows, editorial={"schemaVersion": 1, "entries": {"grammar.ja.nitaru": {"ruleVersion": 7}}})
            # Invalid jlptLevel
            with self.assertRaisesRegex(ValueError, "Invalid editorial jlptLevel"):
                build_companion_database(out, rows=rows, editorial={"schemaVersion": 1, "entries": {"grammar.ja.nitaru": {"ruleVersion": 8, "jlptLevel": 6}}})
            # Invalid frequencyRank
            with self.assertRaisesRegex(ValueError, "Invalid editorial frequencyRank"):
                build_companion_database(out, rows=rows, editorial={"schemaVersion": 1, "entries": {"grammar.ja.nitaru": {"ruleVersion": 8, "frequencyRank": 0}}})
            # Valid editorial entry succeeds
            stats = build_companion_database(
                out,
                rows=rows,
                editorial={"schemaVersion": 1, "entries": {"grammar.ja.nitaru": {"ruleVersion": 8, "jlptLevel": "N2", "frequencyRank": 350, "summaryEN": "Worth doing."}}},
            )
            self.assertEqual(stats["editorialEntries"], 1)

    def test_load_jmdict_metadata_supports_json_homograph_checks(self):
        snapshot = {
            "words": [
                {
                    "id": "1001",
                    "kanji": [{"text": "犬"}],
                    "kana": [{"text": "いぬ"}],
                    "sense": [{"partOfSpeech": ["n"], "gloss": [{"text": "dog"}]}],
                },
                {
                    "id": "1002",
                    "kanji": [],
                    "kana": [{"text": "いぬ"}],
                    "sense": [{"partOfSpeech": ["prt"], "gloss": [{"text": "particle"}]}],
                },
            ]
        }
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "jmdict.json"
            path.write_text(json.dumps(snapshot), encoding="utf-8")
            valid_ids, meta, by_kana = load_jmdict_metadata(path)
        self.assertEqual(valid_ids, {1001, 1002})
        self.assertIsNotNone(meta)
        self.assertIsNotNone(by_kana)
        rows = [("ja", "いぬ", 1, {"ruleID": "grammar.ja.inu", "ruleVersion": 1, "jmdictId": 1001})]
        report = validate_mappings(rows, valid_ids, entry_metadata=meta, by_kana=by_kana)
        self.assertEqual(report["errors"], [])
        self.assertEqual(len(report["warnings"]), 1)
        self.assertEqual(report["warnings"][0]["grammaticalHomographs"], [1002])


if __name__ == "__main__":
    unittest.main()
