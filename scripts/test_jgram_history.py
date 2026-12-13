from contextlib import closing
import json
import sqlite3
import unittest
from unittest.mock import patch

from build_jgram_history import current_index, historical_entries, resolve_gloss_destinations, resolve_reviewed_destinations


class JGramHistoryTests(unittest.TestCase):
    def setUp(self):
        self.db = self.enterContext(closing(sqlite3.connect(":memory:")))
        self.db.executescript("""
            CREATE TABLE entries (id, romanized_label);
            INSERT INTO entries VALUES (10, 'one'), (20, 'two');
            CREATE TABLE archive_entries (key, source_id, label, title, category, source_url, archive_url,
                                          archive_timestamp, credits_raw, record_json);
            CREATE TABLE archive_comments (entry_key, position, body_text, credits_raw, body_html);
            CREATE TABLE archive_notes (entry_key, position, body_text, credits_raw, body_html);
            CREATE TABLE archive_relationships (entry_key, position, target_label, label, annotation_text, credits_raw);
        """)
        self.a, self.b = "a" * 64, "b" * 64
        for key, number, label in [(self.a, 10, "one"), (self.b, 30, "group A")]:
            url = "http://jgram.org:80/pages/viewOne.php?tagE=" + label.replace(" ", "+")
            self.insert_capture(key, number, label, url)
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

    def insert_capture(self, key, number, label, url, **fields):
        stamp = "20150224235959" if "snapshot" in fields else "20200101235959"
        replay = f"https://web.archive.org/web/{stamp}id_/{url}"
        record = {"id": number, "source": "jgram-wayback", "label": label, "source_url": url,
                  "archive_url": replay, "archive_timestamp": stamp,
                  "license": {"id": "CC-BY-SA-2.0", "url": "https://creativecommons.org/licenses/by-sa/2.0/"},
                  **fields}
        self.db.execute("INSERT INTO archive_entries VALUES (?,?,?,?,?,?,?,?,?,?)",
                        (key, number, label, label, "grammar", url, replay, stamp, "entry credit", json.dumps(record)))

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

    def test_opt_in_discussion_extracts_credited_page_mentions_only(self):
        html = "".join(f'<a href="http://jgram.org/pages/viewOne.php?tagE={label}">OMIT</a>'
                       for label in ["one#456", "%01", "two", "group+A", "missing"])
        html += '<a href="https://example.org/">outside</a>'
        self.db.execute("INSERT INTO archive_comments VALUES (?,?,?,?,?)", (self.a, 9, "OMIT", "author", html))
        self.assertNotIn("commentLinks", self.project()[1])

        def project():
            return historical_entries(self.db, current_index(self.db, self.entries), {}, include_comment_links=True)

        group, one = project()
        self.assertEqual(one["samePageCommentLinkCount"], 1)
        self.assertEqual(one["omittedCommentLinkCount"], 1)
        self.assertEqual([(x["commentPosition"], x["position"], x["targetLabel"], x["credits"])
                          for x in one["commentLinks"]],
                         [(9, 2, "two", "author"), (9, 3, "group A", "author"), (9, 4, "missing", "author")])
        current, archived, unresolved = one["commentLinks"]
        self.assertEqual(archived["targetPageURL"], "http://jgram.org/pages/viewOne.php?tagE=group+A")
        self.assertEqual(current["targetBinding"], self.entries[20])
        self.assertEqual(archived["targetCaptureKey"], self.b)
        self.assertIsNone(unresolved["targetCaptureKey"])
        self.assertIsNone(unresolved["targetBinding"])
        self.assertEqual(group["commentLinks"], [])
        self.assertNotIn("OMIT", json.dumps(one))
        self.db.execute("UPDATE archive_comments SET credits_raw=' '")
        with self.assertRaisesRegex(ValueError, "credit"):
            project()
        self.db.execute("UPDATE archive_comments SET position=-1")
        with self.assertRaisesRegex(ValueError, "origin"):
            project()

    def test_short_labels_require_both_declarations_and_credited_pinned_fields(self):
        self.db.executescript("""
            ALTER TABLE entries ADD COLUMN meaning;
            ALTER TABLE entries ADD COLUMN meaning_example;
            ALTER TABLE entries ADD COLUMN credits_raw;
            ALTER TABLE entries ADD COLUMN source_url;
            UPDATE entries SET credits_raw='dc', source_url='https://takoboto.jp/bunpo/'||id||'/',
                               meaning='abc', meaning_example='abc';
        """)
        digest = "ba7816bf8f01cfea414140de5dae2223b00361a396177a9cb410ff61f20015ad"
        reviews = {10: ("one", "short", "credit", 20, "two", (
            ("entries.meaning_example", "dc", digest), ("entries.meaning", "dc", digest)))}
        current = current_index(self.db, self.entries)

        def captures():
            return [dict(collection=c, sourceEntryID=10, label="one", pageEntryPosition=0,
                         currentBinding=self.entries[10], relationships=[
                             dict(targetLabel="short", position=0, credits="credit",
                                  targetBinding=None, targetCaptureKey=None)])
                    for c in ("latest-indexed", "archivebot-2015-02")]

        self.enterContext(patch("build_jgram_history.GLOSS_REVIEWS", reviews))
        items = captures()
        resolve_gloss_destinations(self.db, items, current)
        for item in items:
            link, = item["relationships"]
            self.assertEqual(link["targetBinding"], self.entries[20])
            self.assertEqual(link["targetLabel"], "short")
            self.assertIsNone(link["targetCaptureKey"])
            self.assertEqual(link["targetBindingEvidence"]["evidence"][1]["sha256"], digest)
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            resolve_gloss_destinations(self.db, captures()[:1], current)
        for field, value in [("credits", "other"), ("targetLabel", "wrong"), ("targetCaptureKey", "other")]:
            items = captures()
            items[1]["relationships"][0][field] = value
            with self.assertRaisesRegex(ValueError, "mismatch"):
                resolve_gloss_destinations(self.db, items, current)
        for statement in ["UPDATE entries SET credits_raw='' WHERE id=20",
                          "UPDATE entries SET meaning_example='changed' WHERE id=10",
                          "UPDATE entries SET meaning='changed' WHERE id=20"]:
            self.db.execute("SAVEPOINT changed")
            self.db.execute(statement)
            with self.assertRaisesRegex(ValueError, "gloss"):
                resolve_gloss_destinations(self.db, captures(), current)
            self.db.execute("ROLLBACK TO changed")
            self.db.execute("RELEASE changed")

    def test_parallel_declarations_require_both_captures_and_a_matching_current_edge(self):
        self.db.executescript("""
            ALTER TABLE entries ADD COLUMN title;
            CREATE TABLE entry_forms (entry_id, text);
            INSERT INTO entry_forms VALUES (20, '乙');
            CREATE TABLE related_entries (entry_id, target_id, position);
            INSERT INTO related_entries VALUES (10, 20, 8);
        """)
        url = "http://jgram.org/pages/viewOne.php?tagE="
        self.insert_capture("c" * 64, 10, "one", url + "one&date=2015-2-24", snapshot="archivebot-2015-02")
        self.insert_capture("d" * 64, 20, "two", url + "two")
        self.db.execute("INSERT INTO archive_relationships SELECT ?,position,target_label,label,annotation_text,"
                        "credits_raw FROM archive_relationships WHERE entry_key=?", ("c" * 64, self.a))
        self.db.execute("UPDATE archive_relationships SET target_label='乙' WHERE entry_key=? AND position=2",
                        ("c" * 64,))
        reviews = {(10, 2): ("乙", "two", 20)}
        captures = self.project()
        resolve_reviewed_destinations(self.db, captures, reviews)
        backup = next(c for c in captures if c["captureKey"] == "c" * 64)
        link = backup["relationships"][1]
        self.assertEqual(link["targetLabel"], "乙")
        self.assertIsNone(link["targetCaptureKey"])
        self.assertEqual(link["targetBinding"], self.entries[20])
        proof = link["targetBindingEvidence"]
        self.assertEqual((proof["captureKey"], proof["position"], proof["currentPosition"]), (self.a, 2, 8))
        for statement in [
            "UPDATE archive_relationships SET credits_raw='changed' WHERE entry_key=? AND position=2",
            "UPDATE archive_relationships SET target_label='other' WHERE entry_key=? AND position=1",
            "UPDATE archive_relationships SET target_label='other' WHERE entry_key=? AND position=2",
            "DELETE FROM archive_relationships WHERE entry_key=? AND position=3",
            "DELETE FROM related_entries", "DELETE FROM entry_forms",
        ]:
            with self.subTest(statement=statement):
                self.db.execute("SAVEPOINT mismatch")
                self.db.execute(statement, (self.a,) if "?" in statement else ())
                with self.assertRaises(ValueError):
                    resolve_reviewed_destinations(self.db, self.project(), reviews)
                self.db.execute("ROLLBACK TO mismatch")
                self.db.execute("RELEASE mismatch")

    def test_backup_cannot_replace_latest_notes_or_redirect_links_to_another_collection(self):
        url = "http://jgram.org/pages/viewOne.php?tagE=group+A&date=2015-2-24"
        self.insert_capture("c" * 64, 30, "group A", url, snapshot="archivebot-2015-02",
                            source_sections_complete=False, omitted_sections=[{"section": "Tutorial"}])
        self.db.execute("INSERT INTO archive_notes VALUES (?,?,?,?,?)",
                        ("c" * 64, 2, "backup", "archived", "backup"))
        latest, backup, origin = self.project()
        self.assertEqual(backup["collection"], "archivebot-2015-02")
        self.assertFalse(backup["sourceSectionsComplete"])
        self.assertEqual(backup["omittedSections"], ["Tutorial"])
        self.assertEqual(backup["notes"], [])
        self.assertEqual(origin["relationships"][0]["targetCaptureKey"], latest["captureKey"])

    def test_unique_capture_uses_its_verified_binding_even_after_rename(self):
        self.db.execute("INSERT INTO entries VALUES (663, 'そう')")
        binding = dict(entryID=663, ruleID="hearsay", ruleVersion=8, referenceID="takoboto:663")
        self.entries[663] = binding
        key = "c" * 64
        self.insert_capture(key, 663, "sou-2", "http://jgram.org/pages/viewOne.php?tagE=sou-2",
                            observation_kind="earlier-indexed-revision")
        self.db.execute("UPDATE archive_entries SET title='そう' WHERE key=?", (key,))
        self.db.execute("INSERT INTO archive_relationships VALUES (?,?,?,?,?,?)",
                        (key, 0, "sou-2", "self", "annotation", "credit"))
        target = next(c for c in self.project() if c["captureKey"] == key)["relationships"][0]
        self.assertEqual(target["targetCaptureKey"], key)
        self.assertEqual(target["targetBinding"], binding)

    def rename_fixture(self):
        self.db.executescript("""
            ALTER TABLE entries ADD COLUMN title;
            ALTER TABLE entries ADD COLUMN meaning;
            ALTER TABLE archive_entries ADD COLUMN meaning;
            CREATE TABLE archive_examples (entry_key, source_id, japanese);
            CREATE TABLE examples (entry_id, source_id, japanese);
            UPDATE entries SET romanized_label='changed', title='one', meaning='first' WHERE id=10;
            UPDATE archive_entries SET meaning='first';
            UPDATE archive_relationships SET target_label='one' WHERE position=2;
        """)
        return {"reviewedAt": "2026-12-12", "captures": {
            self.a: {"entryID": 10, "currentLabel": "changed", "via": "title-and-meaning"}}}

    def with_renames(self, review):
        return historical_entries(self.db, current_index(self.db, self.entries), {}, renames=review)

    def test_only_reviewed_captures_and_their_incoming_links_gain_bindings(self):
        review = self.rename_fixture()
        self.assertIsNone(self.project()[1]["currentBinding"])
        group, one = self.with_renames(review)
        self.assertNotIn("bindingEvidence", group)
        self.assertEqual(one["bindingEvidence"], {"via": "title-and-meaning", "reviewedAt": "2026-12-12"})
        self.assertEqual(one["currentBinding"], self.entries[10])
        self.assertEqual(one["relationships"][1]["targetBinding"], self.entries[10])
        self.assertEqual(one["label"], "one")
        for field, value in [("title", "other"), ("meaning", "other")]:
            self.db.execute(f"UPDATE entries SET {field}=? WHERE id=10", (value,))
            with self.assertRaisesRegex(ValueError, "evidence mismatch"):
                self.with_renames(review)
            self.db.execute("UPDATE entries SET title='one', meaning='first' WHERE id=10")
        for value in ["", "　", "bad\ufffd"]:
            self.db.execute("UPDATE entries SET meaning=?", (value,))
            self.db.execute("UPDATE archive_entries SET meaning=?", (value,))
            with self.assertRaisesRegex(ValueError, "evidence mismatch"):
                self.with_renames(review)

    def test_rejects_stale_or_reassigned_rename_reviews(self):
        review = self.rename_fixture()
        record = review["captures"][self.a]
        for invalid in [dict(entryID=20), dict(currentLabel="two"), dict(currentLabel="missing"), dict(via="id")]:
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                self.with_renames(dict(review, captures={self.a: dict(record, **invalid)}))
        with self.assertRaisesRegex(ValueError, "Missing historical"):
            self.with_renames(dict(review, captures={"c" * 64: record}))
        self.db.execute("UPDATE entries SET romanized_label='one' WHERE id=10")
        with self.assertRaisesRegex(ValueError, "Unexpected historical"):
            self.with_renames(review)

    def test_shared_example_requires_one_matching_id_and_intact_text_in_both_entries(self):
        review = self.rename_fixture()
        review["captures"][self.a].update(via="shared-example", exampleID=7)
        self.db.execute("INSERT INTO archive_examples VALUES (?,7,'甲　乙')", (self.a,))
        self.db.execute("INSERT INTO examples VALUES (10,7,'甲乙')")
        one = self.with_renames(review)[1]
        self.assertEqual(one["bindingEvidence"]["exampleID"], 7)
        self.assertNotIn("甲", json.dumps(one, ensure_ascii=False))
        for sql in ["UPDATE examples SET source_id=8", "UPDATE examples SET entry_id=20",
                    "UPDATE examples SET japanese='乙甲'", "UPDATE archive_examples SET entry_key='other'",
                    "INSERT INTO examples SELECT * FROM examples",
                    "UPDATE examples SET japanese='�'; UPDATE archive_examples SET japanese='�'"]:
            with self.subTest(sql=sql):
                self.db.execute("SAVEPOINT original")
                for statement in sql.split(";"):
                    self.db.execute(statement)
                with self.assertRaisesRegex(ValueError, "evidence mismatch"):
                    self.with_renames(review)
                self.db.execute("ROLLBACK TO original")
                self.db.execute("RELEASE original")

    def test_shared_label_does_not_invent_a_destination(self):
        self.insert_capture("d" * 64, 40, "group A", "http://jgram.org/pages/viewOne.php?tagE=group+A",
                            page_entry_position=1)
        *_, origin = self.project()
        self.assertIsNone(origin["relationships"][0]["targetCaptureKey"])
        self.assertIsNone(origin["relationships"][0]["targetBinding"])

    def test_damaged_text_is_withheld_but_positions_and_intact_destinations_survive(self):
        html = "".join(f'<a href="http://jgram.org/pages/viewOne.php?tagE={label}">link</a>'
                       for label in ["two#123", "\x01", "one#\x01", "%01"])
        self.db.execute("UPDATE archive_notes SET body_html=? WHERE position=0", (html,))
        self.db.execute("UPDATE archive_relationships SET annotation_text=? WHERE position=1", ("bad\x01",))
        group, origin = self.project()
        self.assertEqual(group["omittedNoteLinkCount"], 2)
        self.assertEqual([(x["position"], x["targetLabel"]) for x in group["noteLinks"]], [(0, "two"), (2, "one")])
        self.assertIsNone(origin["relationships"][0]["annotation"])
        self.assertTrue(origin["relationships"][0]["annotationOmitted"])
        self.assertEqual(origin["relationships"][0]["targetCaptureKey"], self.b)

    def test_record_license_and_partial_capture_disclosures_are_required(self):
        for path, value in [("$.license.id", "CC0"), ("$.snapshot", "other"), ("$.source_sections_complete", 0)]:
            with self.subTest(path=path):
                self.db.execute("SAVEPOINT original")
                self.db.execute("UPDATE archive_entries SET record_json=json_set(record_json,?,?)", (path, value))
                with self.assertRaises(ValueError):
                    self.project()
                self.db.execute("ROLLBACK TO original")
                self.db.execute("RELEASE original")

    def test_rejects_reassigned_or_ambiguous_labels(self):
        self.db.execute("UPDATE archive_entries SET source_id=99, record_json=json_set(record_json,'$.id',99) WHERE label='one'")
        with self.assertRaisesRegex(ValueError, "disagrees"):
            self.project()
        self.db.execute("UPDATE entries SET romanized_label='one'")
        with self.assertRaisesRegex(ValueError, "ambiguous"):
            self.project()

    def test_rejects_unrelated_replay_and_dropped_or_unsafe_notes(self):
        for statement in ["UPDATE archive_entries SET archive_url='https://example.org/'",
                          "DELETE FROM archive_notes", "UPDATE archive_notes SET body_text='<b>'",
                          "UPDATE archive_notes SET credits_raw=NULL", "UPDATE archive_notes SET credits_raw=' '",
                          "UPDATE archive_notes SET credits_raw='bad�'",
                          "UPDATE archive_relationships SET position=1"]:
            with self.subTest(statement=statement):
                self.db.execute("SAVEPOINT original")
                self.db.execute(statement)
                with self.assertRaises(ValueError):
                    self.project()
                self.db.execute("ROLLBACK TO original")
                self.db.execute("RELEASE original")
