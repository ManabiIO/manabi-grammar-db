import copy
import gzip
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from build_grammar_supplement import project, project_answers, project_jmdict, project_wiktionary, talpco_example, validate
from content import ROOT, load_registry
from talpco_examples import cited_pair


class SupplementTests(unittest.TestCase):
    def setUp(self):
        self.rows = json.loads((ROOT / "references/supplement.json").read_text(encoding="utf-8"))

    def test_reviewed_registry_and_binding_isolation(self):
        validate(self.rows)
        wiki = load_registry(ROOT / "references/supplement-wiktionary.json")
        self.assertFalse(wiki["bindings"])
        refs = {key for r in self.rows for key in r["references"] if "wiktionary:" in key}
        self.assertEqual(refs, {r["id"] for r in wiki["references"]})
        self.assertEqual(len(refs), 24)
        with self.assertRaisesRegex(ValueError, "Stale"):
            project_wiktionary(wiki, [], None, True)

    def test_supplemental_variants_share_a_record_but_keep_both_citations(self):
        row = next(r for r in self.rows if r["id"] == 1047)
        source = dict(licenseURL="license", sourceURL="source", attributionURL="url", attribution="A")
        entries = [dict(referenceID=key, title=title, usage=title, usageNotes="X",
                        member=title + ".xml", sense=1)
                   for key, title in zip(row["references"], ["お～ください", "ご～ください"], strict=True)]
        result, = project(dict(source=source, entries=entries), [row])
        self.assertEqual(result["headword"], "お～ください")
        self.assertEqual(result["searchForms"], ["ご～ください"])
        self.assertEqual(result["summaryAttribution"]["notice"].count("用法 1"), 2)
        self.assertEqual(result["rules"], [])

    def test_selected_notes_stay_with_their_sense(self):
        row = next(r for r in self.rows if r["id"] == 1043)
        source = dict(licenseURL="license", sourceURL="source", attributionURL="url", attribution="A")
        entries = [dict(referenceID=key, title="T", usage=str(n), usageNotes="X" if n == 1 else "",
                        member="M.xml", sense=n) for n, key in enumerate(row["references"], 1)]
        result, = project(dict(source=source, entries=entries), [row])
        self.assertEqual(result["summary"], "1\nX\n\n2")
        entries[0]["usageNotes"] = ""
        with self.assertRaisesRegex(ValueError, "Missing selected"):
            project(dict(source=source, entries=entries), [row])

    def test_talpco_pairs_keep_both_citations_and_exact_utf8_range(self):
        row = next(r for r in self.rows if r["id"] == 1044)
        choice, = row["talpco"]
        pairs = {"2120": cited_pair("2120", 1, "X ていきます", "Y")}
        hit = talpco_example(choice, pairs)
        self.assertEqual((hit["english"], hit["translationOrigin"], hit["spans"]), ("Y", "human", [[1, 16]]))
        self.assertIn("/jpn/data_jpn.txt#L1", hit["attribution"]["sourceURL"])
        self.assertIn("/eng/data_eng.txt#L1", hit["attribution"]["translationURL"])
        for text in ("X", "ていきますていきます"):
            with self.assertRaisesRegex(ValueError, "ambiguous"):
                talpco_example(choice, {"2120": cited_pair("2120", 1, text, "Y")})
        for invalid in ([choice, choice], [dict(choice, english="Y")], [dict(choice, marker="")]):
            with self.assertRaisesRegex(ValueError, "TALPCo"):
                validate([dict(row, talpco=invalid)])

    def test_duplicate_id_or_reused_sense_rejected(self):
        for field in ("id", "references"):
            rows = copy.deepcopy(self.rows)
            rows[1][field] = rows[0][field]
            with self.assertRaisesRegex(ValueError, "duplicate"):
                validate(rows)

    def test_no_embedded_prose_or_unreviewed_link(self):
        row = self.rows[0]
        for changes in ({"summary": "X"}, {"guides": []},
                        {"guides": [{"name": "X", "url": "https://bunpro.jp.example.org/1"}]},
                        {"guides": [{"name": "X", "url": "https://example.org@bunpro.jp/1"}]}):
            with self.assertRaises(ValueError):
                validate([{**row, **changes}])

    def test_guide_text_fragments(self):
        row = self.rows[0]
        guide = row["guides"][0]
        base = guide["url"].split("#")[0]
        for fragment in (":text=one", ":~:text=", ":~:text=one&text=", ":~:text=one&typo=two"):
            with self.assertRaisesRegex(ValueError, "text fragment"):
                validate([{**row, "guides": [{**guide, "url": f"{base}#{fragment}"}]}])
        validate([{**row, "guides": [{**guide, "url": base + "#:~:text=one&text=two"}]}])

    def test_only_source_usages_in_selection_order(self):
        row = next(r for r in self.rows if r["id"] == 1019)
        source = dict(licenseURL="license", sourceURL="source", attributionURL="url", attribution="A")
        entries = [dict(referenceID=key, title="T", usage=str(n), member="M.xml", sense=n)
                   for n, key in enumerate(row["references"], 1)]
        result, = project(dict(source=source, entries=entries[::-1]), [row])
        self.assertEqual(result["summary"], "1\n\n2")
        self.assertEqual(result["summaryAttribution"]["notice"], "A\nM.xml · 用法 1\nM.xml · 用法 2")
        self.assertEqual(result["rules"], [])
        self.assertEqual(result["entries"], [])
        entries[0]["usage"] = ""
        with self.assertRaisesRegex(ValueError, "Missing published"):
            project(dict(source=source, entries=entries), [row])

    def test_variant_note_preserves_both_source_citations(self):
        row = dict(next(r for r in self.rows if r["id"] == 1041))
        row.pop("includeUsageNotes")
        source = dict(licenseURL="license", sourceURL="source", attributionURL="url", attribution="A")
        entries = [dict(referenceID=key, title="T", usage=text, member=f"{n}.xml", sense=2)
                   for n, (key, text) in enumerate(zip(row["references"], ["A", "A\nB"]))]
        result, = project(dict(source=source, entries=entries), [row])
        self.assertEqual(result["summary"], "A\nB")
        self.assertEqual(result["summaryAttribution"]["notice"], "A\n0.xml · 用法 2\n1.xml · 用法 2")
        self.assertIn("Omitted", result["summaryAttribution"]["modifications"])
        entries[1]["usage"] = "AB"
        result, = project(dict(source=source, entries=entries), [row])
        self.assertEqual(result["summary"], "A\n\nAB")

    def test_selected_answer_has_named_credit_and_revision(self):
        answers = load_registry(ROOT / "references/supplement-jlse.json")
        rows = [r for r in self.rows if r["references"][0].startswith("jlse:")]
        with patch("build_grammar_supplement.read_answer", return_value="0123456789" * 10):
            first, second = project_answers(answers, rows, None, True)
            self.assertEqual(first["summary"], ("0123456789" * 10)[36:90])
            self.assertEqual(second["summaryAttribution"]["credit"], "sundowner")
            self.assertEqual(first["summaryAttribution"]["evidenceURL"],
                             "https://japanese.stackexchange.com/revisions/93970/1")
            rows[0]["slice"] = [0, 101]
            with self.assertRaisesRegex(ValueError, "Invalid answer selection"):
                project_answers(answers, rows, None, True)

    def test_independent_senses_of_one_jmdict_entry(self):
        rows = [row for row in self.rows if row["id"] in (1206, 1207, 1208)]
        xml = "<JMdict><entry><ent_seq>1002980</ent_seq>" + "".join(
            f"<sense><gloss>{i}</gloss></sense>" for i in range(1, 10)) + "</entry></JMdict>"
        with tempfile.TemporaryDirectory() as folder:
            archive = Path(folder) / "JMdict_e.gz"
            archive.write_bytes(gzip.compress(xml.encode()))
            digest = hashlib.sha256(archive.read_bytes()).hexdigest()
            with patch("build_grammar_supplement.JMDICT_SHA256", digest):
                result = project_jmdict(archive, rows[::-1])
                self.assertEqual([x["summary"] for x in result], ["7", "8", "9"])
                for row, index in zip(result, (7, 8, 9)):
                    self.assertIn(f"sense {index}.", row["summaryAttribution"]["notice"])
                with self.assertRaisesRegex(ValueError, "Invalid JMdict selection"):
                    project_jmdict(archive, rows + rows)
                with self.assertRaisesRegex(ValueError, "Missing JMdict sense"):
                    project_jmdict(archive, [{"references": ["jmdict:1002980.10"]}])

    def test_wrong_jmdict_snapshot_rejected_before_parsing(self):
        with tempfile.TemporaryDirectory() as folder:
            archive = Path(folder) / "JMdict_e.gz"
            archive.write_bytes(b"wrong")
            with self.assertRaisesRegex(ValueError, "2026-12-25"):
                project_jmdict(archive, [])
