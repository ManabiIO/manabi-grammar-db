from hashlib import sha256
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch
from urllib.parse import quote

from audit_guide_fragments import Page, audit, targets


class GuideFragmentTests(unittest.TestCase):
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
