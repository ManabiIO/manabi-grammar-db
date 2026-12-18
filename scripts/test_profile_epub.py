import io
import unittest
from zipfile import ZipFile

from profile_epub import paragraphs


def epub(spine):
    data = io.BytesIO()
    with ZipFile(data, "w") as book:
        book.writestr("META-INF/container.xml", """
            <container xmlns="urn:oasis:names:tc:opendocument:xmlns:container">
              <rootfiles><rootfile full-path="OPS/package.opf"/></rootfiles>
            </container>""")
        book.writestr("OPS/package.opf", f"""
            <package xmlns="http://www.idpf.org/2007/opf"><manifest>
              <item id="a" href="text/first%20page.xhtml#one" media-type="application/xhtml+xml"/>
              <item id="b" href="../second.html" media-type="text/html"/>
            </manifest><spine>{spine}</spine></package>""")
        book.writestr("OPS/text/first page.xhtml", """
            <html><head><title>Title</title></head><body>
            <p>　<ruby>今日<rp>(</rp><rt>きょう</rt><rp>)</rp></ruby>は<span>猫</span>。</p>
            <script>extra()</script><style>p {}</style>
            <div>甲<br/>乙&amp;丙</div></body></html>""")
        book.writestr("second.html", "<html><body><h2>序</h2>𠮷。</body></html>")
    data.seek(0)
    return data


class EPUBProfileTests(unittest.TestCase):
    def test_spine_order_repeats_ruby_and_block_boundaries(self):
        book = epub('<itemref idref="b"/><itemref idref="a"/><itemref idref="b"/>')
        self.assertEqual(list(paragraphs(book)), ["序", "𠮷。", "今日は猫。", "甲", "乙&丙", "序", "𠮷。"])

    def test_missing_spine_item_fails_after_valid_text(self):
        book = epub('<itemref idref="a"/><itemref idref="unknown"/>')
        with self.assertRaisesRegex(ValueError, "Unresolved"):
            list(paragraphs(book))

    def test_empty_spine_is_rejected(self):
        with self.assertRaisesRegex(ValueError, "Empty"):
            list(paragraphs(epub("")))


if __name__ == "__main__":
    unittest.main()
