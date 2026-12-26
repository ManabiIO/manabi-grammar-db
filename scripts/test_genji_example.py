"""Tests for the Genji revision selector and its immutable cache."""

import hashlib
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import genji_example as adapter


class GenjiExampleTests(unittest.TestCase):
    def setUp(self):
        scratch = self.enterContext(TemporaryDirectory())
        self.root = Path(scratch).resolve(strict=True)
        # Synthetic text exercises byte and range checks without storing the quotation.
        text = "preface[reviewed sample]suffix"
        quote = "[reviewed sample]"
        self.enterContext(patch.multiple(
            adapter, WIKITEXT_SHA256=hashlib.sha256(text.encode()).hexdigest(),
            START=text.index(quote), END=text.index(quote) + len(quote),
            SENTENCE_SHA256=hashlib.sha256(quote.encode()).hexdigest(),
        ))
        self.revision = {
            "query": {"pages": [{
                "pageid": adapter.PAGE_ID, "ns": 250, "title": adapter.TITLE,
                "revisions": [{
                    "revid": adapter.REVISION_ID, "timestamp": adapter.REVISION_TIMESTAMP,
                    "user": adapter.TRANSCRIBER, "slots": {"main": {
                        "contentmodel": "proofread-page", "contentformat": "text/x-wiki",
                        "content": text,
                    }},
                }],
            }]},
        }

    def test_online_then_offline(self):
        cache = self.root / "cache"
        raw = json.dumps(self.revision).encode()
        with patch.object(adapter, "_download", return_value=raw) as download:
            example = adapter.select(cache, offline=False)
            download.assert_called_once_with()
        self.assertEqual(example["sentence"], "[reviewed sample]")
        self.assertTrue(example["sourceUrl"].endswith("oldid=152341#:~:text=reviewed%20sample"))
        self.assertEqual(example["provenance"]["transcription"]["revisionID"], 152341)
        self.assertEqual(example["provenance"]["scan"]["printedPage"], 78)
        self.assertEqual((cache / adapter.CACHE_NAME).read_bytes(), raw)
        with patch.object(adapter, "_download", side_effect=AssertionError("network used")):
            self.assertEqual(adapter.select(cache, offline=True), example)

    def test_offline_miss_does_not_create_cache(self):
        cache = self.root / "missing"
        with patch.object(adapter, "_download", side_effect=AssertionError("network used")):
            with self.assertRaisesRegex(FileNotFoundError, "Missing offline Genji revision"):
                adapter.select(cache, offline=True)
        self.assertFalse(cache.exists())

    def test_changed_title_and_wikitext_are_rejected_without_refresh(self):
        path = self.root / adapter.CACHE_NAME
        for field in ("title", "content"):
            with self.subTest(field=field):
                revision = json.loads(json.dumps(self.revision))
                page = revision["query"]["pages"][0]
                holder = page if field == "title" else page["revisions"][0]["slots"]["main"]
                holder[field] += "!"
                raw = json.dumps(revision).encode()
                path.write_bytes(raw)
                with patch.object(adapter, "_download", side_effect=AssertionError("network used")):
                    with self.assertRaisesRegex(ValueError, "identity or wikitext hash mismatch"):
                        adapter.select(self.root, offline=False)
                self.assertEqual(path.read_bytes(), raw)

    def test_symlink_cache_file_is_rejected(self):
        target = self.root / "unrelated"
        target.write_bytes(b"unrelated")
        (self.root / adapter.CACHE_NAME).symlink_to(target)
        with self.assertRaises(OSError):
            adapter.select(self.root, offline=True)
        self.assertEqual(target.read_bytes(), b"unrelated")

    def test_symlink_cache_directory_is_rejected(self):
        target = self.root / "target"
        target.mkdir()
        symlink = self.root / "link"
        symlink.symlink_to(target)
        with self.assertRaisesRegex(ValueError, "directory must be a resolved path"):
            adapter.select(symlink, offline=False)
        self.assertEqual(list(target.iterdir()), [])
