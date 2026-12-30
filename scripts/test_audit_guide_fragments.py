from hashlib import sha256
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import quote

from audit_guide_fragments import Page, audit, supplement_targets, targets


class GuideFragmentTests(unittest.TestCase):
    def test_supplement_preserves_dictionary_identity_across_shared_pages(self):
        url = "https://jisho.org/word/" + quote("から")
        rows = [dict(id=i, references=[f"jmdict:1002980.{i}"], guides=[dict(url=url + f"#sense{i}")])
                for i in [8, 9]]
        rows.append(dict(id=10, references=["ninjal:a.1"], guides=[dict(url="https://bunpro.jp/grammar_points/もっとも")]))
        pages, ids = supplement_targets(rows)
        self.assertEqual(ids, {"supplement:8": 1002980, "supplement:9": 1002980})
        self.assertEqual(pages[url], {"sense8": {"supplement:8"}, "sense9": {"supplement:9"}})
        self.assertIn("https://bunpro.jp/grammar_points/" + quote("もっとも"), pages)
        rows[0]["references"].append("jmdict:123.2")
        self.assertNotIn("supplement:8", supplement_targets(rows)[1])

    def test_numbered_heading_pins_follow_nested_ids_and_section_boundaries(self):
        url = "https://nihongokyoshi-net.com/lesson/"
        target = "i-3:~:text=meaning"
        pages = {url: {target: {"rule"}}}
        doc = ('<title>Lesson N2</title><h1>まい</h1><h2><span id="i-3">2. 推量</span></h2>'
               '<h3>Examples</h3><p>meaning</p><h2>Next</h2>')
        digest = Page(doc.encode()).heading_digest(target)
        pins = Path(self.enterContext(tempfile.TemporaryDirectory())) / "headings.json"
        pins.write_text(json.dumps({url + "#i-3": digest}))
        with patch("audit_guide_fragments.HEADING_PINS", pins), patch("audit_guide_fragments.snapshot") as read:
            def check(body):
                read.return_value = body.encode()
                return audit(pages, [], all_guides=True)["issues"]

            self.assertEqual(check(doc.replace("2. 推量", "2. &nbsp; <b>推量</b>")), [])
            for changed, error in (
                (doc.replace("推量", "意志"), "heading pin"),
                (doc.replace("まい", "たい"), "heading pin"),
                (doc.replace("h3", "h2"), "outside the anchored section"),
                (doc.replace("<h3>", "<h2>2. 推量</h2><h3>"), "outside the anchored section"),
                (doc.replace("h2", "div"), "one anchored heading"),
                (doc + '<p id="i-3">Other</p>', "ambiguous anchor"),
                (doc.replace("i-3", "i-4"), "missing anchor"),
            ):
                issue, = check(changed)
                self.assertIn(error, issue["error"])
                self.assertEqual(issue["rules"], ["rule"])

    def test_text_only_pins_track_each_snippets_section(self):
        url = "https://nihongokyoshi-net.com/lesson/#:~:text=first&text=second"
        doc = "<h1>Lesson</h1><h2>A</h2><p>first</p><h2>B</h2><p>second</p>"
        page = Page(doc.encode())
        digest = page.heading_digest(url.split("#")[1])
        pins = Path(self.enterContext(tempfile.TemporaryDirectory())) / "headings.json"
        pins.write_text(json.dumps({url: digest}))
        with patch("audit_guide_fragments.HEADING_PINS", pins):
            page.check_target(url)
            with self.assertRaisesRegex(ValueError, "heading pin"):
                Page(doc.replace("<h2>B</h2>", "<h2>C</h2>").encode()).check_target(url)
            with self.assertRaisesRegex(ValueError, "containing heading"):
                Page(b"first<h1>Lesson</h1><p>second</p>").check_target(url)

    def test_checks_anchor_and_each_exact_text_directive(self):
        page = Page('<a name="甲"></a><h2 id="section">A &amp; <b>B</b></h2><p>甲、乙</p>'.encode())
        self.assertEqual(list(page.check("section:~:text=a%20%26%20b&text=" + quote("甲、乙"))), [])
        self.assertEqual(list(page.check(quote("甲"))), [])
        self.assertEqual(list(page.check("gone:~:text=missing&text=A")), ["missing anchor", "missing text"])
        self.assertEqual(list(page.check(":~:text=a,b")), ["unsupported directive"])
        self.assertEqual(list(page.check(":~:text=")), ["missing text"])
        self.assertEqual(list(page.check(":~:text=a+b")), ["missing text"])

    def test_rejects_ambiguous_snippets_even_with_an_anchor_or_other_unique_directives(self):
        page = Page(b'<p>One Two</p><p id="target">one  TWO three</p><p>aaaa</p>')
        self.assertEqual(list(page.check("target:~:text=ONE%20TWO&text=three")), ["ambiguous text"])
        self.assertEqual(list(page.check("target:~:text=one%20two%20three")), [])
        self.assertEqual(list(page.check(":~:text=aaa")), ["ambiguous text"])
        self.assertEqual(list(page.check(":~:text=one%2")), ["invalid percent escape"])
        self.assertEqual(list(page.check("target%XY")), ["invalid percent escape"])

    def test_exact_text_must_fit_one_block(self):
        page = Page(b'<p>First</p>second <b>it</b>em<div>third</div>fourth')
        self.assertEqual(list(page.check(":~:text=first%20second")), ["text crosses block boundary"])
        self.assertEqual(list(page.check(":~:text=third%20fourth")), ["text crosses block boundary"])
        self.assertEqual(list(page.check(":~:text=second%20item&text=third")), [])
        self.assertEqual(list(page.check(":~:text=firstsecond")), ["missing text"])

    def test_partial_english_words_are_not_jump_targets(self):
        page = Page("<p>Learning N2の文法。</p>".encode())
        self.assertEqual(list(page.check(":~:text=learn&text=ning&text=2")), ["partial word"] * 3)
        self.assertEqual(list(page.check(":~:text=learning&text=N2&text=" + quote("文法"))), [])

    def test_repeated_ids_and_legacy_named_anchors(self):
        page = Page(b'<a name="one" id="one"></a><h2 id="two">A</h2><h2 id="two">B</h2>'
                    b'<a name="three"></a><a name="three"></a>')
        self.assertEqual(list(page.check("one")), [])
        self.assertEqual(list(page.check("tw%6F")), ["ambiguous anchor"])
        self.assertEqual(list(page.check("two:~:text=B")), ["ambiguous anchor"])
        self.assertEqual(list(page.check("three")), ["ambiguous anchor"])
        self.assertEqual(list(page.check(":~:text=B")), [])

    def test_nested_templates_cannot_supply_or_duplicate_a_target(self):
        page = Page(b'<template><template>one</template><p id="hidden">two</p>one</template><p>one</p>')
        self.assertEqual(list(page.check(":~:text=one")), [])
        self.assertEqual(list(page.check("hidden:~:text=two")), ["missing anchor", "missing text"])

    def test_excludes_non_document_text_and_supports_aozora_encoding(self):
        page = Page(('<head><meta charset="Shift_JIS"><title>隠</title></head>'
                     '<script>隠</script><noscript>隠</noscript><template id="x">隠</template>'
                     '<style>隠</style><p>本文</p>').encode("cp932"))
        self.assertEqual(page.text, "本文")
        self.assertEqual(list(page.check("x:~:text=" + quote("隠"))), ["missing anchor", "missing text"])

    def test_all_guides_includes_whole_pages_and_detects_error_documents(self):
        url = "https://example.org/lesson"
        guides = [{"url": url + suffix} for suffix in ("", "#here")]
        rows = [("ja", "a", 1, {"ruleID": "rule", "info": {"en": {"Guides": guides}}})]
        pages = targets(rows, all_guides=True)
        self.assertEqual(len(targets(rows)[url]), 1)
        with patch("audit_guide_fragments.snapshot") as read:
            read.return_value = b'<head><title>Lesson</title></head><p id="here">content</p>'
            self.assertEqual(audit(pages, [], all_guides=True),
                             dict(pages=1, targets=2, htmlPages=1, pdfDocuments=0, answerLinks=0, issues=[]))
            read.assert_called_once()
            for doc in (b'<title>404 - error</title><p>text</p>', b'<title>No body</title>', b'<p>No title</p>',
                        b'<script>"<title>not a title</title>"</script><p>content</p>',
                        b'<title>Just a moment...</title><p>captcha</p>'):
                read.return_value = doc
                self.assertEqual(audit(pages, [], all_guides=True)["issues"][0]["rules"], ["rule"])

    def test_kanshudo_search_fallback_is_not_a_focused_guide(self):
        pages = {"https://www.kanshudo.com/grammar/" + quote("まして"): {"": {"rule"}}}
        with patch("audit_guide_fragments.snapshot") as read:
            for doc in (b"<title>Grammar-POI Search - Kanshudo</title><p>Results</p>",
                        b"<title>Kanshudo</title><p>No grammar points were found matching search</p>"):
                read.return_value = doc
                issue, = audit(pages, [], all_guides=True)["issues"]
                self.assertIn("Kanshudo returned search results", issue["error"])
            read.return_value = "<title>まして - Kanshudo</title><p>まして</p>".encode()
            self.assertEqual(audit(pages, [], all_guides=True)["issues"], [])

    def test_pdf_requires_reviewed_bytes_and_exact_page_target(self):
        import json
        url = "https://example.org/article.pdf"
        pages = {url: {"": {"second", "first"}}}
        pdf = b"%PDF-1.6\nreviewed article"
        with patch("audit_guide_fragments.PDF_PINS") as pins, patch("audit_guide_fragments.snapshot") as read:
            pins.read_text.return_value = json.dumps({url: sha256(pdf).hexdigest()})
            read.return_value = pdf
            self.assertEqual(audit(pages, [], all_guides=True),
                             dict(pages=1, targets=1, htmlPages=0, pdfDocuments=1, answerLinks=0, issues=[]))
            for invalid in (pdf + b"changed", b"<title>Archive</title><p>Home</p>"):
                read.return_value = invalid
                issue, = audit(pages, [], all_guides=True)["issues"]
                self.assertEqual(issue["rules"], ["first", "second"])
                self.assertIn("PDF guide pin", issue["error"])
            read.return_value = pdf
            for fragment in ("here", "page=0", "page=01", "page=1&zoom=10", "page=-1"):
                issues = audit({url: {fragment: {"first"}}}, [])["issues"]
                self.assertIn("unsupported PDF", issues[0]["error"])
            pins.read_text.return_value = json.dumps({url + "#page=8": sha256(pdf).hexdigest()})
            issues = audit({url: {"page=8": {"first"}, "page=9": {"second"}}}, [])["issues"]
            self.assertEqual(issues, [{"url": url + "#page=9", "error": "missing or mismatched PDF guide pin",
                                       "rules": ["second"]}])
            self.assertIn("PDF guide pin", audit(pages, [])["issues"][0]["error"])
            pins.read_text.return_value = "{}"
            self.assertIn("PDF guide pin", audit(pages, [], all_guides=True)["issues"][0]["error"])

    def test_checks_answer_ids_together_and_reports_only_missing_answers(self):
        base = "https://japanese.stackexchange.com/a/"
        pages = {base + key: {"": {key}} for key in ("7", "2")}
        with patch("audit_guide_fragments.snapshot") as read:
            read.return_value = b'{"items":[{"answer_id":7,"question_id":3}],"has_more":false}'
            report = audit(pages, [], all_guides=True)
            self.assertEqual(report["answerLinks"], 2)
            self.assertEqual(report["issues"], [{"url": base + "2", "error": "missing public answer", "rules": ["2"]}])
            read.assert_called_once_with("https://api.stackexchange.com/2.3/answers/2;7?site=japanese&pagesize=100",
                                         [], None)
            for raw in (b'{"error_id":400}', b'{"items":[{"answer_id":3,"question_id":7}]}',
                        b'{"items":[],"has_more":true}', b'{"items":[null]}', b'<html>error</html>'):
                read.return_value = raw
                self.assertEqual(audit(pages, [], all_guides=True)["issues"][0]["rules"], ["2", "7"])
            read.return_value = b'<title>Answer</title><p>Text</p>'
            report = audit({base + "7": {"anchor": {"7"}}}, [], all_guides=True)
            self.assertEqual(report["answerLinks"], 0)
            self.assertEqual(report["issues"][0]["error"], "missing anchor")

    def test_answer_audit_checks_attribution_and_acceptance_only_for_imported_answers(self):
        import json
        base = "https://japanese.stackexchange.com/a/"
        pages = {base + str(n): {"": {str(n)}} for n in (7, 8)}
        refs = {7: {"authorID": 3, "author": "A & B"}}
        imported = {"answer_id": 7, "question_id": 2, "is_accepted": True, "content_license": "CC BY-SA 4.0",
                    "owner": {"user_id": 3, "display_name": "A &amp; B"}}
        linked = {"answer_id": 8, "question_id": 2, "is_accepted": False}
        with patch("audit_guide_fragments.snapshot") as read:
            def issues(**changes):
                read.return_value = json.dumps({"items": [dict(imported, **changes), linked]})
                return audit(pages, [], all_guides=True, answer_refs=refs)["issues"]

            self.assertFalse(issues())
            for field, change in [("accepted", {"is_accepted": 1}), ("license", {"content_license": "CC BY-SA 3.0"}),
                                  ("author", {"owner": None}), ("author", {"owner": {"user_id": 4, "display_name": "A & B"}}),
                                  ("author", {"owner": {"user_id": 3, "display_name": "X"}})]:
                issue, = issues(**change)
                self.assertIn(field, issue["error"])
                self.assertEqual(issue["rules"], ["7"])
                self.assertEqual(issue["url"], base + "7")

    def test_answer_batches_honor_api_backoff(self):
        import json
        pages = {f"https://japanese.stackexchange.com/a/{n}": {"": {"rule"}} for n in range(1, 102)}
        items = [{"answer_id": n, "question_id": 200} for n in range(1, 102)]
        with patch("audit_guide_fragments.snapshot") as read, patch("audit_guide_fragments.time.sleep") as sleep:
            read.side_effect = [json.dumps({"items": items[:100], "backoff": 2}), json.dumps({"items": items[100:]})]
            report = audit(pages, [], Path("unused"), all_guides=True)
            self.assertEqual(report["issues"], [])
            sleep.assert_called_once_with(2)
            self.assertEqual(read.call_count, 2)
            self.assertIn("/answers/101?", read.call_args.args[0])

    def test_grouped_snapshot_is_offline_and_identifies_all_affected_rules(self):
        url = "https://example.com/?a=1"
        guides = [{"url": url + suffix} for suffix in ("", "#here", "#gone")]
        pages = targets([("ja", "a", n, {"ruleID": key, "info": {"en": {"Guides": guides}}})
                         for n, key in enumerate(["rule2", "rule1"], 1)])
        with tempfile.TemporaryDirectory() as directory, patch("audit_guide_fragments.subprocess.run") as run:
            cache = Path(directory).resolve()
            report = audit(pages, [cache])
            self.assertIn("missing snapshot", report["issues"][0]["error"])
            path = cache / sha256(url.encode()).hexdigest()
            path.write_bytes(b'<p id="here">text</p>')
            report = audit(pages, [cache])
            self.assertEqual(report, {"pages": 1, "targets": 2, "issues": [
                {"url": url + "#gone", "error": "missing anchor", "rules": ["rule1", "rule2"]}]})
            run.assert_not_called()

    def test_fetch_missing_stages_snapshots_atomically_and_reuses_cache(self):
        from types import SimpleNamespace
        from audit_guide_fragments import snapshot

        url = "https://example.com/guide"
        with tempfile.TemporaryDirectory() as directory, \
                patch("audit_guide_fragments.time.sleep"), \
                patch("audit_guide_fragments.subprocess.run", return_value=SimpleNamespace(stdout=b"<p>ok</p>")) as run:
            cache = Path(directory).resolve() / "snapshots"
            first = snapshot(url, [cache], cache)
            second = snapshot(url, [cache], cache)
            self.assertEqual(first, b"<p>ok</p>")
            self.assertEqual(second, b"<p>ok</p>")
            run.assert_called_once()
            self.assertEqual(list(cache.glob(".snapshot-*")), [])
            saved = cache / sha256(url.encode()).hexdigest()
            self.assertEqual(saved.stat().st_mode & 0o777, 0o644)

    def test_unrated_dictionary_links_still_require_one_correct_entry(self):
        url = "https://jisho.org/word/test"
        pages = {url: {"": {"lesson"}}}
        ok = (b'<title>Word</title><div class="concept_light clearfix">'
              b'<a href="https://www.edrdg.org/jmwsgi/edform.py?svc=jmdict&amp;sid=&amp;q=123&amp;a=2">Edit</a></div>')

        def check(raw, entry_id):
            with patch("audit_guide_fragments.snapshot", return_value=raw):
                return audit(pages, [], all_guides=True, word_ids={"lesson": entry_id})["issues"]

        self.assertEqual(check(ok, 123), [])
        for raw, entry in ((ok, 124), (ok, None), (ok + ok, 123), (b"<template>" + ok + b"</template>", 123),
                           (ok.replace(b"www.edrdg.org", b"example.org"), 123)):
            self.assertTrue(check(raw, entry))

    def test_openjlpt_dictionary_requires_the_entry_in_both_link_and_canonical(self):
        url = "https://openjlpt.com/en/vocabulary/123"
        pages = {url: {"": {"lesson"}}}
        doc = f'<title>Word</title><link rel="canonical" href="{url}"/><p>Word</p>'.encode()
        with patch("audit_guide_fragments.snapshot", return_value=doc) as fetch:
            self.assertFalse(audit(pages, [], word_ids={"lesson": 123})["issues"])
            self.assertTrue(audit(pages, [], word_ids={"lesson": 456})["issues"])
            fetch.return_value = doc.replace(b"123", b"456")
            self.assertTrue(audit(pages, [], word_ids={"lesson": 123})["issues"])
