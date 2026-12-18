import sqlite3
import unittest

from reader_jmdict_aliases import encode


class AliasTests(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect(":memory:")
        self.addCleanup(self.db.close)
        self.db.executescript("""
            CREATE TABLE lexicon_metadata(key, value);
            INSERT INTO lexicon_metadata VALUES ('schemaVersion','2'),('coverage','full-skeleton');
            CREATE TABLE jmdict_terms(expression, reading, jmdictID, isSearchAlias);
        """)
        self.db.execute("INSERT INTO lexicon_metadata VALUES('sourceSHA256', ?)", ("a" * 64,))

    def test_only_aliases_in_byte_and_id_order(self):
        self.db.executemany("INSERT INTO jmdict_terms VALUES(?,?,?,?)", [
            ("語", "ご", 7, 0), ("語", "", 9, 1), ("語", "", 2, 1), ("A", "", 3, 1)])
        self.assertEqual(encode(self.db), b"MBGRAMJ1\x03\0\0\0" + b"a" * 64
                         + b"\x01\0A\x03\0\0\0" + b"\x03\0" + "語".encode() + b"\x02\0\0\0"
                         + b"\x03\0" + "語".encode() + b"\x09\0\0\0")

    def test_rejects_bad_coverage_and_nonempty_alias_reading(self):
        self.db.execute("INSERT INTO jmdict_terms VALUES('語','ご',7,1)")
        with self.assertRaises(ValueError):
            encode(self.db)
        self.db.execute("DELETE FROM jmdict_terms")
        self.db.execute("UPDATE lexicon_metadata SET value='partial' WHERE key='coverage'")
        with self.assertRaises(ValueError):
            encode(self.db)
