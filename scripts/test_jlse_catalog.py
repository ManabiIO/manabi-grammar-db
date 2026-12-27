import gzip
import hashlib
from io import BytesIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from build_jlse_catalog import build_catalog, read_answer, select_answer
from content import ROOT


class AnswerTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.item = {"post_id": 42, "post_type": "answer", "revision_guid": "GUID",
                     "revision_number": 2, "content_license": "CC BY-SA 4.0",
                     "user": {"user_id": 17, "display_name": "author"},
                     "body": "<p>A &amp; B</p>\n<p>EXCLUDED</p>"}
        self.ref = {"selector": "firstParagraph", "answerID": 42, "revisionGUID": "GUID", "revisionNumber": 2,
                    "authorID": 17, "author": "author",
                    "bodySHA256": hashlib.sha256(self.item["body"].encode()).hexdigest()}

    def test_only_the_reviewed_revision_and_author_are_accepted(self):
        for changes in ({"content_license": "CC BY-SA 3.0"}, {"post_type": "question"}, {"user": {}},
                        {"post_id": 12}, {"revision_guid": "other"}, {"revision_number": 3}, {"body": "<p>B</p>"}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                select_answer(json.dumps({"items": [{**self.item, **changes}]}), self.ref)
        for items in ([], [self.item, self.item]):
            with self.assertRaises(ValueError):
                select_answer(json.dumps({"items": items}), self.ref)

    def test_plain_text_keeps_inline_terms_internal_citations_and_displayed_credit(self):
        url = "https://japanese.stackexchange.com/a/123/456"
        body = (f'<p><strong>甲</strong> <code>&quot;</code> <em>乙</em> <a href="{url}">A &amp; B</a>.</p>'
                '<p>EXCLUDED</p>')
        item = dict(self.item, body=body, user={"user_id": 17, "display_name": "A &#38; B"})
        ref = dict(self.ref, author="A & B", bodySHA256=hashlib.sha256(body.encode()).hexdigest())
        self.assertEqual(select_answer(json.dumps({"items": [item]}), ref), f'甲 " 乙 A & B ({url}).')
        with self.assertRaisesRegex(ValueError, "author"):
            select_answer(json.dumps({"items": [item]}), self.ref)

    def test_rejects_unsupported_markup_and_nonparagraph_lead(self):
        for body in ("<p><a>B</a></p>", "<p>&lt;b&gt;</p>", "<ul></ul><p>A</p>", "<p> </p>",
                     "<p><em>X</strong></p>", "<p><em><code>X</code></em></p>", "<p>&#xfffd;</p>",
                     '<p><a href="https://example.org/a/1/2">X</a></p>', '<p><em lang="ja">X</em></p>',
                     '<p><a href="https://japanese.stackexchange.com/a/1/2?x">X</a></p>'):
            ref = {**self.ref, "bodySHA256": hashlib.sha256(body.encode()).hexdigest()}
            with self.subTest(body=body), self.assertRaises(ValueError):
                select_answer(json.dumps({"items": [{**self.item, "body": body}]}), ref)

    def select(self, body, selector):
        ref = dict(self.ref, selector=selector, bodySHA256=hashlib.sha256(body.encode()).hexdigest())
        return select_answer(json.dumps({"items": [dict(self.item, body=body)]}), ref)

    def test_reviewed_blocks_preserve_structure_and_internal_links(self):
        body = ('<h3>Intro</h3><p>Skip</p><h2>Heading</h2><ol><li><em>A</em></li>'
                '<li>B &amp; C</li></ol><p><a href="https://japanese.stackexchange.com/q/1/2">'
                'https://japanese.stackexchange.com/q/1/2</a></p><blockquote>EXCLUDED</blockquote>')
        ref = dict(self.ref, selector={"skip": ["h3", "p"], "take": ["h2", "ol", "p"]},
                   bodySHA256=hashlib.sha256(body.encode()).hexdigest())
        self.assertEqual(select_answer(json.dumps({"items": [dict(self.item, body=body)]}), ref),
                         "Heading\n\n1. A\n2. B & C\n\nhttps://japanese.stackexchange.com/q/1/2")
        self.assertEqual(self.select("<p>A</p><ul><li>B</li><li>C</li></ul>",
                                     {"skip": [], "take": ["p", "ul"]}), "A\n\n• B\n• C")
        url = "https://japanese.stackexchange.com/questions/linked/12?lq=1"
        self.assertEqual(self.select(f'<p><a href="{url}">links</a></p>', "firstParagraph"),
                         f"links ({url})")

    def test_dictionary_link_is_allowed_only_in_skipped_context(self):
        body = ('<p><a href="https://dictionary.goo.ne.jp/word/%E7%9B%AE/" '
                'rel="nofollow noreferrer">目</a></p><p>B</p>')
        selector = {"skip": ["p"], "take": ["p"]}
        self.assertEqual(self.select(body, selector), "B")
        with self.assertRaises(ValueError):
            self.select(body, "firstParagraph")
        for bad in (body.replace("目", "<em>目</em>"), body.replace("goo.ne.jp", "example.org")):
            with self.assertRaises(ValueError):
                self.select(bad, selector)

    def test_opening_statement_omits_context_and_rejects_markup_or_unclear_boundaries(self):
        body = "<p>A &amp; B. EXCLUDED. C.</p><p>D.</p>"
        self.assertEqual(self.select(body, "firstSentence"), "A & B.")
        for text in ("<p>A.</p><p>B.</p>", "<p>A? B. C.</p>", "<p><em>A</em>. B.</p>",
                     "<p>A... B.</p>", "<p>A. <q>B.</q></p>", "<p>A. B", "<blockquote><p>A. B</p>"):
            with self.subTest(text=text), self.assertRaises(ValueError):
                self.select(text, "firstSentence")

    def test_comparison_retains_both_lists_and_their_headings(self):
        body = "<p>Skip</p><p>A</p><ul><li>1</li></ul><p>B</p><ul><li>2</li></ul><p>EXCLUDED</p>"
        selector = {"skip": ["p"], "take": ["p", "ul", "p", "ul"]}
        self.assertEqual(self.select(body, selector), "A\n\n• 1\n\nB\n\n• 2")
        with self.assertRaises(ValueError):
            self.select(body.replace("<li>2</li>", ""), selector)

    def test_nested_citations_allow_only_self_labelled_question_links(self):
        url = "https://japanese.stackexchange.com/q/1/2"
        link = f'<li><a href="{url}">{url}</a></li>'
        item = f"<li>A &amp; B\n<ul>\n{link}\n{link}\n</ul>\n</li>"
        body = f"<p>Intro</p><ul>{item}{item}</ul><p>EXCLUDED</p>"
        selector = {"skip": [], "take": ["p", "linkedList"]}
        lines = f"• A & B\n  • {url}\n  • {url}"
        self.assertEqual(self.select(body, selector), f"Intro\n\n{lines}\n{lines}")
        for bad in (body.replace(url, url + "3", 1), body.replace("/q/", "/a/"),
                    body.replace("japanese.stackexchange.com", "example.org"),
                    body.replace(link, ""), body.replace(link, "<li>C</li>"),
                    body.replace(link, f"<li><ul>{link}</ul></li>"), body.replace("</ul>", "", 1),
                    body.replace("<li>A", "<li><em>A</em>"), body.replace("</ul><p>", "<p>")):
            with self.subTest(body=bad), self.assertRaises(ValueError):
                self.select(bad, selector)
        with self.assertRaises(ValueError):
            self.select(body, {"skip": ["p"], "take": ["ul"]})

    def test_reviewed_bilingual_pattern_preserves_line_order_and_rejects_unmatched_slots(self):
        selector = {"skip": [], "take": ["p", "pattern"]}
        body = "<p>Intro</p><blockquote>\n<p>[A] [B] [C]<br />\n[A] &amp; [B] [C]</p>\n</blockquote>"
        self.assertEqual(self.select(body, selector), "Intro\n\n[A] [B] [C]\n[A] & [B] [C]")
        for change in (body.replace("[A] &amp;", "[B] &amp;"), body.replace("[B]", "<em>[B]</em>"),
                       body.replace("<br />", "</p><p>"), body.replace("[C]", ""), body.replace("[A]", "")):
            with self.subTest(change=change), self.assertRaises(ValueError):
                self.select(change, selector)

    def test_rejects_unreviewed_structure_quotes_and_nested_markup(self):
        for selector in [None, "anything", {}, {"take": ["p"]}, {"skip": [], "take": []},
                         {"skip": [], "take": ["p"] * 4}, {"skip": [], "take": ["p"], "extra": 1},
                         {"skip": [], "take": "p"}, {"skip": [], "take": ["blockquote"]}]:
            with self.subTest(selector=selector), self.assertRaises(ValueError):
                self.select("<p>A</p>" * 4, selector)
        for body in ("<blockquote><p>A</p></blockquote><ul><li>B</li></ul>",
                     "<p>A</p><ul><li>B<ul><li>C</li></ul></li></ul>",
                     "<p>A</p><ul></ul>", "<p>A</p><ul>text</ul>", "<p>A</p><ol><li>B</li></ol>",
                     "<p>A</p><ul><li>B</li>extra</ul>", "<p>A</p><ul><li>B</li>",
                     "<p>A</p><ul><li><a href=\"https://example.org\">B</a></li></ul>"):
            with self.subTest(body=body), self.assertRaises(ValueError):
                self.select(body, {"skip": ["p"], "take": ["ul"]})

    def passage(self, skip, take, text):
        return {"path": {"skip": skip, "take": take}, "excerptSHA256": hashlib.sha256(text.encode()).hexdigest()}

    def test_passages_match_only_reviewed_paths_and_the_expected_display_hash(self):
        intro = "<p>Skip</p><blockquote><p><strong>A</strong><br />\nB</p></blockquote>"
        body = intro + "<p>X &amp; Y</p><p>EXCLUDED</p>"
        selector = self.passage(["p", "quote"], ["p"], "X & Y")
        self.assertEqual(self.select(body, selector), "X & Y")
        with self.assertRaisesRegex(ValueError, "excerpt SHA-256"):
            self.select(body.replace("Y", "Z"), selector)
        for bad in (dict(selector, extra=True), {"path": selector["path"]},
                    self.passage(["p"], ["quote"], "A"), self.passage(["p"], ["p"] * 4, "A"),
                    self.passage(["p", "quote"], ["illustration"], "A")):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.select(body, bad)
        for bad in (body.replace("</blockquote>", ""), body.replace("<strong>", "<a>"),
                    body.replace("<br />", "</p><p>"), body.replace(intro, ""),
                    body.replace("<p>X", "<blockquote><p>X")):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                self.select(bad, selector)

    def test_partial_passages_stop_at_the_reviewed_sentence_line_or_list_item(self):
        body = "<p>A. B &amp; C. EXCLUDED.</p>"
        for tag, text in (("secondSentence", "B & C."), ("firstTwoSentences", "A. B & C.")):
            selector = self.passage([], [tag], text)
            self.assertEqual(self.select(body, selector), text)
            for bad in ("<p>A. B.</p>", "<p>A! B. C.</p>", "<p>A. <em>B</em>. C.</p>",
                        "<p>A...</p>", "<blockquote>" + body):
                with self.assertRaisesRegex(ValueError, "Expected"):
                    self.select(bad, selector)
        selector = self.passage(["p", "h3"], ["firstLine"], "A")
        lead = "<p>Skip</p><h3><code>Skip</code></h3>"
        self.assertEqual(self.select(lead + "<p><code>A</code><br />\nEXCLUDED</p>", selector), "A")
        for raw in ("A", "A<br />\n", "<q>A</q><br />\nB", "A</p><p><br />\nB"):
            with self.assertRaises(ValueError):
                self.select(lead + "<p>" + raw + "</p>", selector)
        selector = self.passage([], ["secondItem"], "B")
        self.assertEqual(self.select("<ol><li>A</li><li>B</li><li>EXCLUDED</li></ol>", selector), "B")
        for raw in ("<li>B</li>", "<li><ul><li>A</li><li>B</li></ul></li>",
                    "<li>A</li><li><a>B</a></li>", "<li>A</li><li>B</li>extra"):
            with self.assertRaises(ValueError):
                self.select("<ol>" + raw + "</ol>", selector)

    def test_passage_keeps_author_illustrations_and_excludes_later_quotations(self):
        quote = "<blockquote><p>X</p></blockquote>"
        lead = '<p><a href="https://kotobank.jp/word/%E7%9B%AE-1" rel="nofollow noreferrer">Skip</a></p>'
        body = lead + "<p>A</p>" + quote * 2 + "<p>B</p><p>C</p><blockquote>EXCLUDED</blockquote>"
        selector = self.passage(["p"], ["p", "illustration", "illustration", "p", "p"], "A\n\nX\n\nX\n\nB\n\nC")
        self.assertEqual(self.select(body, selector), "A\n\nX\n\nX\n\nB\n\nC")
        for bad in (body.replace("kotobank.jp", "example.org"), body.replace(quote, "<p>X</p>"),
                    body.replace("X", "<em>X</em>"), body.replace("X", "X</p><p>B")):
            with self.assertRaises(ValueError):
                self.select(bad, selector)

    def test_passage_keeps_a_jisho_citation_and_both_lists_with_their_exceptions(self):
        url = "https://jisho.org/search/%E7%9B%AE"
        lead = f'<p><a href="{url}" rel="nofollow noreferrer">A</a></p>'
        body = lead + "<p>B</p><ul><li>C</li></ul><p>D</p><ul><li>E</li></ul><p>F</p><p>G</p>"
        expected = f"A ({url})\n\nB\n\n• C\n\nD\n\n• E\n\nF\n\nG"
        selector = self.passage([], ["p", "p", "ul", "p", "ul", "p", "p"], expected)
        self.assertEqual(self.select(body, selector), expected)
        for bad in (body.replace("jisho.org", "example.org"), body.replace(url, url + "?redirect=1"),
                    body.replace("<p>G</p>", ""), body.replace("A</a>", "<em>A</em></a>")):
            with self.assertRaises(ValueError):
                self.select(bad, selector)

    @patch("build_jlse_catalog.urlopen")
    def test_gzip_download_and_offline_reverification(self, fetch):
        with self.assertRaisesRegex(ValueError, "Missing pinned"):
            read_answer(self.ref, self.root, True)
        payload = json.dumps({"items": [self.item]}).encode()
        fetch.return_value = BytesIO(gzip.compress(payload))
        self.assertEqual(read_answer(self.ref, self.root, False), "A & B")
        self.assertEqual(read_answer(self.ref, self.root, True), "A & B")
        (self.root / "GUID.json").write_bytes(payload.replace(b"EXCLUDED", b"changed"))
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            read_answer(self.ref, self.root, True)
        fetch.assert_called_once()

    def test_catalog_accepts_dotdot_cache_path_and_deduplicates_shared_answers(self):
        registry = json.loads((ROOT / "references/registry.json").read_text())
        source = next(s for s in registry["sources"] if s["id"] == "jlse")
        guid = "21FBA36C-025E-4A67-9B48-D1D14F44EBB8"
        item = {**self.item, "revision_guid": guid}
        ref = {
            **self.ref, "id": "jlse:42.2", "sourceID": "jlse", "targetLanguage": "ja",
            "contentLanguage": "en", "revisionGUID": guid, "selector": "firstParagraph",
            "reviewedAt": "2026-12-12",
        }
        refs = self.root / "references"
        refs.mkdir()
        grammar = self.root / "grammar-ja"
        grammar.mkdir()
        for stem, rid in (("猫", "grammar.ja.cat"), ("犬", "grammar.ja.dog")):
            (grammar / f"{stem}.en.md").write_text(f"# {stem}\n", encoding="utf-8")
            (grammar / f"{stem}.yaml").write_text(f'{{"ruleID":"{rid}","ruleVersion":1,"examples":[]}}')
        (refs / "registry.json").write_text(json.dumps({
            "schemaVersion": 1, "sources": [source], "references": [ref],
            "bindings": [
                {"ruleID": "grammar.ja.cat", "ruleVersion": 1, "readerLanguage": "en", "references": ["jlse:42.2"]},
                {"ruleID": "grammar.ja.dog", "ruleVersion": 1, "readerLanguage": "en", "references": ["jlse:42.2"]},
            ],
        }))
        (refs / f"{guid}.json").write_text(json.dumps({"items": [item]}), encoding="utf-8")
        with patch("build_jlse_catalog.read_answer", wraps=read_answer) as reader:
            catalog = build_catalog(grammar / ".." / "references", offline=True, root=self.root)
            self.assertEqual(reader.call_count, 1)
        self.assertEqual([e["ruleID"] for e in catalog["entries"]], ["grammar.ja.dog", "grammar.ja.cat"])
        self.assertEqual([e["excerpt"] for e in catalog["entries"]], ["A & B", "A & B"])
