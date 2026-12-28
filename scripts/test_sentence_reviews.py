import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from zipfile import ZipFile

import audit_sentence_reviews as audit
import kyoto_examples as ky


class SentenceReviewTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()

    def test_source_and_pair_specific_review_holds(self):
        src = "wikipedia-kyoto-ja"
        holds = {(src, audit.sha("A"), "-"): "wiki-risk/1",
                 (src, audit.sha("A"), audit.sha("B")): "pairs/2"}
        example = {"sentence": "A", "translations": {"en": "B"}, "translationOrigin": "human",
                   "provenance": {"provider": ky.PROVIDER, "translation": {}}}
        examples = [example, {**example, "translations": {"en": "other"}},
                    {**example, "provenance": {"provider": "Tatoeba", "translation": {}}},
                    {**example, "translationOrigin": "ai"}, {**example, "provenance": {"provider": "Yahoo VFD"}}]
        result = audit.review_matches([("ja", "A", 1, {"ruleID": "r", "exampleSentences": examples})], holds)
        self.assertEqual(result["japanesePlacements"], 5)
        self.assertEqual(result["publishedPairs"], 3)
        self.assertEqual([(h["exampleIndex"], h["scope"]) for h in result["holds"]],
                         [(0, "japanese"), (0, "pair"), (1, "japanese"), (3, "japanese")])

    def test_pins_before_reading_evidence(self):
        path = self.root / "bad"
        path.write_bytes(b"unexpected")
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            audit.load_holds(path)
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            audit.verify_release([], path)

    def test_reviewed_kyoto_links_bind_article_number_and_both_texts(self):
        member = "CLT/CLT00001.xml"
        row = [member, 8, audit.sha("A"), audit.sha("B"), "reviewed-english"]
        path = self.root / "review.json"
        path.write_text(json.dumps([row]))
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            ky.reviewed_links(path)
        with patch.object(ky, "REVIEW_SHA256", hashlib.sha256(path.read_bytes()).hexdigest()):
            decisions = ky.reviewed_links(path)
        item = {"provenance": {"provider": ky.PROVIDER, "article": {"member": member}, "original": {"sentenceID": "8"}},
                "sentence": "A", "translations": {"en": "B"}}
        other = {**item, "provenance": {**item["provenance"], "article": {"member": "CLT/CLT00002.xml"}}}
        rows = [("ja", "a", 1, {"ruleID": "r", "exampleSentences": [other, item]})]
        self.assertEqual(ky.review_matches(rows, decisions), [{
            "ruleID": "r", "exampleIndex": 1, "sourceID": "wikipedia-kyoto-ja", "scope": "pair",
            "member": member, "sentenceID": "8", "hold": "reviewed-english",
        }])
        for field, value in (("sentence", "C"), ("translations", {"en": "C"})):
            with patch.dict(item, {field: value}), self.assertRaisesRegex(ValueError, "text mismatch"):
                ky.review_matches(rows, decisions)
        path.write_text(json.dumps([row, row]))
        with patch.object(ky, "REVIEW_SHA256", hashlib.sha256(path.read_bytes()).hexdigest()):
            with self.assertRaisesRegex(ValueError, "Duplicate"):
                ky.reviewed_links(path)

    def test_normalized_kyoto_requires_same_occurrence_and_human_credit(self):
        article = dict(member="CLT/CLT00001.xml", pageID="1", title="x", dump="y", sha256="b" * 64,
                       copyright="Creative Commons Attribution-Share-Alike License 3.0", primaryTranslatorID="z")
        example = ky.pair(article, "1", "A", "B")
        pin = (article["sha256"], audit.sha("「C」"), audit.sha("D"))
        with patch.dict(ky.PUBLISHER_XML_PAIRS, {(article["member"], "2"): pin}):
            xml_example = ky.pair(article, "2", "「C」", "D")
        rows = [("ja", "A", 1, {"ruleID": "r", "exampleSentences": [example, xml_example, example]})]
        self.assertEqual(ky.publisher_xml_count(rows), 1)
        p = example["provenance"]
        loc = p["sentenceDB"]
        work = dict(id="w", source_id="wikipedia-kyoto-ja", snapshot_id=ky.SNAPSHOT,
                    source_text_hash=article["sha256"], native_id=article["member"], title="x",
                    revision={"id": "2.01:y"}, license=ky.LICENSE, tags=["kyoto:primary-translator:z"],
                    url=p["original"]["url"], attribution={"text": p["attribution"], "url": p["historyURL"]})
        occurrence = dict(id=loc["occurrenceID"], work_id="w", sentence_id="s", native_id="1",
                          tags=["translation:final-checked"], content_flags=[])
        sentence = dict(id="s", text="A", language="ja", text_sha256=audit.sha("A"))
        translation = dict(id=loc["translationID"], occurrence_id=occurrence["id"], sentence_id="s",
                           native_id="1:check:1", text="B", language="en", text_sha256=audit.sha("B"),
                           attribution={"text": ky.NOTICE, "url": ky.HOME}, source_url=ky.HOME,
                           generation={"kind": "human", "agent": "NICT"}, alignment="human", license=ky.LICENSE)
        for index, updates in enumerate([{}, {"occurrence_id": "wrong"}, {"sentence_id": "wrong"},
                                         {"generation": {"kind": "machine"}}, {"attribution": {}}, {"id": "other"}]):
            path = self.root / f"{index}.zip"
            with ZipFile(path, "x") as archive:
                for table, row in [("works", work), ("sentences", sentence), ("occurrences", occurrence),
                                   ("translations", {**translation, **updates})]:
                    archive.writestr(table + ".jsonl", json.dumps(row))
            with patch.object(audit, "RELEASE_SHA256", hashlib.sha256(path.read_bytes()).hexdigest()):
                if updates:
                    with self.assertRaisesRegex(ValueError, "Kyoto"):
                        audit.verify_release(rows, path)
                else:
                    self.assertEqual(audit.verify_release(rows, path), 2)
                    local = ky.example_record(article, "1", "A")
                    local.update(translationOrigin="ai", translations={"en": "AI translation: C"})
                    local_rows = [("ja", "A", 1, {"ruleID": "r", "exampleSentences": [local]})]
                    key = article["member"], "1"
                    with patch.dict(ky.EXCLUSIONS, {key: (audit.sha("A"), audit.sha("B"), "sense")}):
                        self.assertEqual(audit.verify_release(local_rows, path), 1)
                        with self.assertRaisesRegex(ValueError, "exclusion"):
                            audit.verify_release(rows, path)
