import gzip
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import tanaka
from select_tatoeba import select
from tatoeba_reviews import REVIEWED_PAIRS
from verify_sentence_db import verify_sentence_db


LICENSE_URL = "https://creativecommons.org/licenses/by/2.0/fr/"
SNAPSHOT_ID = "1" * 64
SHARD = "jsonl/ja/tatoeba-ja/000001.jsonl"
MANIFEST = "provenance/tatoeba-ja.snapshot.json"


def sha256(data):
    return hashlib.sha256(data).hexdigest()


class VerifySentenceDBTests(unittest.TestCase):
    def setUp(self):
        self.build = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.occurrence_id = "sent_" + "8" * 32
        self.translation_id = "tr_" + "9" * 32
        license_record = {"id": "CC-BY-2.0-FR", "url": LICENSE_URL}

        def records(native_id, language, text, owner):
            url = f"https://tatoeba.org/en/sentences/show/{native_id}"
            digest = sha256(text.encode("utf-8"))
            citation = {
                "language": language, "sentenceID": native_id, "currentOwner": owner,
                "url": url, "publishedText": text, "publishedTextSHA256": digest,
            }
            row = {"native_id": native_id, "text": text, "text_sha256": digest}
            attribution = {"text": f"Tatoeba contributors, sentence {native_id} (current owner: {owner})", "url": url}
            return citation, row, attribution

        original, occurrence, ja_attribution = records("5", "ja", "ねこがいる。", "ownerJa")
        translation, english, en_attribution = records("9", "en", "There is a cat.", "Owner En")
        self.linked = {
            **english, "id": self.translation_id, "language": "en", "alignment": "direct-link",
            "attribution": en_attribution, "source_url": translation["url"], "license": dict(license_record),
        }
        self.occurrence = {
            **occurrence, "id": self.occurrence_id, "content_flags": [], "translations": [self.linked],
        }
        self.document = {
            "kind": "document", "source_id": "tatoeba-ja", "language": "ja", "snapshot_id": SNAPSHOT_ID,
            "native_id": original["sentenceID"], "url": original["url"], "license": dict(license_record),
            "attribution": ja_attribution, "sentences": [self.occurrence],
        }
        self.locator = {
            "snapshotID": SNAPSHOT_ID, "shard": SHARD, "line": 2,
            "occurrenceID": self.occurrence_id, "translationID": self.translation_id,
        }
        self.provenance = {
            "provider": "Tatoeba", "original": original, "translation": translation,
            "translationRelation": "direct", "license": {"id": "CC BY 2.0 FR", "url": LICENSE_URL},
            "sentenceDB": self.locator,
        }
        self.example = {
            "sentence": original["publishedText"], "translations": {"en": translation["publishedText"]},
            "provenance": self.provenance, "translationOrigin": "source-unknown",
        }
        self.manifest = {
            "source_id": "tatoeba-ja", "mode": "full", "snapshot_id": SNAPSHOT_ID,
            "source": {"id": "tatoeba-ja", "adapter": "tatoeba", "language": "ja", "license": license_record},
        }
        self.catalog = {
            "schema_version": 1, "scope": "full",
            "snapshots": [{"source_id": "tatoeba-ja", "snapshot_id": SNAPSHOT_ID, "mode": "full", "manifest": MANIFEST}],
            "shards": [{"path": SHARD, "documents": 2, "source_id": "tatoeba-ja", "language": "ja"}],
        }
        self.fixture_rows = [("ja", "いる", 1, {"ruleID": "grammar.ja.iru", "exampleSentences": [
            {"sentence": "Unrelated fixture entry."}, self.example,
        ]})]
        self.write_build()

    def write_build(self):
        shard = self.build / SHARD
        shard.parent.mkdir(parents=True, exist_ok=True)
        shard_bytes = ('{}\n' + json.dumps(self.document, ensure_ascii=False) + '\n').encode("utf-8")
        shard.write_bytes(shard_bytes)
        self.catalog["shards"][0]["sha256"] = sha256(shard_bytes)
        manifest = self.build / MANIFEST
        manifest.parent.mkdir(exist_ok=True)
        manifest_bytes = json.dumps(self.manifest).encode("utf-8")
        manifest.write_bytes(manifest_bytes)
        self.catalog["snapshots"][0]["manifest_sha256"] = sha256(manifest_bytes)
        catalog_bytes = json.dumps(self.catalog).encode("utf-8")
        (self.build / "catalog.json").write_bytes(catalog_bytes)
        self.pin = sha256(catalog_bytes)

    def verify(self):
        with patch("verify_sentence_db.CATALOG_SHA256", self.pin), patch(
            "verify_sentence_db.collect_rows", return_value=self.fixture_rows
        ) as collect:
            result = verify_sentence_db(self.build, root=self.build)
            collect.assert_called_once_with(self.build)
            return result

    def test_selector_exports_the_exact_verified_pair(self):
        with patch("verify_sentence_db.CATALOG_SHA256", self.pin):
            self.assertEqual(select(self.build, [(SHARD, 2, "5", "9")]), [self.example])
            for key in [(SHARD, 2, "5", "8"), (SHARD, 2, "4", "9"),
                        (SHARD, 0, "5", "9"), ("../other", 2, "5", "9")]:
                with self.subTest(key=key), self.assertRaises(ValueError):
                    select(self.build, [key])

    def test_selector_requires_credits_and_runs_admission_checks(self):
        for row, changes, reason in [
            (self.document, {"attribution": {"text": "no current owner in export"}}, "No current owner"),
            (self.linked, {"alignment": "indirect-link"}, "direct-link"),
            (self.occurrence, {"content_flags": ["flag"]}, "content flags"),
            (self.linked, {"tags": ["quote"]}, "unreviewed"),
        ]:
            with self.subTest(reason=reason), patch.dict(row, changes):
                self.write_build()
                with patch("verify_sentence_db.CATALOG_SHA256", self.pin), self.assertRaisesRegex(ValueError, reason):
                    select(self.build, [(SHARD, 2, "5", "9")])

    def test_tanaka_requires_exact_pair_tag_export_credit_and_english_owner(self):
        text = self.occurrence["text"] + "\t" + self.linked["text"]
        self.occurrence["tags"] = ["Tanaka Corpus"]
        with patch.dict(tanaka.PAIRS, {"5": ("9", "123", sha256(text.encode()))}, clear=True):
            self.document["attribution"]["text"] = tanaka.credit("5")["attribution"]
            self.write_build()
            with patch("verify_sentence_db.CATALOG_SHA256", self.pin):
                item, = select(self.build, [(SHARD, 2, "5", "9")])
            ja = item["provenance"]["original"]
            self.assertNotIn("currentOwner", ja)
            self.assertEqual(ja["corpusID"], "123")
            self.example.update(item)
            self.assertEqual(self.verify()["pairs"], 1)
            for row, changes in [
                (ja, {"currentOwner": "someone"}), (ja, {"corpusID": "124"}),
                (ja, {"attribution": "unknown"}), (self.occurrence, {"tags": []}),
                (self.document["attribution"], {"text": "other"}),
                (self.document["license"], {"id": "unknown"}),
                (item["provenance"]["translation"], {"currentOwner": ""}),
                (item["provenance"]["translation"], {"publishedText": "different"}),
            ]:
                with self.subTest(changes=changes), patch.dict(row, changes):
                    self.write_build()
                    with self.assertRaises(ValueError):
                        self.verify()

    def test_tanaka_archive_checks_digest_and_unique_exact_pair(self):
        text = self.occurrence["text"] + "\t" + self.linked["text"]
        path = self.build / "examples_pd.gz"
        line = ("A: " + text + "#ID=123\r\n").encode("euc-jp")
        with patch.dict(tanaka.PAIRS, {"5": ("9", "123", sha256(text.encode()))}, clear=True):
            path.write_bytes(gzip.compress(line))
            with self.assertRaisesRegex(ValueError, "digest"):
                tanaka.verify_archive(path)
            for data in [line, line * 2, line.replace(b"cat", b"dog"), line.replace(b"123", b"124")]:
                path.write_bytes(gzip.compress(data))
                with patch.object(tanaka, "ARCHIVE_SHA256", sha256(path.read_bytes())):
                    if data == line:
                        tanaka.verify_archive(path)
                    else:
                        with self.assertRaises(ValueError):
                            tanaka.verify_archive(path)

    def test_original_only_requires_an_empty_link_set_and_verified_japanese(self):
        keys = [(SHARD, 2, "5", None)]

        def local():
            with patch("verify_sentence_db.CATALOG_SHA256", self.pin):
                return select(self.build, keys, ai_english="B")[0]

        with self.assertRaisesRegex(ValueError, "without published translations"):
            local()
        self.occurrence["translations"] = []
        self.write_build()
        self.example.clear()
        self.example.update(local())
        self.assertEqual(self.example["translations"], {"en": "AI translation: B"})
        self.assertNotIn("translation", self.example["provenance"])
        self.assertEqual(self.verify()["originals"], 1)
        self.assertEqual(self.verify()["pairs"], 0)
        for row, changes in [(self.example, {"translationOrigin": "human"}),
                             (self.example, {"translations": {"en": "B"}}),
                             (self.example["provenance"]["sentenceDB"], {"translationID": self.translation_id}),
                             (self.example["provenance"]["original"], {"currentOwner": "different"})]:
            with patch.dict(row, changes), self.assertRaises(ValueError):
                self.verify()
        self.occurrence["tags"] = ["quote"]
        self.write_build()
        with self.assertRaisesRegex(ValueError, "unreviewed"):
            local()

    def test_reviewed_translation_exclusion_is_bound_to_the_complete_link_set(self):
        pin = {"5": (self.occurrence["text_sha256"], {"9": self.linked["text_sha256"]})}
        keys = [(SHARD, 2, "5", None)]

        def local(text="B"):
            with patch("verify_sentence_db.CATALOG_SHA256", self.pin):
                return select(self.build, keys, ai_english=text)[0]

        with patch("verify_sentence_db.TATOEBA_EXCLUSIONS", pin):
            with self.assertRaisesRegex(ValueError, "excluded Tatoeba"):
                self.verify()
            with self.assertRaisesRegex(ValueError, "relabeled"):
                local(self.linked["text"])
            self.example.clear()
            self.example.update(local())
            self.assertEqual(self.verify()["originals"], 1)
            for row, changes in [(self.linked, {"text": "different"}), (self.linked, {"native_id": "10"}),
                                 (self.occurrence, {"translations": []}),
                                 (self.occurrence, {"translations": [self.linked, self.linked]}),
                                 (self.occurrence, {"text_sha256": "0" * 64})]:
                with self.subTest(changes=changes), patch.dict(row, changes):
                    self.write_build()
                    with self.assertRaisesRegex(ValueError, "exclusion"):
                        local()

    def test_verified_pair_reports_the_pinned_snapshot(self):
        self.assertEqual(self.verify(), {"snapshotID": SNAPSHOT_ID, "pairs": 1, "shards": 1})
        self.example.pop("translationOrigin")
        self.assertEqual(self.verify()["pairs"], 1)

    def test_changes_to_catalog_manifest_or_used_shard_fail_the_hash_first(self):
        for member in ("catalog.json", MANIFEST, SHARD):
            with self.subTest(member=member):
                self.write_build()
                (self.build / member).write_bytes(b"not JSON")
                with self.assertRaisesRegex(ValueError, rf"{member}: Sentence DB SHA-256 mismatch"):
                    self.verify()

    def test_locator_fields_are_required_and_match_the_exact_records(self):
        self.provenance.pop("sentenceDB")
        with self.assertRaisesRegex(ValueError, r"grammar\.ja\.iru example 2.*sentenceDB locator"):
            self.verify()
        self.provenance["sentenceDB"] = self.locator
        for key, value, error in (
            ("snapshotID", "2" * 64, "snapshotID"),
            ("shard", "../outside.jsonl", "sentenceDB.shard"),
            ("line", 0, "valid 1-based document line"),
            ("line", 1, "expected Japanese source document"),
            ("occurrenceID", "sent_" + "0" * 32, "sentenceDB.occurrenceID"),
            ("translationID", "tr_" + "0" * 32, "sentenceDB.translationID"),
        ):
            with self.subTest(key=key, value=value), patch.dict(self.locator, {key: value}):
                with self.assertRaisesRegex(ValueError, error):
                    self.verify()

    def test_pinned_document_still_has_to_belong_to_the_attested_source_and_snapshot(self):
        for key, value in (("source_id", "some-other-source"), ("snapshot_id", "2" * 64)):
            with self.subTest(key=key), patch.dict(self.document, {key: value}):
                self.write_build()
                with self.assertRaisesRegex(ValueError, "expected Japanese source document"):
                    self.verify()

    def test_requires_both_native_ids_texts_and_hashes(self):
        for key, value, error in (
            ("sentenceID", "6", "expected Japanese source document"),
            ("publishedText", "改変。", "Japanese wording or SHA-256"),
            ("publishedTextSHA256", "2" * 64, "Japanese wording or SHA-256"),
        ):
            with self.subTest(key=key), patch.dict(self.provenance["original"], {key: value}):
                with self.assertRaisesRegex(ValueError, error):
                    self.verify()
        for key, value, error in (
            ("sentenceID", "10", "English native sentence ID"),
            ("publishedText", "A cat.", "English wording or SHA-256"),
            ("publishedTextSHA256", "2" * 64, "English wording or SHA-256"),
        ):
            with self.subTest(key=key), patch.dict(self.provenance["translation"], {key: value}):
                with self.assertRaisesRegex(ValueError, error):
                    self.verify()

    def test_direct_link_does_not_establish_translation_origin(self):
        for origin in ("human", "human-reviewed"):
            with self.subTest(origin=origin), patch.dict(self.example, {"translationOrigin": origin}):
                with self.assertRaisesRegex(ValueError, "translationOrigin source-unknown"):
                    self.verify()
        self.linked["alignment"] = "inferred"
        self.write_build()
        with self.assertRaisesRegex(ValueError, "English direct-link"):
            self.verify()

    def test_documented_tatoeba_review_requires_the_exact_pair_and_credit(self):
        original = self.provenance["original"]
        translation = self.provenance["translation"]
        review = {
            "records": ((original["currentOwner"], original["publishedTextSHA256"]),
                        (translation["currentOwner"], translation["publishedTextSHA256"])),
            "evidence": "https://tatoeba.org/en/sentences/show/9#comment-42",
            "attribution": "English translation by Owner En, reviewed and revised by Reviewer.",
        }
        with patch.dict(REVIEWED_PAIRS, {("5", "9"): review}, clear=True):
            with patch("verify_sentence_db.CATALOG_SHA256", self.pin):
                item, = select(self.build, [(SHARD, 2, "5", "9")])
            self.assertEqual(item["translationOrigin"], "human-reviewed")
            self.assertEqual(item["translationEvidence"], review["evidence"])
            self.assertEqual(item["provenance"]["attribution"], review["attribution"])
            self.example.update(item)
            self.assertEqual(self.verify()["pairs"], 1)
            original = self.example["provenance"]["original"]
            translation = self.example["provenance"]["translation"]
            for fields, key, value, reason in (
                (original, "sentenceID", "6", "translationOrigin source-unknown"),
                (translation, "sentenceID", "10", "translationOrigin source-unknown"),
                (original, "publishedTextSHA256", "0" * 64, "pinned owners and wording"),
                (translation, "publishedTextSHA256", "0" * 64, "pinned owners and wording"),
                (translation, "currentOwner", "other owner", "pinned owners and wording"),
                (self.example, "translationOrigin", "source-unknown", "pinned origin, evidence and credit"),
                (self.example, "translationEvidence", "https://tatoeba.org/", "pinned origin, evidence and credit"),
                (self.example["provenance"], "attribution", "Other credit", "pinned origin, evidence and credit"),
            ):
                with self.subTest(key=key, value=value), patch.dict(fields, {key: value}):
                    with self.assertRaisesRegex(ValueError, reason):
                        self.verify()

    def test_rejects_occurrence_content_flags(self):
        self.occurrence["content_flags"].append("profanity")
        self.write_build()
        with self.assertRaisesRegex(ValueError, "pair has content flags"):
            self.verify()

    def test_unreviewed_source_tags_are_independent_of_importer_flags(self):
        self.occurrence["tags"] = ["Tanaka Corpus", "OK"]
        self.write_build()
        self.assertEqual(self.verify()["pairs"], 1)
        for record, tag in (
            (self.document, "quote"),
            (self.occurrence, "@possible copyright infringement"),
            (self.linked, "@check translation"),
            (self.occurrence, "unreviewed tag"),
        ):
            with self.subTest(tag=tag), patch.dict(record, {"tags": [tag]}):
                self.write_build()
                with self.assertRaisesRegex(ValueError, "unreviewed Sentence DB tags"):
                    self.verify()

    def test_both_current_owner_attestations_are_exact(self):
        for field, language in (("original", "Japanese"), ("translation", "English")):
            with self.subTest(language=language), patch.dict(self.provenance[field], {"currentOwner": "other owner"}):
                with self.assertRaisesRegex(ValueError, f"{language} current owner attestation"):
                    self.verify()

    def test_both_source_license_urls_are_required(self):
        for row, language in ((self.document, "Japanese"), (self.linked, "English")):
            with self.subTest(language=language), patch.dict(row["license"], {"url": "https://example.org/license"}):
                self.write_build()
                with self.assertRaisesRegex(ValueError, f"{language} source record must carry"):
                    self.verify()


if __name__ == "__main__":
    unittest.main()
