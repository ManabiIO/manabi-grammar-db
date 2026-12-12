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

    def test_polite_counterpart_needs_explicit_usage_and_both_categories(self):
        def check(usage="「～（よ）うか」の丁寧体として", category="offer", duplicate=False):
            origin = dict(self.entry, category=category, relationships=[
                dict(kind="similar", position=1, label="～うか・ようか")])
            other = dict(self.entry, title="～ましょうか", member="～ましょうか.xml", category="offer",
                         referenceID="b", usage=usage, relationships=[])
            entries = [origin, other, dict(other, referenceID="c", category="offer" if duplicate else "invite")]
            resolve_links(entries)
            key = origin["referenceID"] + "/similar/1"
            review = dict(label="～うか・ようか", via="politeForm", title=other["title"],
                          originCategory="offer", targetCategory="offer", targets=["b"])
            apply_reviews(entries, dict(sourceID="ninjal", archiveSHA256=ARCHIVE, reviewedAt="2026-12-12",
                                        targets={}, forms={key: review}))
            return origin["relationships"][0]

        link = check()
        self.assertEqual((link["targetReferenceID"], link["label"]), ("b", "～うか・ようか"))
        for changes in (dict(usage="「〜（よ）うか」"), dict(category="invite"), dict(duplicate=True)):
            with self.assertRaisesRegex(ValueError, "form review"):
                check(**changes)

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

    def test_grouped_labels_require_all_destinations_in_source_order(self):
        def check(targets, label="～乙・〜丙", duplicate=False):
            a = dict(self.entry, relationships=[dict(kind="similar", position=0, label=label)])
            entries = [a, dict(self.entry, referenceID="c", title="～丙", relationships=[]),
                       dict(self.entry, referenceID="b", title="～乙", relationships=[])]
            if duplicate:
                entries.append(dict(entries[1], referenceID="c2"))
            resolve_links(entries)
            key = a["referenceID"] + "/similar/0"
            review = dict(label="～乙・〜丙", via="group", targets=targets)
            apply_reviews(entries, dict(sourceID="ninjal", archiveSHA256=ARCHIVE, reviewedAt="2026-12-12",
                                        targets={}, forms={key: review}))
            return a["relationships"][0]

        link = check(["b", "c"])
        self.assertEqual(link["resolution"], "reviewed-group")
        self.assertEqual(link["targetReferenceIDs"], ["b", "c"])
        self.assertEqual(link["candidateReferenceIDs"], ["b", "c"])
        self.assertIsNone(link["targetReferenceID"])
        for ids in (["b"], ["c", "b"], ["b", "b"], []):
            with self.subTest(ids=ids), self.assertRaises(ValueError):
                check(ids)
        with self.assertRaises(ValueError):
            check(["b", "c"], label="～乙・～丁")
        with self.assertRaises(ValueError):
            check(["b", "c"], duplicate=True)

    def test_group_of_senses_requires_complete_publisher_evidence(self):
        def resolve(via="reciprocalSenses", *, targets=("b", "c"), reverse="similar",
                    note="事実でも仮定のことでも", category="条件｜逆接確定"):
            a = dict(self.entry, usageNotes=note, relationships=[dict(kind="similar", position=0, label="～乙")])
            b = dict(self.entry, referenceID="b", title="～乙", member="～乙.xml", category="条件｜逆接仮定",
                     relationships=[dict(kind="similar", position=0, label="〜甲")])
            c = dict(b, referenceID="c", category=category, relationships=[dict(kind=reverse, position=0, label="〜甲")])
            entries = [a, b, c]
            resolve_links(entries)
            key = a["referenceID"] + "/similar/0"
            review = dict(label="～乙", via=via, targets=list(targets))
            apply_reviews(entries, dict(sourceID="ninjal", archiveSHA256=ARCHIVE, reviewedAt="2026-12-12",
                                        targets={}, forms={key: review}))
            return a["relationships"][0]

        for via in ["reciprocalSenses", "usageSenses"]:
            link = resolve(via)
            self.assertEqual(link["resolution"], "reviewed-group")
            self.assertEqual(link["targetReferenceIDs"], ["b", "c"])
            self.assertEqual(link["candidateReferenceIDs"], ["b", "c"])
            self.assertIsNone(link["targetReferenceID"])
            for targets in [("c", "b"), ("b",), ("c", "c")]:
                with self.assertRaises(ValueError):
                    resolve(via, targets=targets)
        with self.assertRaises(ValueError):
            resolve(reverse="contrasting")
        with self.assertRaises(ValueError):
            resolve("usageSenses", note="")
        with self.assertRaises(ValueError):
            resolve("usageSenses", category="条件｜逆接仮定")

    def test_alternative_form_requires_independent_comparison_to_expanded_form(self):
        e = dict(self.entry, relationships=[dict(kind="similar", position=0, label="～乙"),
                                           dict(kind="similar", position=1, label="～丙")])
        b = dict(self.entry, referenceID="b", title="～乙", alternativeForm="〜丁、〜丙", relationships=[])
        key = e["referenceID"] + "/similar/1"
        review = dict(label="～丙", via="alternativeForm", targets=["b"])
        reviews = dict(sourceID="ninjal", archiveSHA256=ARCHIVE, reviewedAt="2026-12-12",
                       targets={}, forms={key: review})
        resolve_links([e, b])
        apply_reviews([e, b], reviews)
        self.assertEqual(e["relationships"][1]["targetReferenceID"], "b")
        self.assertEqual(e["relationships"][1]["resolution"], "reviewed-form")
        e["relationships"][0]["kind"] = "contrasting"
        resolve_links([e, b])
        with self.assertRaises(ValueError):
            apply_reviews([e, b], reviews)

    def test_pinned_title_requires_a_unique_supported_sense(self):
        def check(*, via="reciprocalTitle", category="x", title="～が最後", formation="Vたが最後",
                  back="～たら最後", kind="similar", duplicate=False):
            a = dict(self.entry, title="～たら最後", category="x", relationships=[
                dict(kind="similar", position=0, label="～たが最後")])
            b = dict(self.entry, title=title, referenceID="b", category=category, formations=[formation],
                     relationships=[dict(kind=kind, position=0, label=back)])
            entries = [a, b]
            if duplicate:
                entries.append(dict(copy.deepcopy(b), referenceID="c"))
            key = a["referenceID"] + "/similar/0"
            review = dict(via=via, label="～たが最後", title="～が最後", formation="Vたが最後", targets=["b"])
            resolve_links(entries)
            apply_reviews(entries, dict(sourceID="ninjal", archiveSHA256=ARCHIVE, reviewedAt="2026-12-12",
                                        targets={}, forms={key: review}))
            return a["relationships"][0]

        self.assertEqual(check()["targetReferenceID"], "b")
        self.assertEqual(check(via="formation", back="〜丁")["targetReferenceID"], "b")
        for changes in (dict(category="y"), dict(back="〜丁"), dict(kind="contrasting"), dict(title="〜丁"),
                        dict(formation="Vる"), dict(duplicate=True), dict(via="formation", formation="Vる")):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                check(**changes)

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
