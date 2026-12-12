import hashlib
import unittest
from unittest.mock import patch

from audit_coverage import coverage
from content import validate_example_provenance
from local_translation import AI_PREFIX
import realpersonachat as chat


class DialogueTests(unittest.TestCase):
    def setUp(self):
        self.key = ("jsonl/ja/realpersonachat-ja/000000.jsonl", 1, "sent_" + "a" * 32)
        self.item = chat.example("00001:3:segment:0:1", "A", *self.key)
        self.rows = [("ja", "A", 1, {"ruleID": "fixture", "ruleVersion": 1,
                                     "info": {}, "exampleSentences": [self.item]})]
        self.row = {"id": self.key[2], "native_id": "3:segment:0:1", "text": "A",
                    "text_sha256": hashlib.sha256(b"A").hexdigest(),
                    "content_flags": [], "tags": [], "translations": []}
        self.doc = {
            "kind": "document", "source_id": chat.SOURCE, "snapshot_id": chat.SNAPSHOT, "native_id": "00001",
            "language": "ja", "authorship": "human", "language_origin": "original_japanese",
            "content_type": "dialogue", "tags": ["conversation"], "license": chat.LICENSE,
            "attribution": {"text": chat.CREDIT, "url": chat.PROJECT}, "url": chat.url("00001"),
            "revision": {"url": chat.url("00001"), "id": chat.REVISION}, "sentences": [self.row],
        }

    def test_admission_requires_a_unique_human_conversation_record(self):
        self.assertEqual(chat.admitted(self.doc, *self.key), self.item)
        for row, changes in [
            (self.doc, {"authorship": "model"}), (self.doc, {"language_origin": "unknown"}),
            (self.doc, {"content_type": "profile"}), (self.doc, {"license": {}}),
            (self.doc, {"sentences": [self.row, self.row]}), (self.row, {"content_flags": ["flag"]}),
            (self.row, {"text": "B"}), (self.row, {"tags": ["masked"]}),
        ]:
            with self.subTest(change=changes), patch.dict(row, changes), self.assertRaises(ValueError):
                chat.admitted(self.doc, *self.key)

    def test_credits_and_coverage_preserve_the_absence_of_a_translation(self):
        report, _ = coverage(self.rows, [])
        self.assertEqual(report["untranslatedPlacements"], 1)
        self.assertEqual(report["distinctSourcePairs"], 0)
        self.assertEqual(report["byTranslationOrigin"], {})
        self.assertIn("## Dialogue 00001", chat.credits(self.rows))
        self.assertIn(chat.url("00001"), chat.credits(self.rows))
        self.assertTrue(self.item["sourceUrl"].endswith("#dialogue-00001"))

    def test_ai_english_is_labeled_and_never_counted_as_a_source_pair(self):
        original = dict(self.item)
        self.item.update(translations={"en": AI_PREFIX + "B"}, translationOrigin="ai")
        validate_example_provenance(self.rows[0][-1], "ja", "fixture")
        with patch.object(chat, "select", return_value=[original]):
            self.assertEqual(chat.verify(self.rows, None), 1)
        summary, _ = coverage(self.rows, [])
        self.assertEqual(summary["byTranslationOrigin"], {"ai": 1})
        self.assertEqual(summary["distinctSourcePairs"], 0)
        self.assertEqual(summary["distinctAITranslatedOriginals"], 1)
        for changes in ({"translations": {"en": "B"}}, {"translations": {"en": AI_PREFIX}},
                        {"translationOrigin": "source-unknown"}, {"translationOrigin": "human"},
                        {"translationEvidence": "https://example.org"}):
            with patch.dict(self.item, changes), self.assertRaises(ValueError):
                validate_example_provenance(self.rows[0][-1], "ja", "fixture")

    def test_rejects_uncredited_wording_and_translation_claims(self):
        data = self.rows[0][-1]
        validate_example_provenance(data, "ja", "fixture")
        for changes in ({"translations": {"en": "B"}}, {"translationOrigin": "human"},
                        {"sentence": "B"}, {"sourceUrl": "https://example.org"}):
            with patch.dict(self.item, changes), self.assertRaises(ValueError):
                validate_example_provenance(data, "ja", "fixture")
        with patch.object(chat, "select", return_value=[chat.example("00002:3", "A", *self.key)]):
            with self.assertRaisesRegex(ValueError, "pinned Sentence DB"):
                chat.verify(self.rows, None)
