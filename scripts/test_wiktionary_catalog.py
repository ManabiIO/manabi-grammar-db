import hashlib
from io import BytesIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from build_wiktionary_catalog import (
    build_catalog, catalog_entry, read_revision, select_definition, select_examples, select_usage_notes,
)
from content import ROOT, load_registry


class WiktionaryCatalogTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.body = ("==Japanese==\n===Particle===\n# first\n#: ignored\n"
                     "## {{ng|[[token|label]]}}\n## {{n-g|last!}}\n===Other===\n# ignored")
        self.selector = {"sectionPath": ["Japanese", "Particle"], "definitionPath": [1, 1]}
        self.ref = {"pageID": 123, "pageTitle": "が", "revision": 456,
                    "wikitextSHA256": hashlib.sha256(self.body.encode()).hexdigest()}

    def test_english_numbering_includes_unspaced_definitions_but_never_quotes_or_examples(self):
        body = ("==Japanese==\n===Particle===\n#{{ng|first}}\n#: example\n##* quotation\n"
                "##: nested example\n# {{ng|second}}\n##third")
        for path, expected in (([1], "First."), ([2], "Second."), ([2, 1], "Third.")):
            self.assertEqual(select_definition(body, {**self.selector, "definitionPath": path}), expected)
        with self.assertRaisesRegex(ValueError, "exactly one"):
            select_definition(body, self.selector)

    def test_examples_stay_with_the_numbered_sense_and_keep_published_english(self):
        lead = "==Japanese==\n===Particle===\n#A\n## B\n"
        first = "##: {{ja-usex|[[甲#Verb 2|甲%乙]] '''丙'''。|こう%おつ へい。|'''Don't''' [[skip]] it.}}"
        second = "##: {{ja-usex-inline|甲！|A!}}"
        body = lead + first + "\n" + second + "\n## C\n" + first
        select = {**self.selector, "exampleLines": [5, 6]}
        pairs = select_examples(body, select)
        self.assertEqual(pairs, [
            {"line": 5, "sentence": "甲乙丙。", "translations": {"en": "Don't skip it."},
             "translationOrigin": "source-unknown"},
            {"line": 6, "sentence": "甲！", "translations": {"en": "A!"},
             "translationOrigin": "source-unknown"},
        ])
        self.assertEqual(select_examples(body, self.selector), [])
        self.assertEqual(select_examples(body, {**select, "exampleLines": [6]}), pairs[1:])
        for lines in ([8], [6, 5], [5, 5], [True], [5, 9], [0], [], "5"):
            with self.subTest(lines=lines), self.assertRaises(ValueError):
                select_examples(body, {**select, "exampleLines": lines})
        with self.assertRaises(ValueError):
            select_examples(body, select, "ja")
        for marker in ("#:", "###:", "##*:", "##*", "*:", "##: {{quote-book|"):
            with self.subTest(marker=marker), self.assertRaises(ValueError):
                select_examples(body.replace("##:", marker, 1), {**select, "exampleLines": [6]})

    def test_examples_may_follow_one_same_depth_synonym_declaration(self):
        body = "==Japanese==\n===Particle===\n# A\n## B\n%s\n##: {{ja-usex|甲|A}}"
        select = {**self.selector, "exampleLines": [6]}
        for term in ("##: {{synonyms|ja|甲|tr=a}}", "##: {{syn|ja|甲<t:a>}}"):
            self.assertEqual(select_examples(body % term, select)[0]["line"], 6)
        for term in ("#: {{syn|ja|乙}}", "##: {{syn|en|A}}", "##: {{syn|ja|乙|ref=url}}",
                     "##: {{syn|ja|乙}} other", "##: {{syn|ja|乙}}\n##: {{syn|ja|甲}}"):
            with self.subTest(term=term), self.assertRaises(ValueError):
                select_examples(body % term, {**select, "exampleLines": [6 + term.count("\n")]})

    def test_examples_reject_quotation_metadata_extra_arguments_and_unsupported_markup(self):
        body = "==Japanese==\n===Particle===\n# A\n## B\n##: {{ja-usex|%s}}"
        select = {**self.selector, "exampleLines": [5]}
        for raw in ("甲", "甲|こう", "甲|A|ref=book", "甲|こう|A|B", "甲|{{q|A}}", "甲|<ref>A</ref>",
                    "甲|[[File:A|B]]", "甲|[[a#b]]", "甲|'''A", "甲|A\\nB", "甲|AI translation: A",
                    "甲|A|B", "甲|[https://example.org A]", "A|B", "甲|", "甲|a=1"):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                select_examples(body % raw, select)

    def test_only_selected_usage_notes_from_the_matching_section(self):
        body = ("==Japanese==\n===Particle===\n# A\n====Usage notes====\n"
                "* {{ja-r|に}} and {{l|ja|へ|tr=e}}.\n*: Example.\n"
                "See {{ja-r|連%体%形|れん%たい%けい}} and [[term]]s.\n"
                "===Noun===\n====Usage notes====\n* B.")
        selector = {**self.selector, "usageLines": [5, 7]}
        self.assertEqual(select_usage_notes(body, selector),
                         [{"line": 5, "text": "に and へ (e)."}, {"line": 7, "text": "See 連体形 (れんたいけい) and terms."}])
        self.assertEqual(select_usage_notes(body, self.selector), [])
        for lines in ([], [0], [True], [5, 5], [7, 5], [6], [10], [11], [5, 10], "5"):
            with self.subTest(lines=lines), self.assertRaises(ValueError):
                select_usage_notes(body, {**selector, "usageLines": lines})
        with self.assertRaises(ValueError):
            select_usage_notes(body, selector, "ja")
        for bad in ("* See below:", "#* Quote.", "* A <ref>x</ref>.", "* {{ja-r|字|id=1}}.",
                    "* {{m|en|x}}.", "* [[File:image]].", "* [https://example.com link].", "* {{ja-usex|字}}."):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                select_usage_notes(body.replace("See {{ja-r|連%体%形|れん%たい%けい}} and [[term]]s.", bad), selector)

    def test_usage_preserves_a_bold_japanese_term_without_its_markup(self):
        body = "==Japanese==\n===Particle===\n# A\n====Usage notes====\n* A '''{{lang|ja|甲}}''' B."
        selector = {**self.selector, "usageLines": [5]}
        self.assertEqual(select_usage_notes(body, selector), [{"line": 5, "text": "A 甲 B."}])
        with self.assertRaisesRegex(ValueError, "Unsupported"):
            select_usage_notes(body.replace("甲}}'''", "甲}}''"), selector)

    def test_distinct_japanese_lexical_sections(self):
        body = ("=={{L|ja}}==\n==={{noun}}：波===\n#甲\n==={{noun}}：並===\n#乙\n"
                "==={{etym}}1===\n===={{adverb}}====\n#丙\n==={{adj}}===\n#丁")
        for path, expected in [(["名詞：並"], "乙"), (["語源1", "副詞"], "丙"), (["形容詞"], "丁")]:
            selector = {"sectionPath": ["日本語", *path], "definitionPath": [1]}
            self.assertEqual(select_definition(body, selector, "ja"), expected)

    def test_japanese_headings_nested_senses_and_quotations(self):
        selector = {"sectionPath": ["日本語", "助詞"], "definitionPath": [2, 1]}
        body = ("=={{ja}}==\n==={{parti}}===\n#甲\n#*引用\n# 乙\n##:用例\n##*引用\n"
                "##[[語|ことば]]、[[字]]。\n=={{ojp}}==\n===助詞===\n#丙\n#丁\n##古語")
        for header in ["日本語", "{{ja}}", "{{L|ja}}"]:
            text = body.replace("{{ja}}", header)
            self.assertEqual(select_definition(text, selector, "ja"), "ことば、字。")
        padded = body.replace("=={{ja}}==", "=={{ja}}== ").replace("==={{parti}}===", "==={{parti}}===\t")
        self.assertEqual(select_definition(padded, selector, "ja"), "ことば、字。")
        with self.assertRaisesRegex(ValueError, "exactly one"):
            select_definition(body + "\n" + padded, selector, "ja")
        linked = body.replace("[[語|ことば]]、[[字]]。", "'''[[だ]]'''")
        self.assertEqual(select_definition(linked, selector, "ja"), "だ")
        with self.assertRaises(ValueError):
            select_definition(linked.replace("[[だ]]", "[[w:だ]]"), selector, "ja")
        classical = {**selector, "sectionPath": ["古典日本語", "助詞"]}
        self.assertEqual(select_definition(body, classical, "ja"), "古語")
        marked = body.replace("[[語|ことば]]、[[字]]。", "'''あ'''{{ふりがな|字|じ}}")
        self.assertEqual(select_definition(marked, selector, "ja"), "あ字（じ）")
        for bad in ("{{ふりがな|字|じ|語}}", "'''あ", "''あ''", "{{タグ|ja}}", "[[w:語|語]]", "[[語#名詞]]", "[[字|語|言葉]]",
                    "語<ref>出典</ref>", "[[語|[[字]]]]", "語&amp;", "https://example.org"):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                select_definition(body.replace("[[語|ことば]]、[[字]]。", bad), selector, "ja")
        with self.assertRaises(ValueError):
            select_definition(body, selector)
        with self.assertRaises(ValueError):
            select_definition(body + "\n" + body, selector, "ja")
        with self.assertRaises(ValueError):
            select_definition(body, self.selector, "ja")

    def test_reviewed_dialect_labels_and_lexical_relations(self):
        for raw, expected in (
            ("{{lb|ja|Kansai|final particle}} {{ng|emphasis}}", "(Kansai, final particle) Emphasis."),
            ("{{lb|ja|informal}} {{contraction of|ja|[[て]][[おる]]|tr=-te oru}}",
             "(informal) Contraction of ておる (-te oru)."),
            ("{{syn of|ja|じゃない|tr=ja nai|t=not be|pos=negative copula}}",
             "Synonym of じゃない (ja nai, “not be”, negative copula)."),
            ("{{lb|ja|attaches to verbs in {{ja-lg|ren'yōkei}}}} [[intensively]]",
             "(attaches to verbs in ren'yōkei) Intensively."),
        ):
            with self.subTest(raw=raw):
                text = f"==Japanese==\n===Suffix===\n# {raw}"
                selector = {"sectionPath": ["Japanese", "Suffix"], "definitionPath": [1]}
                self.assertEqual(select_definition(text, selector), expected)
        for raw in ("{{contraction of|ja|甲|tr=ko}}", "{{syn of|ja|甲|tr=ko}}", "''unknown markup''"):
            with self.subTest(raw=raw), self.assertRaises(ValueError):
                select_definition(f"==Japanese==\n===Suffix===\n# {raw}", selector)

    def test_japanese_supplement_definition_markup(self):
        selector = {"sectionPath": ["日本語", "接尾辞：毎"], "definitionPath": [1]}
        text = ("=={{ja}}==\n==={{suffix}}：毎===\n"
                "#{{おくりがな2|限|かぎ|る|かぎる}}。{{おくりがな3|繰|く|り|返|かえ|す|くりかえす}}。")
        self.assertEqual(select_definition(text, selector, "ja"), "限（かぎ）る。繰（く）り返（かえ）す。")

        selector = {"sectionPath": ["日本語", "助動詞"], "definitionPath": [1]}
        text = ("=={{ja}}==\n==={{auxverb}}===\n"
                "（主に関西）～[[ない]]<br>　語源：「甲」と同じく、「乙」の転。")
        self.assertEqual(select_definition(
            text.replace("「甲」と同じく、", "「[[へん]]」と同じく、"), selector, "ja"), "（主に関西）～ない")
        with self.assertRaises(ValueError):
            select_definition(text, selector, "ja")
        with self.assertRaises(ValueError):
            select_definition(text.replace("「甲」と同じく、", "") + "\n" + text.splitlines()[-1].replace(
                "「甲」と同じく、", ""), selector, "ja")
        with self.assertRaises(ValueError):
            select_definition(text.replace("<br>　語源：", "<br>"), selector, "ja")

    def test_resolves_reviewed_reference_without_rule_binding(self):
        reviewed = {**self.ref, "id": "wiktionary:ja-ga-test", "sourceID": "wiktionary",
                    "targetLanguage": "ja", "contentLanguage": "en", "title": "が",
                    "reviewedAt": "2026-12-30", "selector": self.selector}
        value = catalog_entry(reviewed, self.body)
        self.assertEqual(value["referenceID"], reviewed["id"])
        self.assertEqual(value["excerpt"], "Label.")
        self.assertTrue(value["sourceURL"].endswith("&oldid=456#Japanese"))
        self.assertTrue(value["historyURL"].endswith("&action=history"))
        self.assertNotIn("ruleID", value)
        self.assertNotIn("usageExamples", value)

    @patch("build_wiktionary_catalog.urlopen")
    def test_japanese_download_has_separate_origin_and_cache(self, fetch):
        page = {"pageid": 123, "title": "が", "revisions": [
            {"revid": 456, "slots": {"main": {"*": self.body}}}]}
        ref = {**self.ref, "sourceID": "jawiktionary"}
        fetch.return_value = BytesIO(json.dumps({"query": {"pages": {"123": page}}}).encode())
        self.assertEqual(read_revision(ref, self.root, False), self.body)
        self.assertEqual(fetch.call_args.args[0].host, "ja.wiktionary.org")
        self.assertEqual(read_revision(ref, self.root, True), self.body)
        with self.assertRaisesRegex(ValueError, "Missing pinned"):
            read_revision(self.ref, self.root, True)

    def test_registry_distinguishes_editions_languages_and_licenses(self):
        registry = json.loads((ROOT / "references/registry.json").read_text())
        path = self.root / "registry.json"
        for edition, other_language, foreign_root in (
            ("wiktionary", "ja", "日本語"), ("jawiktionary", "en", "Japanese")
        ):
            source = next(s for s in registry["sources"] if s["id"] == edition)
            ref = next(r for r in registry["references"] if r["sourceID"] == edition)
            fixture = {"schemaVersion": 1, "sources": [source], "references": [ref], "bindings": []}
            path.write_text(json.dumps(fixture))
            self.assertEqual(load_registry(path), fixture)
            for item, bad in ((source, {"licenseID": "CC-BY-4.0"}), (ref, {"contentLanguage": other_language}),
                              (ref["selector"], {"sectionPath": [foreign_root, "助詞"]})):
                with self.subTest(edition=edition, bad=bad), patch.dict(item, bad):
                    path.write_text(json.dumps(fixture))
                    with self.assertRaises(ValueError):
                        load_registry(path)

    def test_only_one_exact_sense_can_be_selected(self):
        self.assertEqual(select_definition(self.body, self.selector), "Label.")
        self.assertEqual(select_definition(self.body, {**self.selector, "definitionPath": [1, 2]}), "Last!")
        for body in ("", self.body + "\n" + self.body, self.body.replace("# first\n", ""),
                     self.body.replace("ng|", "other|"), self.body.replace("[[token|label]]", "{{nested}}"),
                     self.body.replace("[[token|label]]", "value=parameter")):
            with self.subTest(body=body), self.assertRaises(ValueError):
                select_definition(body, self.selector)

    def test_plain_glosses_keep_register_qualifiers_and_link_labels(self):
        for line, expected in [
            ("{{senseid|ja|but}} {{lb|ja|formal}} [[but]]", "(formal) But."),
            ("{{lb|ja|negative polarity|binding particle}} [[only]]", "(negative polarity, binding particle) Only."),
            ("{{lb|ja|archaic}} {{n-g|term}}", "(archaic) Term."),
            ("{{lb|ja|used after an adjective in the <i>te</i>-form}} [[term]]",
             "(used after an adjective in the te-form) Term."),
            ("{{lb|ja|informal}} if one [[do]]esn't...", "(informal) If one doesn't..."),
            ("{{lb|ja|familiar|men's speech}} {{n-g|a [[word]]}} {{defdate|from 1908}}",
             "(familiar, men's speech) A word (from 1908)."),
            ("[[again]]? {{gl|recall}}", "Again? (recall)."),
            ("{{q|final}} {{ng|used to}} [[one|two]]", "(final) Used to two."),
            ("{{label|ja|formal}} [[but]] {{gloss|as an alternative}}", "(formal) But (as an alternative)."),
            ("{{lb|ja|women's speech|dated}} marker", "(women's speech, dated) Marker."),
            ("{{lb|ja|idiom|sort=かな}} [[term]]", "(idiom) Term."),
            ("{{ja-l|を}} + {{ja-l|めぐる}}", "を + めぐる."),
            ("{{lb|ja|idiomatic|sort=きになる}} [[term]]", "(idiomatic) Term."),
            ("{{ng|form of {{ja-r|だ}}}} {{defdate|from 759}}", "Form of だ (from 759)."),
            ("{{non-gloss|An {{w|accusative case}} particle}}", "An accusative case particle."),
            ("{{m|ja|です|tr=desu}}", "です (desu)."),
            ("{{defdate|from 720}} {{lb|ja|mild|_|emphatic}} [[one#Pronoun|one]]",
             "(from 720) (mild emphatic) One."),
            ("{{alternative form of|ja|かな}}", "Alternative form of かな."),
            ("{{alt of|ja|かな|tr=kana|t=a term}}", "Alternative form of かな (kana) (“a term”)."),
            ("{{lb|ja|more|_|emphatic}} {{alt form|ja|かな|t=a term}}",
             "(more emphatic) Alternative form of かな (“a term”)."),
            ("{{ja-def|字}} value; {{lit|nocap=1|if (you ask) why}}",
             "(字) Value; literally “if (you ask) why”."),
            ("{{ng|after {{m|ja|語|tr=go|lit=word|pos=term ''-na'' adjective}}}}",
             "After 語 (go, literally “word”, term -na adjective)."),
            ("{{ja-def|等}} [[etc.]]", "(等) Etc."),
            ("after {{lang|ja|て}}", "After て."),
            ("term; {{see|ja|で|tr=de|noast=1}}", "Term; see で (de)."),
            ("verb {{+obj|ja|verb in {{ja-lg|ren'yōkei}}}}", "Verb (verb in ren'yōkei)."),
            ("{{lb|ja|after a plain verb}} [[about to]]", "(after a plain verb) About to."),
            ("[[post#Verb 2|post]] (''someone does something'')", "Post (someone does something)."),
            ("plain gloss\u200b", "Plain gloss."),
        ]:
            with self.subTest(line=line):
                body = self.body.replace("{{ng|[[token|label]]}}", line)
                self.assertEqual(select_definition(body, self.selector), expected)

    def test_unsupported_inline_syntax_is_not_silently_discarded(self):
        with self.assertRaises(ValueError):
            select_definition(self.body.replace("{{ng|[[token|label]]}}", "{{lb|ja|<i>archaic</i>}} word"), self.selector)
        for line in ("{{lb|en|informal}} word", "{{lb|ja|sort=x}} word", "{{lb|ja|unknown}} word",
                     "{{label|ja|formal|sort=x}} word", "{{lb|ja|sort=かな}} word",
                     "{{lb|ja|formal|sort=かな|unknown}} word", "{{m|ja|です|tr=desu|extra}}",
                     "{{alt of|en|かな}}", "{{alt of|ja|かな|tr=kana|id=1}}",
                     "{{alt form|ja|かな|t=}}", "{{alt form|ja|かな|t={{gl|text}}}}",
                     "{{lit|nocap=0|text}}", "{{lit|nocap=1|a|b}}", "{{lit|nocap=1|}}",
                     "{{m|ja|語|tr=go|lit=word|pos=term ''-na'' adjective|extra}}",
                     "{{ja-l|だ|t=meaning}}", "{{ja-l|x}}", "{{ja-r|だ|t=meaning}}", "{{w|x|y}}", "word {{gloss|one|two}}",
                     "word {{defdate|from 01}}", "{{label|ja|formal|unknown}} word",
                     "[[x|[[one#Pronoun|one]]]]", "[[File:x#Verb|word]]", "[[x#Verb]]", "[[x=y|word]]", "{{ja-def|字|tr=ji}} x",
                     "x {{see|ja|で|tr=de|noast=0}}", "{{lang|ja|て|x}}", "{{lb|ja|_|emphatic}} x",
                     "x {{+obj|ja|verb in {{ja-lg|unknown}}}}", "{{defdate|from 0}} x",
                     "{{ng|{{ng|nested}}}}", "{{gl|{{ng|nested}}}}", "{{ng|a|b}}", "[[x|y|z]]",
                     "[[File:a|x]]", "[[a|<b>]]", "[[a|{{ng|b}}]]", "[https://example.org x]",
                     "plain <ref>citation</ref>", "{{lb|ja|informal}} ", "unknown {{other|x}}"):
            with self.subTest(line=line), self.assertRaises(ValueError):
                select_definition(self.body.replace("{{ng|[[token|label]]}}", line), self.selector)

    @patch("build_wiktionary_catalog.urlopen")
    def test_download_checks_page_identity_before_caching_and_rechecks_bytes_offline(self, fetch):
        revision = {"revid": 456, "slots": {"main": {"*": self.body}}}
        page = {"pageid": 123, "title": "が", "revisions": [revision]}
        for overrides in ({"pageid": 124}, {"title": "は"}, {"revisions": [{**revision, "revid": 455}]},
                          {"revisions": [revision, revision]}):
            fetch.return_value = BytesIO(json.dumps({"query": {"pages": {"123": {**page, **overrides}}}}).encode())
            with self.assertRaisesRegex(ValueError, "identity"):
                read_revision(self.ref, self.root, False)
        fetch.return_value = BytesIO(json.dumps({"query": {"pages": {"123": page}}}).encode())
        self.assertEqual(read_revision(self.ref, self.root, False), self.body)
        fetch.reset_mock()
        self.assertEqual(read_revision(self.ref, self.root, True), self.body)
        cached, = self.root.glob("*.wikitext")
        self.assertEqual(cached.resolve(), cached)
        cached.write_bytes(b"tampered")
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            read_revision(self.ref, self.root, True)
        with self.assertRaisesRegex(ValueError, "Missing pinned"):
            read_revision({**self.ref, "revision": 457}, self.root, True)
        fetch.assert_not_called()

    def test_catalog_preserves_binding_and_credits_and_rejects_relicensing(self):
        registry = json.loads((ROOT / "references/registry.json").read_text())
        source = next(s for s in registry["sources"] if s["id"] == "wiktionary")
        ref = next(r for r in registry["references"] if r["id"] == "wiktionary:ja-ga-subject")
        ref.update(self.ref, selector=self.selector)
        binding = {"ruleID": "grammar.ja.test", "ruleVersion": 1, "readerLanguage": "en", "references": [ref["id"]]}
        fixture = {"schemaVersion": 1, "sources": [source], "references": [ref], "bindings": [binding]}
        refs = self.root / "references"
        refs.mkdir()
        grammar = self.root / "grammar-ja"
        grammar.mkdir()
        (grammar / "が.en.md").write_text("# が\n", encoding="utf-8")
        (grammar / "が.yaml").write_text('{"ruleID":"grammar.ja.test","ruleVersion":1,"examples":[]}')
        (refs / "registry.json").write_text(json.dumps(fixture))
        (refs / f"456-{ref['wikitextSHA256']}.wikitext").write_text(self.body)
        catalog = build_catalog(refs, offline=True, root=self.root)
        self.assertEqual(catalog["source"], source)
        entry, = catalog["entries"]
        self.assertEqual(entry["ruleID"], binding["ruleID"])
        self.assertEqual(entry["excerpt"], "Label.")
        self.assertTrue(entry["sourceURL"].endswith("&oldid=456#Japanese"))
        self.assertTrue(entry["historyURL"].endswith("&action=history"))
        source["licenseID"] = "CC-BY-SA-2.0"
        (refs / "registry.json").write_text(json.dumps(fixture))
        with self.assertRaisesRegex(ValueError, "CC-BY-SA-4.0"):
            build_catalog(refs, offline=True, root=self.root)

    def test_catalog_accepts_dotdot_cache_path_and_deduplicates_shared_revision_reads(self):
        registry = json.loads((ROOT / "references/registry.json").read_text())
        source = next(s for s in registry["sources"] if s["id"] == "wiktionary")
        template = next(r for r in registry["references"] if r["id"] == "wiktionary:ja-ga-subject")
        ref_a = {**template, **self.ref, "id": "wiktionary:ja-test-a", "selector": self.selector}
        ref_b = {**template, **self.ref, "id": "wiktionary:ja-test-b",
                 "selector": {**self.selector, "definitionPath": [1, 2]}}
        binding = {"ruleID": "grammar.ja.test", "ruleVersion": 1, "readerLanguage": "en",
                   "references": [ref_a["id"], ref_b["id"]]}
        refs = self.root / "references"
        refs.mkdir()
        grammar = self.root / "grammar-ja"
        grammar.mkdir()
        (grammar / "が.en.md").write_text("# が\n", encoding="utf-8")
        (grammar / "が.yaml").write_text('{"ruleID":"grammar.ja.test","ruleVersion":1,"examples":[]}')
        (refs / "registry.json").write_text(json.dumps({
            "schemaVersion": 1, "sources": [source], "references": [ref_a, ref_b], "bindings": [binding]
        }))
        (refs / f"456-{self.ref['wikitextSHA256']}.wikitext").write_text(self.body)
        with patch("build_wiktionary_catalog.read_revision", wraps=read_revision) as reader:
            catalog = build_catalog(grammar / ".." / "references", offline=True, root=self.root)
            self.assertEqual(reader.call_count, 1)
        self.assertEqual([e["excerpt"] for e in catalog["entries"]], ["Label.", "Last!"])
