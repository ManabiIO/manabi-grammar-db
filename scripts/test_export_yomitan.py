import json
import tempfile
import unittest
import zipfile
from pathlib import Path

from content import ROOT, load_yaml
from export_yomitan import (
    _example_credit,
    build_yomitan_entries,
    export_yomitan_zip,
    extract_lookup_terms,
    load_enrichment_file,
)


class ExportYomitanTests(unittest.TestCase):
    def test_extract_lookup_terms_handles_variants_parentheses_and_punctuation(self):
        self.assertEqual(
            extract_lookup_terms("途端（に）"),
            ["途端に", "途端"],
        )
        self.assertEqual(
            extract_lookup_terms("(よ)うが, (よ)うと　ようが　ようと"),
            ["ようが", "うが", "ようと", "うと"],
        )
        self.assertIn("について", extract_lookup_terms("〜について"))
        self.assertIn("方", extract_lookup_terms("-方"))
        self.assertIn("出す", extract_lookup_terms("stem + 出す"))
        self.assertEqual(extract_lookup_terms("不調法or無調法"), ["不調法", "無調法"])
        self.assertEqual(extract_lookup_terms("まえde-ni-mae"), ["まえ"])
        terms = extract_lookup_terms("にしろ; にせ(も)よ; にしても")
        for expected in ("にしろ", "にせもよ", "にせよ", "にしても"):
            self.assertIn(expected, terms)

    def test_refuses_private_matching_fields(self):
        row = (
            "ja",
            "について",
            1,
            {
                "ruleID": "grammar.ja.source.takoboto.1305",
                "pattern": {"version": 4},
                "info": {"en": {"Guides": []}},
            },
        )
        with self.assertRaises(ValueError):
            build_yomitan_entries([row])

    def test_builds_valid_structured_content_entries(self):
        rows = [
            (
                "ja",
                "について",
                1,
                {
                    "ruleID": "grammar.ja.source.takoboto.1305",
                    "info": {
                        "en": {
                            "Guides": [
                                {"name": "Example Guide", "url": "https://example.com/nitsuite"}
                            ]
                        }
                    },
                    "exampleSentences": [
                        {
                            "sentence": "日本の歴史について話した。",
                            "translations": {"en": "We talked about Japanese history."},
                        }
                    ],
                    "referenceBindings": [],
                },
            )
        ]
        entries = build_yomitan_entries(
            rows,
            enrichment_by_rule={
                "grammar.ja.source.takoboto.1305": {
                    "meaning": "about; concerning; regarding",
                    "levelLabel": "JLPT N3",
                }
            },
        )
        self.assertEqual(len(entries), 1)
        term, reading, def_tags, rules, score, defs, seq, term_tags = entries[0]
        self.assertEqual(term, "について")
        self.assertEqual(reading, "")
        self.assertEqual(def_tags, "grammar N3")
        self.assertEqual(rules, "")
        self.assertGreater(score, 0)
        self.assertEqual(seq, 1)
        self.assertEqual(term_tags, "grammar")
        self.assertEqual(defs[0]["type"], "structured-content")
        rendered = json.dumps(defs[0], ensure_ascii=False)
        self.assertIn("about; concerning; regarding", rendered)
        self.assertIn("日本の歴史について話した。", rendered)
        self.assertIn("https://manabi.io/en/grammar/ja/", rendered)

    def test_full_export_zip_is_valid_and_deterministic(self):
        with tempfile.TemporaryDirectory() as tmp:
            out1 = Path(tmp) / "dict1.zip"
            out2 = Path(tmp) / "dict2.zip"
            s1 = export_yomitan_zip(out1, revision="test-rev")
            s2 = export_yomitan_zip(out2, revision="test-rev")
            self.assertEqual(out1.read_bytes(), out2.read_bytes())
            self.assertGreater(s1["publicRows"], 600)
            self.assertGreater(s1["termEntries"], 600)
            self.assertEqual(s1["zipBytes"], s2["zipBytes"])
            with zipfile.ZipFile(out1) as zf:
                names = set(zf.namelist())
                self.assertIn("index.json", names)
                self.assertIn("tag_bank_1.json", names)
                self.assertIn("term_bank_1.json", names)
                idx = json.loads(zf.read("index.json"))
                self.assertEqual(idx["format"], 3)
                self.assertEqual(idx["revision"], "test-rev")
                self.assertEqual(idx["sourceLanguage"], "ja")
                bank = json.loads(zf.read("term_bank_1.json"))
                self.assertEqual(len(bank), s1["termEntries"])
                self.assertEqual(len({e[6] for e in bank}), s1["publicRows"])
                self.assertTrue({"〜つ〜つ", "も〜ば", "も〜ば〜も"}.issubset(e[0] for e in bank))
                # A single term can appear under aliases. Check individual list items, not the ZIP index.
                examples = {}
                for entry in bank:
                    for block in entry[5][0]["content"]:
                        if block.get("tag") == "ul":
                            for li in block["content"]:
                                line = li["content"]
                                examples[line[0]["content"]] = line
                for filename in ("〜かな", "てもいいですか", "たものだ"):
                    data = load_yaml((ROOT / f"grammar-ja/{filename}.yaml").read_text())
                    for example in data["exampleSentences"][:3]:
                        line = examples[example["sentence"]]
                        self.assertEqual(line[1]["content"], example["translations"]["en"])
                        self.assertEqual(line[-1]["tag"], "details")
                        self.assertEqual(line[-1]["content"][0]["tag"], "summary")
                        prov = example["provenance"]
                        notes = [node["content"] for node in line[-1]["content"][2:]]
                        links = {link["href"] for link in line[-1]["content"][1]["content"] if isinstance(link, dict)}
                        self.assertIn(prov["license"]["url"], links)
                        if "attribution" in prov:
                            self.assertIn(prov["attribution"], notes)
                        for field in ("original", "translation"):
                            if field in prov:
                                self.assertIn(prov[field]["url"], links)
                all_credits = [line[-1] for line in examples.values()]
                self.assertTrue(any("NICT Kyoto" in c["content"][0]["content"] and
                                    any("copyright (c) 2010" in n["content"] for n in c["content"][2:])
                                    for c in all_credits if c.get("tag") == "details"))
                for entry in bank:
                    self.assertEqual(len(entry), 8)
                    self.assertIsInstance(entry[0], str)
                    self.assertTrue(entry[0])
                    self.assertNotRegex(entry[0], r"[A-Za-z0-9()（）\[\]「」]")
                    self.assertEqual(entry[5][0]["type"], "structured-content")

    def test_legacy_source_and_untrusted_links(self):
        url = "https://example.org/credit"
        self.assertEqual(_example_credit({"sourceUrl": url}), {"tag": "a", "href": url, "content": "Source"})
        for bad in ["javascript:alert(1)", "https://user@example.org", "https://bad path", "https://"]:
            self.assertIsNone(_example_credit({"sourceUrl": bad}))

    def test_enrichment_file_and_privacy_guard(self):
        with tempfile.TemporaryDirectory() as tmp:
            enrich_path = Path(tmp) / "enrichment.json"
            enrich_path.write_text(
                json.dumps(
                    {
                        "attributions": ["JGram via Takoboto (CC-BY-SA-2.0)."],
                        "byRuleID": {
                            "grammar.ja.source.takoboto.1216": {
                                "meaning": "because; since",
                                "levelLabel": "JLPT N5",
                                "formations": ["Clause + から"],
                                "examples": [
                                    {
                                        "sentence": "雨が降っているから行かない。",
                                        "translations": {"en": "Because it is raining, I won't go."},
                                    }
                                ],
                            }
                        },
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            by_rule, attributions = load_enrichment_file(enrich_path)
            self.assertEqual(attributions, ["JGram via Takoboto (CC-BY-SA-2.0)."])
            out_zip = Path(tmp) / "enriched.zip"
            export_yomitan_zip(
                out_zip,
                revision="enriched-rev",
                enrichment_by_rule=by_rule,
                extra_attributions=attributions,
            )
            with zipfile.ZipFile(out_zip) as zf:
                idx = json.loads(zf.read("index.json"))
                self.assertIn("JGram via Takoboto (CC-BY-SA-2.0).", idx["attribution"])
                bank = json.loads(zf.read("term_bank_1.json"))
                kara = [e for e in bank if e[0] == "から" and "because; since" in json.dumps(e[5], ensure_ascii=False)]
                self.assertTrue(kara)
                self.assertIn("N5", kara[0][2])
                self.assertIn("Formation: ", json.dumps(kara[0][5], ensure_ascii=False))

            bad_path = Path(tmp) / "bad.json"
            bad_path.write_text(
                json.dumps({"byRuleID": {"grammar.ja.x": {"pattern": {"version": 4}}}}),
                encoding="utf-8",
            )
            with self.assertRaises(ValueError):
                load_enrichment_file(bad_path)

    def test_more_examples_and_guides_survive_in_expandable_sections(self):
        data = load_yaml((ROOT / "grammar-ja/あいだに.yaml").read_text())
        items = data["exampleSentences"]
        self.assertGreater(len(items), 3)
        guides = [{"name": str(i), "url": f"https://example.org/#{i}"} for i in range(5)]
        data["info"] = {"en": {"Guides": guides}}
        entry = build_yomitan_entries([("ja", "あいだに", 1, data)])[0]
        blocks = entry[5][0]["content"]
        visible, = [b["content"] for b in blocks if b["tag"] == "ul"]
        extra, links = [b["content"] for b in blocks if b["tag"] == "details"]
        self.assertEqual(len(visible), 3)
        lines = visible + extra[1]["content"]
        self.assertEqual([li["content"][0]["content"] for li in lines], [i["sentence"] for i in items])
        self.assertTrue(all(li["content"][-1]["tag"] == "details" for li in lines))
        self.assertEqual([n["content"]["href"] for n in links[1:]], [g["url"] for g in guides[3:]])

    def test_no_single_char_fragments_from_multipart_headwords(self):
        for headword in ("〜つ〜つ", "も〜ば", "も〜ば〜も"):
            self.assertEqual(extract_lookup_terms(headword), [headword])
        self.assertNotIn("か", extract_lookup_terms("か〜ないかのうちに"))
        self.assertNotIn("に", extract_lookup_terms("あまりの〜に"))
        self.assertNotIn("も", extract_lookup_terms("今ごろになって〜も"))
        self.assertNotIn("つ", extract_lookup_terms("〜つ〜つ"))
        self.assertNotIn("も", extract_lookup_terms("だけでなく〜も"))
        self.assertNotIn("い", extract_lookup_terms("〜だい", reference_aliases=["い", "だい"]))
        self.assertIn("は", extract_lookup_terms("〜は"))
        self.assertIn("が", extract_lookup_terms("が"))


if __name__ == "__main__":
    unittest.main()
