import copy
import hashlib
from pathlib import Path
import tempfile
import unittest

from build_ninjal_catalog import ARCHIVE, apply_reviews, bind, build_catalog, formation_segments, resolve_links, senses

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

        self.assertEqual([r["resolution"] for r in entry["relationships"]],
                         ["unique-label", "ambiguous", "unique-label", "unmatched"])
        self.assertEqual(entry["relationships"][1]["candidateReferenceIDs"], ["c", "c2"])
        self.assertEqual(entry["relationships"][3]["candidateReferenceIDs"], [])

    def test_formations_preserve_positions_and_expose_only_plain_text_runs(self):
        self.assertEqual(self.entry["formationSegments"], [[{"text": "N", "strikethrough": False}]])
        self.assertEqual(formation_segments("id", ""), [])
        self.assertEqual(formation_segments("id", "V<s>A</s>＋B<s>C</s/>"), [
            {"text": "V", "strikethrough": False}, {"text": "A", "strikethrough": True},
            {"text": "＋B", "strikethrough": False}, {"text": "C", "strikethrough": True}])
        for damaged in ("<s>A", "A</s>", "<s></s>", "<b>B</b>", "<s><s>A</s></s>"):
            with self.subTest(damaged=damaged), self.assertRaisesRegex(ValueError, "markup"):
                formation_segments("id", damaged)
        text = "Ｖ<s>ます</s/>＋ようがない"
        self.assertIsNone(formation_segments("ninjal:9c77ce8f88e46c3d.1", text))
        self.assertEqual(formation_segments("another", text)[1], {"text": "ます", "strikethrough": True})

    def test_reciprocal_resolution_requires_unique_senses_in_both_directions(self):
        def entry(key, title, category, label, kind="similar"):
            return dict(referenceID=key, title=title, member=title + ".xml", category=category,
                        relationships=[dict(kind=kind, label=label, position=0)])
        a = entry("a", "～甲", "x", "～乙")
        b = entry("b", "〜乙", "x", "〜甲")
        c = entry("c", "〜乙", "y", "〜甲")
        resolve_links([a, b, c])
        link, = a["relationships"]
        self.assertEqual(link["candidateReferenceIDs"], ["b", "c"])
        self.assertEqual(link["resolution"], "reciprocal-category")
        self.assertEqual(link["targetReferenceID"], "b")
        for other in ([a, b, c, dict(a, referenceID="a2")], [a, b, c, dict(b, referenceID="b2")],
                      [a, dict(b, relationships=[]), c], [a, dict(b, category="x｜y"), c],
                      [a, entry("b", "〜乙", "x", "〜甲", "contrasting"), c]):
            with self.subTest(entries=other):
                resolve_links(other)
                self.assertIsNone(link["targetReferenceID"])
                self.assertEqual(link["resolution"], "ambiguous")

    def test_reviews_only_select_known_candidates_at_the_exact_source_position(self):
        key = self.entry["referenceID"] + "/similar/1"
        targets = [{"title": "〜丙", "member": "〜丙.xml", "referenceID": i, "relationships": []}
                   for i in ("c", "c2")]
        resolve_links([self.entry, *targets])
        reviews = dict(sourceID="ninjal", archiveSHA256=ARCHIVE, reviewedAt="2026-12-12", targets={key: "c2"})
        for changes in (dict(archiveSHA256="wrong"), dict(targets={key: "x"}),
                        dict(targets={key.replace("similar", "contrasting"): "c2"}),
                        dict(targets={key[:-1] + "0": "c2"})):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                apply_reviews([self.entry], {**reviews, **changes})
        apply_reviews([self.entry], reviews)
        link = self.entry["relationships"][1]
        self.assertEqual(link["candidateReferenceIDs"], ["c", "c2"])
        self.assertEqual((link["resolution"], link["targetReferenceID"], link["reviewedAt"]),
                         ("reviewed-sense", "c2", reviews["reviewedAt"]))
        with self.assertRaises(ValueError):
            apply_reviews([self.entry], reviews)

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
