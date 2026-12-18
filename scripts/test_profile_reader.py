from contextlib import closing, redirect_stderr
import hashlib
import io
from pathlib import Path
import shutil
import sqlite3
import tempfile
import unittest
from unittest.mock import patch

from profile_reader import check_pair, main


class ReaderProfileTests(unittest.TestCase):
    def test_article_profile_arguments(self):
        base = ["profile_reader", "--swift-package", ".", "--companion", "companion.sqlite"]
        for args in [
            ["--tokens", "cases.json"],
            ["--documents-only"],
            ["--documents-only", "--catalog", "rules.mbcat", "--expect-fingerprint", "abc"],
        ]:
            with self.subTest(args=args), patch("sys.argv", base + args), redirect_stderr(io.StringIO()):
                with self.assertRaises(SystemExit) as exit_status:
                    main()
                self.assertEqual(exit_status.exception.code, 2)

    def test_pair_requires_same_registry_and_rule_versions(self):
        folder = Path(tempfile.mkdtemp(prefix="grammar-reader-profile-")).resolve()
        trash = Path.home() / ".Trash"
        self.assertEqual(trash.resolve(), trash)
        trash.mkdir(exist_ok=True)
        self.addCleanup(shutil.move, str(folder), str(trash / folder.name))

        public = folder / "grammar #1.sqlite"
        companion = folder / "companion #1.sqlite"
        registry = folder / "registry.json"
        registry.write_bytes(b"{}")
        digest = hashlib.sha256(registry.read_bytes()).hexdigest()
        with closing(sqlite3.connect(public)) as db:
            db.executescript("""
                CREATE TABLE grammar (data, targetLanguage, headword, variant);
                INSERT INTO grammar VALUES ('{"ruleID":"test","ruleVersion":1}', 'ja', 'ほど', 1);
            """)
        with closing(sqlite3.connect(companion)) as db:
            db.executescript("""
                CREATE TABLE companion_metadata (key, value);
                CREATE TABLE display_metadata (ruleID, ruleVersion, targetLanguage, headword, variant);
                INSERT INTO display_metadata VALUES ('test', 1, 'ja', 'ほど', 1);
            """)
            db.execute("INSERT INTO companion_metadata VALUES ('registrySHA256', ?)", (digest,))
            db.commit()

        self.assertEqual(check_pair(public, companion, registry), digest)
        registry.write_bytes(b"[]")
        with self.assertRaisesRegex(ValueError, "digest"):
            check_pair(public, companion, registry)
        registry.write_bytes(b"{}")
        with closing(sqlite3.connect(companion)) as db:
            db.execute("UPDATE display_metadata SET ruleVersion = 2")
            db.commit()
        with self.assertRaisesRegex(ValueError, "versions"):
            check_pair(public, companion, registry)
