"""Check guide anchors and text directives against local publisher HTML snapshots."""
import argparse
from collections import defaultdict
from hashlib import sha256
from html.parser import HTMLParser
import json
from pathlib import Path
import re
import subprocess
import time
from urllib.parse import unquote, urldefrag, urlsplit

from content import public_catalog


def normalize(text):
    return " ".join(text.casefold().split())


class Page(HTMLParser):
    """Approximate document text without executing scripts or loading assets."""

    def __init__(self, raw):
        super().__init__()
        self.anchors = set()
        self.parts = []
        self.skip = []
        # Aozora Bunko declares Shift_JIS, including Windows extensions.
        charset = "cp932" if re.search(rb'charset\s*=\s*["\']?shift[-_]jis', raw[:4096], re.I) else "utf-8-sig"
        self.feed(raw.decode(charset))
        self.close()
        self.text = normalize("".join(self.parts))

    def handle_starttag(self, tag, attrs):
        if tag in ("head", "script", "style", "template", "noscript"):
            self.skip.append(tag)
            return
        if self.skip:
            return
        for key, value in attrs:
            if value and (key == "id" or (key == "name" and tag == "a")):
                self.anchors.add(value)
        if tag in ("br", "p", "div", "li", "tr", "td", "th", "h1", "h2", "h3", "h4", "h5", "h6"):
            self.parts.append(" ")

    def handle_endtag(self, tag):
        if self.skip and tag == self.skip[-1]:
            self.skip.pop()

    def handle_data(self, data):
        if not self.skip:
            self.parts.append(data)

    def check(self, fragment):
        if re.search(r"%(?![a-fA-F0-9]{2})", fragment):
            yield "invalid percent escape"
            return
        anchor, marker, directives = fragment.partition(":~:")
        if anchor and unquote(anchor, errors="strict") not in self.anchors:
            yield "missing anchor"
        if marker:
            for directive in directives.split("&"):
                key, _, value = directive.partition("=")
                # Only exact snippets are currently used. Never count the component
                # words of an unverified range or context selector as a match.
                if key != "text" or "," in value:
                    yield "unsupported directive"
                    continue
                snippet = normalize(unquote(value, errors="strict"))
                first = self.text.find(snippet)
                if not snippet or first < 0:
                    yield "missing text"
                elif self.text.find(snippet, first + 1) >= 0:
                    # A fallback anchor does not scope a browser's text search.
                    yield "ambiguous text"


def targets(rows):
    pages = defaultdict(lambda: defaultdict(set))
    for _, _, _, data in rows:
        for sections in data["info"].values():
            for guide in sections.get("Guides", []):
                url, fragment = urldefrag(guide["url"])
                if fragment:
                    pages[url][fragment].add(data["ruleID"])
    return pages


def snapshot(url, caches, fetch):
    key = sha256(url.encode()).hexdigest()
    for cache in caches:
        path = cache / key
        if path.is_file() and not path.is_symlink():
            return path.read_bytes()
    if not fetch:
        raise FileNotFoundError("missing snapshot " + key)
    if urlsplit(url).scheme != "https":
        raise ValueError("expected HTTPS guide")
    time.sleep(1)
    response = subprocess.run([
        "curl", "--proto", "=https", "--fail", "--silent", "--show-error", "--location",
        "--max-time", "30", "--max-filesize", "10000000", "--user-agent",
        "ManabiGrammarDB/1.0 (guide QA; https://github.com/ManabiIO/manabi-grammar-db)", "--", url,
    ], check=True, stdout=subprocess.PIPE)
    with (fetch / key).open("xb") as out:
        out.write(response.stdout)
    return response.stdout


def audit(pages, caches, fetch=None):
    issues = []
    for url, fragments in sorted(pages.items()):
        try:
            page = Page(snapshot(url, caches, fetch))
        except (OSError, ValueError, subprocess.CalledProcessError) as exc:
            issues.append({"url": url, "error": str(exc), "rules": sorted(set.union(*fragments.values()))})
            continue
        for fragment, rules in sorted(fragments.items()):
            try:
                errors = list(page.check(fragment))
            except UnicodeError as exc:
                errors = [str(exc)]
            if errors:
                issues.append({"url": url + "#" + fragment, "error": ", ".join(errors), "rules": sorted(rules)})
    return {"pages": len(pages), "targets": sum(map(len, pages.values())), "issues": issues}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cache", type=Path, nargs="*", help="existing HTML snapshot directories")
    parser.add_argument("--fetch-missing", type=Path, help="download missing pages with curl into a new directory")
    args = parser.parse_args()
    if not (args.cache or args.fetch_missing):
        parser.error("provide a snapshot directory or --fetch-missing")
    pages = targets(public_catalog()[0])
    if args.fetch_missing:
        args.fetch_missing = args.fetch_missing.resolve()
        args.fetch_missing.mkdir()
    report = audit(pages, args.cache, args.fetch_missing)
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return int(bool(report["issues"]))


if __name__ == "__main__":
    raise SystemExit(main())
