"""Synthetic tests; no external licensed source bodies are stored in this repo."""
import copy
import hashlib
import io
import unittest
import warnings
import zipfile

from reference_ninjal import resolve_ninjal
from reference_sources import validate_source_entries


XML = """<?xml version="1.0" encoding="UTF-8"?>
<Entry>
  <SentencePattern>～〓試験〔しけん〕</SentencePattern>
  <Reading>～しけん</Reading>
  <Sense>
    <Usage>これは〓試験〔しけん〕の説明です。&#10;次の行です。</Usage>
    <UsageNotes>〓選択〔せんたく〕した注意です。</UsageNotes>
    <Style></Style>
    <Connection>
      <ConnectionType>V&lt;s&gt;ます&lt;/s&gt;＋試験</ConnectionType>
      <ExampleSet><Example>これは取り込まない例文です。</Example></ExampleSet>
    </Connection>
    <Connection><ConnectionType>Nの試験</ConnectionType></Connection>
  </Sense>
  <Sense><Usage>取り込まない別の意味です。</Usage></Sense>
</Entry>"""


def fixture(xml=XML, extra=()):
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w") as archive:
        archive.writestr("〜試験.xml", xml.encode())
        for name, value in extra:
            archive.writestr(name, value)
    data = buffer.getvalue()
    notice = b"Synthetic license notice"
    source = {
        "id": "ninjal", "licenseID": "CC-BY-4.0",
        "licenseURL": "https://creativecommons.org/licenses/by/4.0/",
        "attribution": "Synthetic author",
        "snapshot": {"revision": "test.1", "assets": {
            "archive.zip": {"sha256": hashlib.sha256(data).hexdigest()},
            "readme.txt": {"sha256": hashlib.sha256(notice).hexdigest()},
        }},
    }
    reference = {
        "id": "ninjal:synthetic-s1", "sourceID": "ninjal", "targetLanguage": "ja",
        "contentLanguage": "ja", "title": "〜試験", "aliases": ["試験"],
        "entryID": "〜試験.xml", "reviewedAt": "2026-12-10",
        "sourceURL": "https://example.com/fixture",
        "selector": {"sense": 1, "fields": ["Usage", "UsageNotes"], "connections": [1]},
    }
    return source, reference, {"archive.zip": data, "readme.txt": notice}


