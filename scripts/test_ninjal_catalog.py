import copy
import hashlib
from pathlib import Path
import tempfile
import unittest

from build_ninjal_catalog import bind, build_catalog, resolve_links, senses

# Synthetic markup for field handling only.
BODY = """<Entry><SentencePattern>～〓甲〔こう〕</SentencePattern><Reading>～こう</Reading>
<GeneralExplanation/><Sense><SenceCategory/><Level>3</Level><Usage>A&#10;B</Usage>
<UsageNotes>C</UsageNotes><Style/><CommonlyUsedWordsTogether/><Orthography/><AlternativeForm/>
<SimilarExpressions>～乙、～丙、～乙</SimilarExpressions><ContrastingExpression>～丁</ContrastingExpression>
<Connection><ConnectionType>N</ConnectionType><ExampleSet><Example>EXCLUDED</Example>
</ExampleSet></Connection></Sense></Entry>""".encode()


class NinjalTests(unittest.TestCase):
    def setUp(self):
        self.entry, = senses("〜甲.xml", BODY)

    def test_extraction_and_distinct_comparisons(self):
        entry = self.entry
        self.assertEqual(entry["memberSHA256"], hashlib.sha256(BODY).hexdigest())
        self.assertEqual((entry["title"], entry["usage"], entry["formations"]), ("～甲", "A\nB", ["N"]))
        self.assertNotIn("EXCLUDED", str(entry))
        self.assertNotIn("jlpt", str(entry).lower())
        targets = [dict(title="〜" + t, member="〜" + t + ".xml", referenceID=i, relationships=[])
                   for t, i in [("乙", "b"), ("丙", "c"), ("丙", "c2")]]
        resolve_links([entry, *targets])
        self.assertEqual([(r["kind"], r["position"], r["targetReferenceID"]) for r in entry["relationships"]],
                         [("similar", 0, "b"), ("similar", 1, None), ("similar", 2, "b"), ("contrasting", 0, None)])

    def test_member_sense_and_rule_have_to_agree(self):
        e = self.entry
        ref = {k: e[k] for k in ("title", "member", "memberSHA256", "sense")}
        ref.update(id=e["referenceID"], sourceID="ninjal", reviewedAt="2026-12-12")
        rows = [("ja", "甲", 1, {"ruleID": "grammar.ja.test", "ruleVersion": 3,
                "referenceBindings": [{"readerLanguage": "en", "references": [ref["id"]]}]})]
        for change in ({"sense": 2}, {"member": "other.xml"}, {"memberSHA256": "0" * 64}, {"title": "乙"}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                bind([e], {"references": [{**ref, **change}]}, rows)
        with self.assertRaises(ValueError):
            bind([e], {"references": [ref]}, [])
        with self.assertRaises(ValueError):
            bind([e, copy.deepcopy(e)], {"references": [ref]}, rows)
        bind([e], {"references": [ref]}, rows)
        self.assertEqual(e["bindings"][0]["ruleVersion"], 3)

    def test_corrupt_archive_rejected_before_xml_parsing(self):
        with tempfile.TemporaryDirectory() as d:
            path = Path(d).resolve() / "input.zip"
            path.write_bytes(b"invalid")
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                build_catalog(path)

    def test_damaged_annotated_text_is_rejected(self):
        for invalid in [BODY.replace("〔こう〕".encode(), b""), BODY.replace(b"A&#10;B", b""),
                        BODY.replace(b"<Level>", b"<Level/><Level>")]:
            with self.assertRaises(ValueError):
                list(senses("test.xml", invalid))
