import gzip
import hashlib
from io import BytesIO
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from build_jlse_catalog import read_answer, select_answer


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
