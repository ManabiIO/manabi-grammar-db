import copy
import io
import json
import unittest
from unittest.mock import patch
from zipfile import ZipFile

from content import YAML_SCHEMA, validate, validate_example_provenance, validate_source_content
from local_translation import AI_PREFIX
import wikipedia_examples as wiki


class WikipediaTests(unittest.TestCase):
    def setUp(self):
        self.occurrence = next(key for key, pin in wiki.REVIEWED.items() if pin[0] == wiki.FURTHER)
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
        rev = {"revid": int(wiki.REVIEWED[self.occurrence][1]), "timestamp": "2021-02-03T00:00:00Z",
               "slots": {"main": {"content": "ABC"}}}
        page = {"pageid": 12, "revisions": [rev]}
        wiki.check_history(self.item, page)
        for row, changes in [(page, {"pageid": 13}), (rev, {"revid": 1}),
                             (rev, {"timestamp": "2022-01-01T00:00:00Z"}),
                             (rev["slots"]["main"], {"content": "ABD"})]:
            with patch.dict(row, changes), self.assertRaises(ValueError):
                wiki.check_history(self.item, page)
        for bad_page in ({}, {"pageid": 12, "missing": True}, {"pageid": 12, "revisions": []}):
            with self.assertRaisesRegex(ValueError, "missing"):
                wiki.check_history(self.item, bad_page)

    def test_online_history_check_caps_response_size_and_deduplicates_revisions(self):
        rev = {"revid": int(wiki.REVIEWED[self.occurrence][1]), "timestamp": "2021-02-03T00:00:00Z",
               "slots": {"main": {"content": "ABC"}}}
        body = f'{{"query":{{"pages":[{{"pageid":12,"revisions":[{{"revid":{rev["revid"]},"timestamp":"2021-02-03T00:00:00Z","slots":{{"main":{{"content":"ABC"}}}}}}]}}]}}}}'.encode()
        duplicate_rows = [("ja", "A", 1, {**self.data, "exampleSentences": [self.item, copy.deepcopy(self.item)]})]
        with patch.object(wiki, "select", return_value=[self.item, self.item]), \
             patch.object(wiki, "urlopen", side_effect=lambda *_, **__: io.BytesIO(body)) as fetch:
            self.assertEqual(wiki.verify(duplicate_rows, {wiki.FURTHER: None}, online=True), 2)
            self.assertEqual(fetch.call_count, 1)
        with patch.object(wiki, "urlopen", return_value=io.BytesIO(b"x" * (wiki.LIMIT + 1))):
            with self.assertRaisesRegex(ValueError, "Oversized"):
                wiki.fetch_history_page("123")

    def test_history_compares_displayed_links_and_preserves_punctuation(self):
        article = '[[ABC|AB]][[C]]<ref name="data" />。'
        self.assertEqual(wiki.history_text(article), "ABC。")
        for raw in ["A B", "[[A|B]]", "[[A|]]", "[[File:A|B]]", "A{{B}}", 'A<ref>B</ref>']:
            self.assertNotEqual(wiki.history_text(raw), "AB")
        self.assertEqual(wiki.history_text("[[Hidden|Shown]]"), "Shown")

    def test_archive_names_are_scoped_to_their_release(self):
        from pathlib import Path
        with self.assertRaisesRegex(ValueError, "Missing Sentence DB release"):
            wiki.verify(self.rows, {wiki.EXPANDED: None})
        index = b'{"assets":[{"name":"corpus-0000.normalized.zip","sha256":"abc"}]}'
        with patch.object(wiki, "verified_bytes", return_value=index) as read:
            with self.assertRaisesRegex(ValueError, "occurrence for this release"):
                wiki.select(Path.cwd(), wiki.EXPANDED, [(self.archive, self.occurrence)])
            read.assert_called_once_with(Path.cwd(), "additions.json", wiki.INDEXES[wiki.EXPANDED])
        with patch.dict(self.item["provenance"]["sentenceDB"], release=wiki.EXPANDED), self.assertRaises(ValueError):
            validate_example_provenance(self.data, "ja", "fixture")

    def test_research_indexes_cannot_be_relabelled_or_mixed_with_releases(self):
        from pathlib import Path
        index = {"build_id": wiki.MORE, "kind": "normalized-corpus-buckets", "schema_version": 1,
                 "complete": True, "archives": [{"name": self.archive, "sha256": "abc"}]}
        for changes in ({"build_id": wiki.SCALE}, {"complete": False}, {"schema_version": 2},
                        {"kind": "release"}, {"archives": index["archives"] * 2}):
            with self.subTest(changes=changes), patch.object(
                wiki, "verified_bytes", return_value=json.dumps({**index, **changes}).encode()
            ) as read, self.assertRaisesRegex(ValueError, "research build|Duplicate"):
                wiki.select(Path.cwd(), wiki.MORE, [])
            read.assert_called_once_with(Path.cwd(), "normalized-buckets.json", wiki.BUILDS[wiki.MORE][1])

        oid = next(key for key, pin in wiki.REVIEWED.items() if pin[0] == wiki.MORE)
        item = wiki.example(self.archive, oid, "12", "A B", "123", "C")
        loc = item["provenance"]["sentenceDB"]
        self.assertEqual(loc["buildID"], wiki.MORE)
        self.assertNotIn("release", loc)
        schema = YAML_SCHEMA["$defs"]["wikipediaProvenance"]["properties"]["sentenceDB"]
        validate(loc, schema, "fixture")
        for bad in ({**loc, "release": wiki.FURTHER}, {**loc, "buildID": "unknown"},
                    {k: v for k, v in loc.items() if k != "buildID"}):
            with self.assertRaises(ValueError):
                validate(bad, schema, "fixture")
        with patch.dict(loc, buildID=wiki.SCALE), self.assertRaises(ValueError):
            wiki.validate(item, "ja", "fixture")

    def test_credits_and_ai_wording_are_separate(self):
        original = copy.deepcopy(self.item)
        self.item.update(translationOrigin="ai", translations={"en": AI_PREFIX + "B"})
        validate_source_content(self.rows)
        with patch.object(wiki, "select", return_value=[original]):
            self.assertEqual(wiki.verify(self.rows, {wiki.FURTHER: None}), 1)
        with patch.object(wiki, "select", return_value=[]), self.assertRaises(ValueError):
            wiki.verify(self.rows, {wiki.FURTHER: None})
        p = self.item["provenance"]
        for row, changes in [(self.item, {"sentence": "D"}), (self.item, {"translationOrigin": "human"}),
                             (self.item, {"translations": {"en": "B"}}), (p, {"attribution": "other"}),
                             (p["article"], {"historyURL": "https://example.org"}),
                             (p["article"], {"earlierRevisionURL": "https://example.org"})]:
            with patch.dict(row, changes), self.assertRaises(ValueError):
                validate_example_provenance(self.data, "ja", "fixture")
