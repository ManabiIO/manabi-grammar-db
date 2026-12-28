import copy
import hashlib
import io
import json
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch

from audit_coverage import coverage
from content import validate_example_provenance, validate_source_content
import kyoto_examples as ky
from select_kyoto import check_admission


class KyotoTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.key = ("CLT/CLT00001.xml", "1")
        self.article = {
            "member": self.key[0], "sha256": "f" * 64, "title": "A", "pageID": "10",
            "dump": "jawiki-20090527-pages-articles.xml", "primaryTranslatorID": "AB_1",
            "copyright": "A & B, Creative Commons Attribution-Share-Alike License 3.0",
        }
        self.example = ky.pair(self.article, "1", "A", "B")

    def rows(self, *examples):
        return [("ja", "A", 1, {"ruleID": "grammar.ja.fixture", "ruleVersion": 1,
                                "info": {}, "examples": [], "targetLanguage": "ja", "exampleSentences": examples})]

    def fixture(self, final, japanese="A"):
        source = {"id": "wikipedia-kyoto-ja"}
        manifest = {"schema_version": 1, "source_id": source["id"], "source_config_sha256": ky.digest(source),
                    "mode": "full", "upstream_date": None, "request": {}, "files": []}
        pin = ky.digest(manifest)
        manifest.update(source=source, snapshot_id=pin)
        (self.root / "manifest.json").write_text(json.dumps(manifest))
        self.enterContext(patch.object(ky, "SNAPSHOT", pin))
        archive = self.root / ky.ARCHIVE
        xml = ('<art><inf>jawiki-20090527-pages-articles.xml</inf><tit><j>A</j></tit>'
               f'<sen id="1"><j>{japanese}</j><e type="trans" ver="2">draft</e>' + final + '</sen>'
               '<copyright>A &amp; B, Creative Commons Attribution-Share-Alike License 3.0</copyright></art>')
        index = 'File name,Wikipedia ID,Translator ID\nCLT00001.xml,10,AB_1\n'
        with tarfile.open(archive, "x:gz") as tar:
            for name, data in [(self.key[0], xml), ("Wiki_Corpus_List_2.01.csv", index)]:
                member = tarfile.TarInfo(name)
                member.size = len(data.encode())
                tar.addfile(member, io.BytesIO(data.encode()))
        self.enterContext(patch.object(ky, "SHA256", hashlib.sha256(archive.read_bytes()).hexdigest()))
        return hashlib.sha256(xml.encode()).hexdigest()

    def test_final_pair_not_draft_is_pinned_with_article_credits(self):
        self.fixture('<e type="check" ver="1">B</e>')
        example = ky.read_selected(self.root, {self.key})[self.key]
        self.assertEqual(example["translations"], {"en": "B"})
        self.assertEqual(ky.verify_kyoto(self.rows(example), self.root), 1)
        self.assertIn("A &amp; B", ky.credits(self.rows(example)))
        self.assertIn("#clt00001", example["sourceUrl"])
        example["provenance"]["article"]["primaryTranslatorID"] = "other"
        with self.assertRaisesRegex(ValueError, "pinned publisher"):
            ky.verify_kyoto(self.rows(example), self.root)
        with patch.object(ky, "SHA256", "0" * 64), self.assertRaisesRegex(ValueError, "SHA-256"):
            ky.read_selected(self.root, {self.key})

    def test_publisher_xml_requires_exact_article_sentence_and_wording(self):
        japanese = "「お茶を濁す」という言葉。"
        english = "The expression means to evade the point."
        article_hash = self.fixture(f'<e type="check" ver="1">{english}</e>', japanese)
        pin = article_hash, ky.text_hash(japanese), ky.text_hash(english)
        with self.assertRaisesRegex(ValueError, "quotation"):
            ky.read_selected(self.root, {self.key})
        with patch.dict(ky.PUBLISHER_XML_PAIRS, {self.key: pin}):
            example = ky.read_selected(self.root, {self.key})[self.key]
            rows = self.rows(example)
            provenance = example["provenance"]
            self.assertEqual(provenance["publisherXML"], {"snapshotID": ky.SNAPSHOT, "translationType": "check",
                                                         "translationVersion": "1"})
            self.assertNotIn("sentenceDB", provenance)
            self.assertEqual(ky.verify_kyoto(rows, self.root), 1)
            self.assertEqual(ky.publisher_xml_count(rows), 1)
            self.assertIn("Publisher XML selection, final English check version 1, sentence 1.", ky.credits(rows))
            validate_source_content(rows)

            for article, number, ja, en in (
                ({**provenance["article"], "sha256": "0" * 64}, "1", japanese, english),
                (provenance["article"], "2", japanese, english),
                (provenance["article"], "1", japanese + "。", english),
                (provenance["article"], "1", japanese, "Other English."),
                (provenance["article"], "1", japanese, None),
            ):
                with self.subTest(article=article, number=number, japanese=ja, english=en), self.assertRaises(ValueError):
                    ky.example_record(article, number, ja, en)
            with patch.dict(provenance, sentenceDB={"snapshotID": ky.SNAPSHOT, "occurrenceID": "sent_" + "1" * 32}):
                with self.assertRaisesRegex(ValueError, "citation mismatch"):
                    validate_source_content(rows)
                with self.assertRaisesRegex(ValueError, "pinned publisher"):
                    ky.verify_kyoto(rows, self.root)

            hold = {self.key: (*pin[1:], "review hold")}
            self.assertEqual(len(ky.review_matches(rows, hold)), 1)
            with patch.dict(ky.EXCLUSIONS, hold):
                with self.assertRaisesRegex(ValueError, "Excluded Kyoto"):
                    validate_source_content(rows)
                with self.assertRaisesRegex(ValueError, "pinned publisher"):
                    ky.verify_kyoto(rows, self.root)

    def test_reviewed_variant_is_lesson_metadata_on_a_published_pair(self):
        self.fixture('<e type="check" ver="1">B</e>')
        published = ky.read_selected(self.root, {self.key})[self.key]
        guide = "https://example.org/form"
        variant = {"form": "A", "guideURLs": [guide]}
        example = {**published, "illustratedVariant": variant}
        rows = self.rows(example)
        lesson = rows[0][-1]
        lesson.update(alternativeForms=["A"], info={"en": {"Guides": [{"url": guide}]}})
        validate_example_provenance(lesson, "ja", "fixture")
        validate_source_content(rows)
        self.assertEqual(ky.verify_kyoto(rows, self.root), 1)
        self.assertEqual(example["illustratedVariant"], variant)
        self.assertEqual(coverage(rows, [])[0]["variantExamplePlacements"], 1)
        self.assertEqual(ky.credits(rows), ky.credits(self.rows(published)))

        for change in ({"guideURLs": ["https://example.org/other"]}, {"form": "B"}):
            with patch.dict(variant, change), self.assertRaisesRegex(ValueError, "documented alternative"):
                validate_source_content(rows)
        with patch.dict(lesson, alternativeForms=[]), self.assertRaisesRegex(ValueError, "documented alternative"):
            validate_source_content(rows)
        for change in ({"translations": {"en": "draft"}}, {"translationOrigin": "ai"},
                       {"provenance": {**published["provenance"], "attribution": "other"}}, {"extra": 1}):
            with self.subTest(change=change), patch.dict(example, change):
                with self.assertRaisesRegex(ValueError, "Kyoto"):
                    validate_example_provenance(lesson, "ja", "fixture")
                with self.assertRaisesRegex(ValueError, "pinned publisher"):
                    ky.verify_kyoto(rows, self.root)

    def test_xml_escape_repair_is_member_and_digest_specific_and_preserves_credit(self):
        contributor = "AEONseven&i(id:89677)"
        raw = f"<art><copyright>{contributor}</copyright></art>".encode()
        with self.assertRaisesRegex(ValueError, "repair input"):
            ky.parse_article(ky.REPAIR_MEMBER, raw)
        with patch.object(ky, "REPAIR_SHA256", hashlib.sha256(raw).hexdigest()):
            root = ky.parse_article(ky.REPAIR_MEMBER, raw)
            self.assertEqual(root.findtext("copyright"), contributor)
            with self.assertRaisesRegex(ValueError, "Malformed Kyoto"):
                ky.parse_article("GNM/GNM00001.xml", raw)
            with self.assertRaisesRegex(ValueError, "repair input"):
                ky.parse_article(ky.REPAIR_MEMBER, raw + b" ")
        for wrong in [b"<art/>", raw.replace(b"</copyright>", contributor.encode() + b"</copyright>")]:
            with patch.object(ky, "REPAIR_SHA256", hashlib.sha256(wrong).hexdigest()):
                with self.assertRaisesRegex(ValueError, "repair input"):
                    ky.parse_article(ky.REPAIR_MEMBER, wrong)

    def test_original_only_requires_review_and_never_credits_local_english_to_nict(self):
        self.fixture('<e type="check" ver="1">B</e>')
        published = ky.read_selected(self.root, {self.key})[self.key]
        example = ky.example_record(published["provenance"]["article"], "1", "A")
        example.update(translationOrigin="ai", translations={"en": "AI translation: C"})
        rows = self.rows(example)
        with self.assertRaisesRegex(ValueError, "no reviewed"):
            validate_source_content(rows)
        with patch.dict(ky.EXCLUSIONS, {self.key: (ky.text_hash("A"), ky.text_hash("B"), "scope")}):
            validate_source_content(rows)
            self.assertEqual(ky.verify_kyoto(rows, self.root), 1)
            self.assertIn("AI translation by Manabi for sentence 1.", ky.credits(rows))
            self.assertNotIn(ky.NOTICE, example["provenance"]["attribution"])
            self.assertEqual(ky.review_matches(rows, ky.EXCLUSIONS), [])
            with self.assertRaisesRegex(ValueError, "Excluded Kyoto"):
                validate_source_content(self.rows(published))
            with self.assertRaisesRegex(ValueError, "pinned publisher"):
                ky.verify_kyoto(self.rows(published), self.root)
            for updates in ({"translationOrigin": "human"}, {"translations": {"en": "C"}},
                            {"translations": {"en": "AI translation: B"}}, {"translationEvidence": ky.EVIDENCE}):
                with self.subTest(updates=updates), self.assertRaises(ValueError):
                    validate_source_content(self.rows({**example, **updates}))
            for path, field in [(example["provenance"], "translation"),
                                (example["provenance"]["sentenceDB"], "translationID")]:
                with patch.dict(path, {field: "extra"}), self.assertRaises(ValueError):
                    validate_source_content(rows)
            ky.EXCLUSIONS[self.key] = (ky.text_hash("A"), ky.text_hash("D"), "scope")
            with self.assertRaisesRegex(ValueError, "exclusion text mismatch"):
                ky.verify_kyoto(rows, self.root)

    def test_no_fallback_to_an_unchecked_translation(self):
        self.fixture('<e type="check" ver="2">B</e>')
        with self.assertRaisesRegex(ValueError, "final translation"):
            ky.read_selected(self.root, {self.key})

    def test_incomplete_xml_metadata_raises_value_error(self):
        source = {"id": "wikipedia-kyoto-ja"}
        manifest = {"schema_version": 1, "source_id": source["id"], "source_config_sha256": ky.digest(source),
                    "mode": "full", "upstream_date": None, "request": {}, "files": []}
        pin = ky.digest(manifest)
        manifest.update(source=source, snapshot_id=pin)
        (self.root / "manifest.json").write_text(json.dumps(manifest))
        self.enterContext(patch.object(ky, "SNAPSHOT", pin))
        archive = self.root / ky.ARCHIVE
        xml = '<art><sen id="1"><j>A</j><e type="check" ver="1">B</e></sen></art>'
        index = 'File name,Wikipedia ID,Translator ID\nCLT00001.xml,10,AB_1\n'
        with tarfile.open(archive, "x:gz") as tar:
            for name, data in [(self.key[0], xml), ("Wiki_Corpus_List_2.01.csv", index)]:
                member = tarfile.TarInfo(name)
                member.size = len(data.encode())
                tar.addfile(member, io.BytesIO(data.encode()))
        self.enterContext(patch.object(ky, "SHA256", hashlib.sha256(archive.read_bytes()).hexdigest()))
        with self.assertRaisesRegex(ValueError, "Incomplete Kyoto article metadata"):
            ky.read_selected(self.root, {self.key})

    def test_article_scoped_sentence_numbers(self):
        other = ky.pair({**self.article, "member": "CLT/CLT00002.xml"}, "1", "A", "B")
        summary, _ = coverage(self.rows(self.example, self.example, other), [])
        self.assertEqual(summary["distinctSourcePairs"], 2)
        self.assertEqual(summary["examplePlacements"], 3)
        self.assertEqual(summary["byTranslationOrigin"], {"human": 3})

    def test_sentence_db_flags_and_machine_translations_are_not_admitted(self):
        p = self.example["provenance"]
        loc = p["sentenceDB"]
        document = {
            "source_id": "wikipedia-kyoto-ja", "snapshot_id": loc["snapshotID"],
            "source_text_hash": self.article["sha256"], "native_id": self.key[0],
            "revision": {"id": "2.01:" + self.article["dump"]}, "title": self.article["title"],
            "tags": ["kyoto:primary-translator:AB_1"], "url": p["original"]["url"],
            "attribution": {"text": p["attribution"], "url": p["historyURL"]}, "license": ky.LICENSE,
        }
        english = {
            "id": loc["translationID"], "native_id": "1:check:1", "language": "en",
            "generation": {"kind": "human", "agent": "NICT"}, "alignment": "human",
            "license": ky.LICENSE, "text": "B",
        }
        occurrence = {
            "native_id": "1", "id": loc["occurrenceID"], "text": "A",
            "content_flags": [], "translations": [english],
        }
        check_admission(document, occurrence, self.example)
        for change in (
            {"content_flags": ["review"]}, {"text": "other"}, {"translations": []},
            {"translations": [english, english]},
            {"translations": [{**english, "native_id": "1:trans:2"}]},
            {"translations": [{**english, "generation": {"kind": "machine"}}]},
        ):
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "Kyoto"):
                check_admission(document, {**occurrence, **change}, self.example)

    def test_tampered_credits_wording_and_alignment_rejected(self):
        for path in ("translationOrigin", "sentence", "translations.en", "translationEvidence",
                     "provenance.historyURL", "provenance.attribution", "provenance.license.id",
                     "provenance.sentenceDB.occurrenceID", "provenance.sentenceDB.translationID",
                     "provenance.translation.sentenceID", "provenance.original.publishedText"):
            example = copy.deepcopy(self.example)
            field = example
            *parents, key = path.split(".")
            for parent in parents:
                field = field[parent]
            field[key] = "wrong"
            with self.subTest(path=path), self.assertRaisesRegex(ValueError, "Kyoto"):
                validate_example_provenance({"exampleSentences": [example]}, "ja", "fixture")