class NinjalReferenceTests(unittest.TestCase):
    def test_direct_adapter_rechecks_archive_and_original_notice_hashes(self):
        source, reference, blobs = fixture()
        _, _, changed = fixture(XML.replace("次の行です。", "差し替えた説明です。"))
        with self.assertRaisesRegex(ValueError, "SHA-256 mismatch.*archive.zip"):
            resolve_ninjal(source, [reference], changed)
        changed = {**blobs, "readme.txt": b"Different publisher notice"}
        with self.assertRaisesRegex(ValueError, "SHA-256 mismatch.*readme.txt"):
            resolve_ninjal(source, [reference], changed)
        for name in ("archive.zip", "readme.txt"):
            with self.subTest(missing_pin=name):
                unpinned = copy.deepcopy(source)
                del unpinned["snapshot"]["assets"][name]
                with self.assertRaisesRegex(ValueError, "SHA-256 mismatch"):
                    resolve_ninjal(unpinned, [reference], blobs)

    def test_unflagged_cp932_member_name_resolves_without_unicode_extra_fields(self):
        source, reference, blobs = fixture()
        buffer = io.BytesIO()
        with zipfile.ZipFile(buffer, "w") as archive:
            archive.writestr("xx.xml", XML.encode())
        # Equal-length filename bytes in the local and central directory headers;
        # the ASCII original deliberately has no UTF-8 flag or Unicode extra.
        blobs["archive.zip"] = buffer.getvalue().replace(b"xx.xml", "例.xml".encode("cp932"))
        source["snapshot"]["assets"]["archive.zip"]["sha256"] = hashlib.sha256(blobs["archive.zip"]).hexdigest()
        reference["entryID"] = "例.xml"
        record, = resolve_ninjal(source, [reference], blobs)
        self.assertEqual(record["nativeEntryID"], "例.xml")
        self.assertIn("これは試験の説明です。", record["excerpt"])

    def test_selected_sense_fields_and_formations_have_complete_provenance(self):
        source, reference, blobs = fixture()
        record, = resolve_ninjal(source, [reference], blobs)
        self.assertEqual(record["excerpt"],
            "意味・用法：\nこれは試験の説明です。\n次の行です。\n\n"
            "使い方の注意：\n選択した注意です。\n\n接続：\nV（「ます」を除く）＋試験")
        self.assertEqual(record["sourceSHA256"], hashlib.sha256(blobs["archive.zip"]).hexdigest())
        self.assertEqual(record["revision"], "test.1")
        self.assertEqual(record["observedAt"], "2026-12-10")
        self.assertEqual(record["credits"], ["Synthetic author"])
        self.assertEqual(record["nativeEntryID"], "〜試験.xml")
        self.assertEqual(record["locator"], {"asset": "archive.zip", "entry": "〜試験.xml",
            "sense": 1, "fields": ["Usage", "UsageNotes"], "connections": [1]})
        self.assertEqual(record["examples"], [])
        self.assertNotIn("取り込まない", record["excerpt"])
        self.assertNotIn("Nの試験", record["excerpt"])
        record["locator"]["fields"].append("Style")
        self.assertEqual(reference["selector"]["fields"], ["Usage", "UsageNotes"])

    def test_each_requested_sense_and_connection_is_explicit(self):
        source, reference, blobs = fixture()
        reference["selector"] = {"sense": 2, "fields": ["Usage"], "connections": []}
        record, = resolve_ninjal(source, [reference], blobs)
        self.assertEqual(record["excerpt"], "意味・用法：\n取り込まない別の意味です。")
        self.assertEqual(record["locator"]["sense"], 2)
        reference["selector"] = {"sense": 1, "fields": ["Usage"], "connections": [2]}
        record, = resolve_ninjal(source, [reference], blobs)
        self.assertIn("接続：\nNの試験", record["excerpt"])
        self.assertNotIn("ます", record["excerpt"])

    def test_snapshot_boundary_requires_exact_reviewed_sense_and_connections(self):
        source, reference, blobs = fixture()
        entries = resolve_ninjal(source, [reference], blobs)
        registry = {"sources": [source], "references": [reference]}
        validate_source_entries(registry, entries)
        for key, value in [
            ("sense", 2), ("sense", True), ("sense", 1.0),
            ("connections", []), ("connections", [True]), ("connections", [1.0]),
            ("fields", ["Usage"]), ("entry", "different.xml"),
        ]:
            with self.subTest(key=key, value=value):
                changed = copy.deepcopy(entries)
                changed[0]["locator"][key] = value
                with self.assertRaisesRegex(ValueError, "canonical source selection"):
                    validate_source_entries(registry, changed)

    def test_invalid_selections_fail_instead_of_silently_widening(self):
        for key, value in [
            ("sense", 0), ("sense", 3), ("sense", True), ("sense", "1"),
            ("fields", []), ("fields", ["Example"]), ("fields", ["Usage", "Usage"]),
            ("fields", ["Style"]), ("connections", [0]), ("connections", [3]),
            ("connections", [True]), ("connections", [1, 1]),
        ]:
            with self.subTest(key=key, value=value):
                source, reference, blobs = fixture()
                reference["selector"][key] = value
                with self.assertRaises(ValueError):
                    resolve_ninjal(source, [reference], blobs)

    def test_reference_identity_and_notice_are_required(self):
        source, reference, blobs = fixture()
        for key, value in [("title", "〜別の項目"), ("entryID", "missing.xml"),
                           ("contentLanguage", "en"), ("sourceID", "other")]:
            with self.subTest(key=key):
                changed = {**reference, key: value}
                with self.assertRaises(ValueError):
                    resolve_ninjal(source, [changed], blobs)
        with self.assertRaisesRegex(ValueError, "license notice"):
            resolve_ninjal(source, [reference], {"archive.zip": blobs["archive.zip"]})
        with self.assertRaisesRegex(ValueError, "Duplicate NINJAL reference"):
            resolve_ninjal(source, [reference, copy.deepcopy(reference)], blobs)

    def test_inline_markup_preserves_deletion_and_rejects_unreviewed_syntax(self):
        for markup in ["&lt;s&gt;ます&lt;/s/&gt;", "&lt;s&gt;ます", "&lt;b&gt;ます&lt;/b&gt;",
                       "&lt;s&gt;&lt;s&gt;ます&lt;/s&gt;&lt;/s&gt;", "〓試験〔しけん"]:
            with self.subTest(markup=markup):
                source, reference, blobs = fixture(XML.replace("&lt;s&gt;ます&lt;/s&gt;", markup))
                with self.assertRaisesRegex(ValueError, "markup|ruby"):
                    resolve_ninjal(source, [reference], blobs)

    def test_malformed_xml_dtd_duplicate_fields_and_nested_elements_fail(self):
        for xml in [
            XML[:-8],
            XML.replace("<Entry>", '<!DOCTYPE Entry [<!ENTITY sample "bad">]><Entry>'),
            XML.replace("<Reading>", "<SentencePattern>～試験</SentencePattern><Reading>"),
            XML.replace("<Style></Style>", "<Style><strong>nested</strong></Style>"),
            XML.replace("<Style></Style>", "<Unknown></Unknown>"),
            XML.replace("<UsageNotes>", "<Usage>duplicate</Usage><UsageNotes>"),
        ]:
            with self.subTest(xml=xml[:100]):
                source, reference, blobs = fixture(xml)
                with self.assertRaises(ValueError):
                    resolve_ninjal(source, [reference], blobs)

    def test_text_outside_xml_fields_cannot_be_silently_discarded(self):
        for xml in [
            XML.replace("<Entry>", "<Entry>Unrecognized general restriction"),
            XML.replace("<Sense>", "<Sense>Unrecognized sense restriction", 1),
            XML.replace("</Usage>", "</Usage>Unrecognized usage restriction", 1),
            XML.replace("<Connection>", "<Connection>Unrecognized formation", 1),
            XML.replace("</ConnectionType>", "</ConnectionType>Unrecognized formation", 1),
        ]:
            with self.subTest(xml=xml):
                source, reference, blobs = fixture(xml)
                with self.assertRaisesRegex(ValueError, "text outside XML fields"):
                    resolve_ninjal(source, [reference], blobs)

    def test_unsafe_and_duplicate_zip_members_fail_without_extracting(self):
        for name in ["../unsafe.xml", "/unsafe.xml", "sub/unsafe.xml", "sub\\unsafe.xml",
                     "C:unsafe.xml", "unsafe\n.xml"]:
            with self.subTest(name=name):
                source, reference, blobs = fixture(extra=[(name, "<Entry/>")])
                with self.assertRaisesRegex(ValueError, "unsafe"):
                    resolve_ninjal(source, [reference], blobs)
        with warnings.catch_warnings():
            warnings.simplefilter("ignore", UserWarning)
            source, reference, blobs = fixture(extra=[("〜試験.xml", XML)])
        with self.assertRaisesRegex(ValueError, "duplicate entry"):
            resolve_ninjal(source, [reference], blobs)
        source, reference, blobs = fixture()
        blobs["archive.zip"] = b"invalid ZIP"
        source["snapshot"]["assets"]["archive.zip"]["sha256"] = hashlib.sha256(blobs["archive.zip"]).hexdigest()
        with self.assertRaisesRegex(ValueError, "valid archive"):
            resolve_ninjal(source, [reference], blobs)


if __name__ == "__main__":
    unittest.main()
