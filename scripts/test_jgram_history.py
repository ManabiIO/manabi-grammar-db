from contextlib import closing
import json
import sqlite3
import unittest

from build_jgram_history import current_index, historical_entries


class JGramHistoryTests(unittest.TestCase):
    def setUp(self):
        self.db = self.enterContext(closing(sqlite3.connect(":memory:")))
        self.db.executescript("""
            CREATE TABLE entries (id, romanized_label);
            INSERT INTO entries VALUES (10, 'one'), (20, 'two');
            CREATE TABLE archive_entries (key, source_id, label, title, category, source_url, archive_url,
                                          archive_timestamp, credits_raw);
            CREATE TABLE archive_notes (entry_key, position, body_text, credits_raw, body_html);
            CREATE TABLE archive_relationships (entry_key, position, target_label, label, annotation_text, credits_raw);
        """)
        self.a, self.b = "a" * 64, "b" * 64
        for key, number, label in [(self.a, 10, "one"), (self.b, 30, "group A")]:
            url = "http://jgram.org:80/pages/viewOne.php?tagE=" + label.replace(" ", "+")
            self.db.execute("INSERT INTO archive_entries VALUES (?,?,?,?,?,?,?,?,?)",
                            (key, number, label, label, "grammar", url,
                             "https://web.archive.org/web/20200101235959id_/" + url, "20200101235959", "entry credit"))
        self.db.executemany("INSERT INTO archive_relationships VALUES (?,?,?,?,?,?)", [
            (self.a, 2, "two", "second", "source annotation", "link credit"),
            (self.a, 1, "group A", "group", "group annotation", None),
            (self.a, 3, "unbound", "unknown", "unknown annotation", None),
        ])
        html = ('<a href="http://jgram.org/pages/viewOne.php?tagE=two">other label</a>'
                '<a href="http://outside.org/pages/viewOne.php?tagE=one">unrelated</a>')
        self.db.executemany("INSERT INTO archive_notes VALUES (?,?,?,?,?)", [
            (self.b, 0, "OMIT", "other", html * 2), (self.b, 2, " source text ", "note credit", "plain"),
        ])
        self.entries = {i: {"entryID": i, "ruleID": str(i), "ruleVersion": 3, "referenceID": f"takoboto:{i}"}
                        for i in [10, 20]}

    def project(self):
        return historical_entries(self.db, current_index(self.db, self.entries), {"group A": [2]})

    def test_keeps_exact_notes_and_separates_internal_links_from_explicit_relationships(self):
        group, one = self.project()
        self.assertIsNone(group["currentBinding"])
        self.assertEqual(one["currentBinding"], self.entries[10])
        self.assertEqual(group["notes"], [{"position": 2, "text": " source text ", "credits": "note credit"}])
        self.assertEqual([(l["notePosition"], l["position"], l["targetBinding"]) for l in group["noteLinks"]],
                         [(0, 0, self.entries[20]), (0, 1, self.entries[20])])
        self.assertNotIn("OMIT", json.dumps(group))
        self.assertNotIn("outside.org", json.dumps(group))
        archived, current, unresolved = one["relationships"]
        self.assertEqual(archived["targetCaptureKey"], self.b)
        self.assertIsNone(archived["targetBinding"])
        self.assertEqual(current["targetBinding"], self.entries[20])
        self.assertEqual(current["annotation"], "source annotation")
        self.assertEqual(current["credits"], "link credit")
        self.assertIsNone(unresolved["targetBinding"])
        self.assertIsNone(unresolved["targetCaptureKey"])

    def test_rejects_reassigned_or_ambiguous_labels(self):
        self.db.execute("UPDATE archive_entries SET source_id=99 WHERE label='one'")
        with self.assertRaisesRegex(ValueError, "disagrees"):
            self.project()
        self.db.execute("UPDATE entries SET romanized_label='one'")
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            self.project()

    def test_rejects_unrelated_replay_and_dropped_or_unsafe_notes(self):
        for statement in ["UPDATE archive_entries SET archive_url='https://example.org/'",
                          "DELETE FROM archive_notes", "UPDATE archive_notes SET body_text='<b>'",
                          "UPDATE archive_notes SET credits_raw=NULL",
                          "UPDATE archive_relationships SET position=1"]:
            with self.subTest(statement=statement):
                self.db.execute("SAVEPOINT original")
                self.db.execute(statement)
                with self.assertRaises(ValueError):
                    self.project()
                self.db.execute("ROLLBACK TO original")
                self.db.execute("RELEASE original")
