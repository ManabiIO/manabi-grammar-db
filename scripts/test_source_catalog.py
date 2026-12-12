from contextlib import closing
import hashlib
import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from build_source_catalog import build_source_catalog, extract_graph_metadata, write_catalog
from pinned_takoboto import open_pinned_takoboto


class SourceCatalogTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.archive = self.root / "synthetic # archive.sqlite"
        self.registry_path = self.root / "references/registry.json"
        self.registry_path.parent.mkdir()
        grammar = self.root / "grammar-ja"
        grammar.mkdir()

        source = {
            "id": "takoboto", "name": "Test JGram source", "licenseID": "CC-BY-SA-2.0",
            "licenseURL": "https://creativecommons.org/licenses/by-sa/2.0/",
            "attribution": "Synthetic contributors", "modifications": "Fixture metadata",
            "release": {
                "tag": "v9.0.0", "commit": "a" * 40, "repository": "https://example.org/archive",
                "assets": dict.fromkeys((
                    "grammar.sqlite", "release-manifest.json", "ATTRIBUTION.md", "LICENSE",
                    "LICENSE-DATA.md", "PERMISSION.md",
                ), "0" * 64),
            },
        }
        self.registry = {"schemaVersion": 1, "sources": [source], "references": [], "bindings": []}
        for entry_id, headword, rule_id, version in (
            (20, "甲", "grammar.ja.one", 2),
            (40, "乙", "grammar.ja.two", 3),
        ):
            reference_id = f"takoboto:{entry_id}"
            self.registry["references"].append({
                "id": reference_id, "sourceID": "takoboto", "entryID": entry_id,
                "title": headword, "aliases": ["shared alias"], "targetLanguage": "ja", "contentLanguage": "en",
                "sourceURL": f"https://takoboto.jp/bunpo/{entry_id}/",
            })
            self.registry["bindings"].append({
                "ruleID": rule_id, "ruleVersion": version, "readerLanguage": "en", "references": [reference_id],
            })
            rule = {"ruleID": rule_id, "ruleVersion": version, "examples": [], "levelLabel": "N5"}
            (grammar / f"{headword}.yaml").write_text(json.dumps(rule), encoding="utf-8")
            (grammar / f"{headword}.en.md").write_text(
                f"# {headword}\n\n## Meaning\nPrivate fixture prose.\n", encoding="utf-8"
            )

        with closing(sqlite3.connect(self.archive)) as database, database:
            database.executescript("""
                CREATE TABLE entries (id INTEGER PRIMARY KEY, source_id TEXT, source_url TEXT, title TEXT,
                    jlpt_level INTEGER, meaning TEXT, meaning_example TEXT, credits_raw TEXT);
                CREATE TABLE metadata (key TEXT PRIMARY KEY, value TEXT);
                CREATE TABLE sources (id TEXT PRIMARY KEY, license_id TEXT, license_url TEXT);
                CREATE TABLE meaning_notes (entry_id INTEGER, position INTEGER, language TEXT, body_text TEXT, body_html TEXT);
                CREATE TABLE formations (entry_id INTEGER, position INTEGER, text TEXT);
                CREATE TABLE related_entries (entry_id INTEGER, position INTEGER, target_id INTEGER, label TEXT, source_url TEXT,
                    PRIMARY KEY (entry_id, position));
                CREATE TABLE examples (japanese TEXT);
                INSERT INTO entries VALUES
                    (40, 'takoboto', 'https://takoboto.jp/bunpo/40/', '乙', 3, 'Second', 'EXAMPLE', NULL),
                    (20, 'takoboto', 'https://takoboto.jp/bunpo/20/', '甲', NULL, '  unmodified English. ', 'EXAMPLE', 'Name & alias');
                INSERT INTO meaning_notes VALUES
                    (20, 2, 'ja', '第二', '<p>DO NOT INCLUDE HTML</p>'),
                    (20, 1, 'ja', '　第一', '<p>DO NOT INCLUDE HTML</p>'),
                    (20, 3, 'en', 'other note', '<p>DO NOT INCLUDE HTML</p>');
                INSERT INTO formations VALUES (20, 3, ' N + 甲 '), (20, 0, 'V + 甲');
                INSERT INTO related_entries VALUES
                    (20, 4, 40, '乙（別表記）', 'https://takoboto.jp/bunpo/40'),
                    (20, 0, 40, '乙', 'https://takoboto.jp/bunpo/40');
                INSERT INTO examples VALUES ('EXAMPLE');
            """)
            database.execute("INSERT INTO sources VALUES (?, ?, ?)", (source["id"], source["licenseID"], source["licenseURL"]))
            release = source["release"]
            manifest = {"release_tag": release["tag"], "source_commit": release["commit"],
                        "repository": release["repository"],
                        "data_license": {"id": source["licenseID"], "url": source["licenseURL"]}}
            database.executemany("INSERT INTO metadata VALUES (?, ?)", [
                ("release_tag", release["tag"]), ("source_commit", release["commit"]),
                ("build_manifest", json.dumps(manifest)),
            ])
            for name in ("ATTRIBUTION.md", "LICENSE", "LICENSE-DATA.md", "PERMISSION.md"):
                database.execute("INSERT INTO metadata VALUES (?, ?)", (name, name))
                release["assets"][name] = hashlib.sha256(name.encode()).hexdigest()
        self.repin()

    def save_registry(self):
        self.registry_path.write_text(json.dumps(self.registry, ensure_ascii=False), encoding="utf-8")

    def repin(self):
        self.pin = hashlib.sha256(self.archive.read_bytes()).hexdigest()
        self.registry["sources"][0]["release"]["assets"]["grammar.sqlite"] = self.pin
        self.save_registry()

    def test_catalog_preserves_selected_source_fields_and_directed_evidence(self):
        catalog = build_source_catalog(self.archive, self.root)
        self.assertEqual(catalog, build_source_catalog(self.archive, self.root))
        source = catalog["source"]
        self.assertEqual(source["release"]["assets"]["grammar.sqlite"], self.pin)
        self.assertEqual(source["licenseID"], "CC-BY-SA-2.0")
        self.assertEqual(source["attribution"], "Synthetic contributors")
        self.assertEqual(source["modifications"], self.registry["sources"][0]["modifications"])
        entry, target = catalog["entries"]
        self.assertEqual(entry, {
            "entryID": 20, "referenceID": "takoboto:20", "ruleID": "grammar.ja.one", "ruleVersion": 2,
            "title": "甲", "sourceURL": "https://takoboto.jp/bunpo/20/", "meaning": "  unmodified English. ",
            "meaningNotes": [
                {"position": 1, "language": "ja", "text": "　第一"},
                {"position": 2, "language": "ja", "text": "第二"},
            ],
            "formations": [{"position": 0, "text": "V + 甲"}, {"position": 3, "text": " N + 甲 "}],
            "sourceJLPTLevel": None, "credits": "Name & alias",
        })
        self.assertEqual(target["sourceJLPTLevel"], 3)
        self.assertIsNone(target["credits"])
        pair = {
            "originEntryID": 20, "targetEntryID": 40,
            "originReferenceID": "takoboto:20", "targetReferenceID": "takoboto:40",
            "originRuleID": "grammar.ja.one", "targetRuleID": "grammar.ja.two", "sourceURL": "https://takoboto.jp/bunpo/40",
        }
        self.assertEqual(catalog["relatedEntries"], [
            {**pair, "position": 0, "label": "乙"}, {**pair, "position": 4, "label": "乙（別表記）"},
        ])
        serialized = json.dumps(catalog, ensure_ascii=False)
        for omitted in ("EXAMPLE", "<p>", "Private fixture prose", "shared alias", "other note"):
            self.assertNotIn(omitted, serialized)

    def test_reviewed_sense_evidence_is_bound_to_the_rule_and_publisher_example(self):
        registry = json.loads((Path(__file__).resolve().parents[1] / "references/registry.json").read_text())
        source = next(s for s in registry["sources"] if s["id"] == "ninjal")
        sense = next(r for r in registry["references"] if r["sourceID"] == "ninjal")
        self.registry["sources"].append(source)
        self.registry["references"].append(sense)
        self.registry["bindings"][0]["references"].append(sense["id"])
        proof = {"senseReferenceID": sense["id"], "exampleID": 123, "examplePosition": 4,
                 "japaneseSHA256": hashlib.sha256(b"EXAMPLE").hexdigest()}
        self.registry["references"][0]["senseEvidence"] = [proof]
        with closing(sqlite3.connect(self.archive)) as database, database:
            database.executescript("""
                ALTER TABLE examples ADD COLUMN entry_id;
                ALTER TABLE examples ADD COLUMN source_id;
                ALTER TABLE examples ADD COLUMN position;
                UPDATE examples SET entry_id=20, source_id=123, position=4;
            """)
        self.repin()
        catalog = build_source_catalog(self.archive, self.root)
        self.assertEqual(catalog["entries"][0]["senseEvidence"], [proof])
        self.assertNotIn("EXAMPLE", json.dumps(catalog))
        for field, bad in (("exampleID", 124), ("examplePosition", 3), ("japaneseSHA256", "0" * 64)):
            original = proof[field]
            proof[field] = bad
            self.save_registry()
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "example evidence mismatch"):
                build_source_catalog(self.archive, self.root)
            proof[field] = original
        self.registry["bindings"][0]["references"].remove(sense["id"])
        self.registry["bindings"][1]["references"].append(sense["id"])
        self.save_registry()
        with self.assertRaisesRegex(ValueError, "same rule"):
            build_source_catalog(self.archive, self.root)

    def test_graph_metadata_contains_only_the_pin_and_positioned_links(self):
        self.assertEqual(extract_graph_metadata(self.archive, self.root), {
            "schemaVersion": 1, "archiveSHA256": self.pin,
            "relatedEntries": [
                {"originEntryID": 20, "targetEntryID": 40, "position": 0},
                {"originEntryID": 20, "targetEntryID": 40, "position": 4},
            ],
        })

    def test_embedded_notices_and_manifest_must_agree_with_release(self):
        with closing(sqlite3.connect(self.archive)) as database, database:
            database.execute("UPDATE metadata SET value='changed' WHERE key='ATTRIBUTION.md'")
        self.repin()
        with self.assertRaisesRegex(ValueError, "notice"):
            build_source_catalog(self.archive, self.root)
        with closing(sqlite3.connect(self.archive)) as database, database:
            database.execute("UPDATE metadata SET value='{}' WHERE key='build_manifest'")
        self.repin()
        with self.assertRaisesRegex(ValueError, "release_tag"):
            build_source_catalog(self.archive, self.root)

    def test_archive_is_immutable_and_changed_bytes_fail_the_pin(self):
        with open_pinned_takoboto(self.archive, self.pin) as database:
            with self.assertRaisesRegex(sqlite3.OperationalError, "readonly"):
                database.execute("UPDATE entries SET meaning = 'changed'")
        with self.archive.open("ab") as file:
            file.write(b"tampered")
        for build in (build_source_catalog, extract_graph_metadata):
            with self.subTest(build=build.__name__), self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
                build(self.archive, self.root)

    def test_missing_relationship_targets_are_errors_even_in_a_pinned_fixture(self):
        with closing(sqlite3.connect(self.archive)) as database, database:
            database.execute("UPDATE related_entries SET target_id = 50 WHERE position = 4")
        self.repin()
        for build in (build_source_catalog, extract_graph_metadata):
            with self.subTest(build=build.__name__), self.assertRaisesRegex(ValueError, "Dangling Takoboto relationship"):
                build(self.archive, self.root)

    def test_archive_entry_coverage_requires_registry_reference_and_current_binding(self):
        binding = self.registry["bindings"].pop()
        self.save_registry()
        with self.assertRaisesRegex(ValueError, "need current rule bindings: takoboto:40"):
            build_source_catalog(self.archive, self.root)

        self.registry["bindings"].append({**binding, "ruleVersion": 2})
        self.save_registry()
        with self.assertRaisesRegex(ValueError, "Stale or missing rule reference binding"):
            build_source_catalog(self.archive, self.root)

        self.registry["bindings"].pop()
        self.registry["references"].pop()
        self.save_registry()
        with self.assertRaisesRegex(ValueError, "archive entry 40 has no exact registry reference"):
            build_source_catalog(self.archive, self.root)

    def test_registry_title_cannot_match_an_alias_instead_of_exact_identity(self):
        self.registry["references"][0]["title"] = "shared alias"
        self.save_registry()
        with self.assertRaisesRegex(ValueError, "identity disagrees with archive entry 20"):
            build_source_catalog(self.archive, self.root)

    def test_publish_new_path_only_and_does_not_follow_symlinks(self):
        catalog = build_source_catalog(self.archive, self.root)
        output = self.root / "dist/grammar-sources.json"
        write_catalog(output, catalog)
        saved = output.read_text(encoding="utf-8")
        self.assertIn("甲", saved)
        self.assertEqual(json.loads(saved), catalog)
        redirect = output.with_name("redirect.json")
        redirect.symlink_to(output)
        directory_redirect = self.root / "dist-redirect"
        directory_redirect.symlink_to(output.parent, target_is_directory=True)
        with self.assertRaises(ValueError):
            write_catalog(directory_redirect / "other.json", {})
        for existing in (output, redirect):
            with self.subTest(existing=existing), self.assertRaises(FileExistsError):
                write_catalog(existing, {})
        self.assertEqual(output.read_text(encoding="utf-8"), saved)


if __name__ == "__main__":
    unittest.main()
