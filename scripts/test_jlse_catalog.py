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
        self.ref = {"answerID": 42, "revisionGUID": "GUID", "revisionNumber": 2,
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
