"""Stream nonempty EPUB spine paragraphs as JSON lines for local profiling."""
from html.parser import HTMLParser
import json
import posixpath
import sys
from urllib.parse import unquote, urlsplit
from xml.etree import ElementTree as ET
from zipfile import ZipFile


class Blocks(HTMLParser):
    boundaries = set("p div section article h1 h2 h3 h4 h5 h6 li tr blockquote br hr pre".split())
    ignored = set("script style rt rp rtc noscript".split())

    def __init__(self):
        super().__init__()
        self.saw_body = False
        self.body = self.skip = 0
        self.parts = []
        self.blocks = []

    def flush(self):
        text = "".join(self.parts).strip()
        self.parts.clear()
        if text:
            self.blocks.append(text)

    def handle_starttag(self, tag, attrs):
        if tag == "body":
            self.saw_body = True
            self.body = 1
        if tag in self.ignored:
            self.skip += 1
        if not self.skip and tag in self.boundaries:
            self.flush()

    def handle_endtag(self, tag):
        if tag in self.ignored:
            self.skip = max(0, self.skip - 1)
        if not self.skip and (tag in self.boundaries or tag == "body"):
            self.flush()
        if tag == "body":
            self.body = 0

    def handle_data(self, data):
        if self.body and not self.skip:
            self.parts.append(data)


def paragraphs(path):
    with ZipFile(path) as book:
        def read(name):
            if book.getinfo(name).file_size > 16 * 1024 * 1024:
                raise ValueError("Oversized EPUB member")
            return book.read(name)
        container = ET.fromstring(read("META-INF/container.xml"))
        opf = container.find(".//{*}rootfile").attrib["full-path"]
        package = ET.fromstring(read(opf))
        items = {el.attrib["id"]: el.attrib for el in package.findall("./{*}manifest/{*}item")}
        spine = package.findall("./{*}spine/{*}itemref")
        if not spine:
            raise ValueError("Empty EPUB spine")
        for ref in spine:
            item = items.get(ref.attrib["idref"])
            if item is None:
                raise ValueError("Unresolved EPUB spine item")
            if item["media-type"] not in ("application/xhtml+xml", "text/html"):
                raise ValueError("Expected an HTML spine item")
            href = unquote(urlsplit(item["href"]).path)
            name = posixpath.normpath(posixpath.join(posixpath.dirname(opf), href))
            parser = Blocks()
            parser.feed(read(name).decode("utf-8-sig"))
            parser.close()
            if parser.skip or not parser.saw_body:
                raise ValueError("Invalid HTML spine item")
            parser.flush()
            yield from parser.blocks


if __name__ == "__main__":
    if len(sys.argv) != 2:
        sys.exit("Usage: python3 scripts/profile_epub.py BOOK.epub | ProfileEPUB CATALOG WORKERS")
    for paragraph in paragraphs(sys.argv[1]):
        print(json.dumps(paragraph, ensure_ascii=False))
    print("null")
