import copy
import io
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from content import validate_example_provenance, validate_source_content
from local_translation import AI_PREFIX
import wikipedia_examples as wiki


class WikipediaTests(unittest.TestCase):
    def setUp(self):
        self.occurrence = next(iter(wiki.EARLIER))
        self.archive = "corpus-0000.normalized.zip"
        self.item = wiki.example(self.archive, self.occurrence, "12", "A B", "123", "C")
        self.data = {"ruleID": "fixture", "targetLanguage": "ja", "info": {}, "examples": [],
                     "exampleSentences": [self.item]}
        self.rows = [("ja", "A", 1, self.data)]

    def test_join_only_accepts_unique_exact_record_ids(self):
        buf = io.BytesIO()
        with ZipFile(buf, "w") as archive:
            archive.writestr("sentences.jsonl", b'{"id":"a","next_id":"b"}\n{"id":"b"}\n')
            archive.writestr("works.jsonl", b'{"id":"a"}\n{"id":"a"}\n')
        with ZipFile(buf) as archive:
            self.assertEqual(wiki.records(archive, "sentences", {"b"}), {"b": {"id": "b"}})
            with self.assertRaisesRegex(ValueError, "Missing"):
                wiki.records(archive, "sentences", {"c"})
            with self.assertRaisesRegex(ValueError, "duplicate"):
                wiki.records(archive, "works", {"a"})

    def test_admission_checks_work_sentence_flags_and_license(self):
        p = self.item["provenance"]
        history = p["article"]["historyURL"]
        work = {"id": "work", "native_id": "12", "title": "A B", "source_id": "wikipedia-ja",
                "snapshot_id": wiki.SNAPSHOT, "language": "ja", "authorship": "unknown",
                "license": dict(wiki.LICENSE), "attribution": {"text": p["attribution"], "url": history},
                "revision": {"id": "123", "url": self.item["sourceUrl"], "history_url": history}}
        occurrence = {"id": self.occurrence, "work_id": "work", "sentence_id": "s", "tags": [], "content_flags": []}
        sentence = {"id": "s", "text": "C", "text_sha256": p["original"]["publishedTextSHA256"], "language": "ja"}
        self.assertEqual(wiki.admitted(self.archive, work, occurrence, sentence), self.item)
        for row, changes in [(work, {"authorship": "model"}), (work, {"license": {}}),
                             (work, {"attribution": {}}), (occurrence, {"work_id": "other"}),
                             (occurrence, {"content_flags": ["flag"]}), (sentence, {"text": "D"})]:
            with patch.dict(row, changes), self.assertRaises(ValueError):
                wiki.admitted(self.archive, work, occurrence, sentence)

    def test_requires_the_same_page_and_verbatim_earlier_wording(self):
        rev = {"revid": int(wiki.EARLIER[self.occurrence]), "timestamp": "2021-02-03T00:00:00Z",
               "slots": {"main": {"content": "ABC"}}}
        page = {"pageid": 12, "revisions": [rev]}
        wiki.check_history(self.item, page)
        for row, changes in [(page, {"pageid": 13}), (rev, {"revid": 1}),
                             (rev, {"timestamp": "2022-01-01T00:00:00Z"}),
                             (rev["slots"]["main"], {"content": "ABD"})]:
            with patch.dict(row, changes), self.assertRaises(ValueError):
                wiki.check_history(self.item, page)

    def test_credits_and_ai_wording_are_separate(self):
        original = copy.deepcopy(self.item)
        self.item.update(translationOrigin="ai", translations={"en": AI_PREFIX + "B"})
        validate_source_content(self.rows)
        with patch.object(wiki, "select", return_value=[original]):
            self.assertEqual(wiki.verify(self.rows, None), 1)
        with patch.object(wiki, "select", return_value=[]), self.assertRaises(ValueError):
            wiki.verify(self.rows, None)
        p = self.item["provenance"]
        for row, changes in [(self.item, {"sentence": "D"}), (self.item, {"translationOrigin": "human"}),
                             (self.item, {"translations": {"en": "B"}}), (p, {"attribution": "other"}),
                             (p["article"], {"historyURL": "https://example.org"}),
                             (p["article"], {"earlierRevisionURL": "https://example.org"})]:
            with patch.dict(row, changes), self.assertRaises(ValueError):
                validate_example_provenance(self.data, "ja", "fixture")
