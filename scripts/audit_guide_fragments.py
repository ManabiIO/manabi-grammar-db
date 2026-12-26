"""Check external guide destinations against private publisher snapshots."""
import argparse
from collections import Counter, defaultdict
from hashlib import sha256
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time
from urllib.parse import unquote, urldefrag, urlsplit

from content import public_catalog


def normalize(text):
    return " ".join(text.casefold().split())


class Page(HTMLParser):
    """Approximate document text without executing scripts or loading assets."""

    # Exact text directives must stay in one block. An inline tag can split
    # a word without adding whitespace, unlike a paragraph or table cell.
    BLOCKS = frozenset("""
        address article aside blockquote caption dd div dl dt fieldset figcaption
        figure footer form h1 h2 h3 h4 h5 h6 header hr li main nav ol p pre
        section table td th tr ul
    """.split())

    def __init__(self, raw):
        super().__init__()
        self.anchors = Counter()
        self.parts = []
        self.title = ""
        self.skip = []
        # Aozora Bunko declares Shift_JIS, including Windows extensions.
        charset = "cp932" if re.search(rb'charset\s*=\s*["\']?shift[-_]jis', raw[:4096], re.I) else "utf-8-sig"
        self.feed(raw.decode(charset))
        self.close()
        self.blocks = [normalize(s) for s in "".join(self.parts).split("\0")]
        self.text = " ".join(filter(None, self.blocks))

    def handle_starttag(self, tag, attrs):
        if tag in ("head", "title", "script", "style", "template", "noscript"):
            self.skip.append(tag)
            return
        if self.skip:
            return
        # An old-style name and id may refer to the same anchor element.
        self.anchors.update({value for key, value in attrs
                             if value and (key == "id" or (key == "name" and tag == "a"))})
        if tag in self.BLOCKS:
            self.parts.append("\0")
        elif tag == "br":
            self.parts.append(" ")

    def handle_endtag(self, tag):
        if self.skip and tag == self.skip[-1]:
            self.skip.pop()
        elif not self.skip and tag in self.BLOCKS:
            self.parts.append("\0")

    def handle_data(self, data):
        if self.skip in (["head", "title"], ["title"]):
            self.title += data
        elif not self.skip:
            self.parts.append(data.replace("\0", "\ufffd"))

    def check(self, fragment):
        if re.search(r"%(?![a-fA-F0-9]{2})", fragment):
            yield "invalid percent escape"
            return
        anchor, marker, directives = fragment.partition(":~:")
        if anchor:
            count = self.anchors[unquote(anchor, errors="strict")]
            if not count:
                yield "missing anchor"
            elif count > 1:
                yield "ambiguous anchor"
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
                elif not any(snippet in block for block in self.blocks):
                    yield "text crosses block boundary"
                else:
                    # Approximate English word boundaries only. Japanese
                    # segmentation needs a browser's language-aware matching.
                    end = first + len(snippet)
                    if ((first and re.fullmatch("[a-z0-9]{2}", self.text[first - 1:first + 1]))
                            or re.fullmatch("[a-z0-9]{2}", self.text[end - 1:end + 1])):
                        yield "partial word"


def targets(rows, *, all_guides=False):
    pages = defaultdict(lambda: defaultdict(set))
    for _, _, _, data in rows:
        for sections in data["info"].values():
            links = [
                *sections.get("Guides", []),
                *sections.get("Q&A", []),
                *(item for group in sections.get("Related", {}).values() for item in group),
            ]
            for guide in links:
                url, fragment = urldefrag(guide["url"])
                if fragment or all_guides:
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
    fetch = Path(os.path.abspath(fetch))
    if fetch.resolve() != fetch:
        raise ValueError(f"Unexpected snapshot directory: {fetch}")
    fetch.mkdir(parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(dir=fetch, prefix=".snapshot-", delete=False) as stage_file:
        stage_file.write(response.stdout)
        staged = Path(stage_file.name)
    try:
        os.chmod(staged, 0o644)
        os.link(staged, fetch / key)
    except FileExistsError:
        pass
    finally:
        staged.unlink(missing_ok=True)
    return response.stdout


ANSWER = re.compile(r"https://japanese\.stackexchange\.com/a/([1-9][0-9]*)")
PDF_PAGE = re.compile(r"page=[1-9][0-9]*")
PDF_PINS = Path(__file__).resolve().parents[1] / "references/guide-pdfs.json"


def audit_answers(answers, caches, fetch):
    # Stack Exchange can challenge HTML requests. Check public answer identities
    # through the official API in a single request per hundred answers instead.
    ids = sorted(answers)
    for start in range(0, len(ids), 100):
        batch = ids[start:start + 100]
        url = ("https://api.stackexchange.com/2.3/answers/" + ";".join(map(str, batch))
               + "?site=japanese&pagesize=100")
        try:
            data = json.loads(snapshot(url, caches, fetch))
            if not isinstance(data, dict) or not isinstance(data.get("items"), list) or data.get("has_more"):
                raise ValueError("invalid or incomplete Stack Exchange response")
            found = set()
            for item in data["items"]:
                key = item.get("answer_id") if isinstance(item, dict) else None
                if (type(key) is not int or key not in batch or key in found
                        or type(item.get("question_id")) is not int or item["question_id"] <= 0):
                    raise ValueError("invalid Stack Exchange answer identity")
                found.add(key)
            if start + 100 < len(ids) and data.get("backoff") and fetch:
                delay = data["backoff"]
                if type(delay) is not int or not 0 < delay <= 120:
                    yield {"url": url, "error": "Stack Exchange backoff, retry remaining batches later",
                           "rules": sorted(set.union(*(answers[k][1] for k in ids[start:])))}
                    return
                time.sleep(delay)
        except (OSError, ValueError, subprocess.CalledProcessError) as exc:
            yield {"url": url, "error": str(exc), "rules": sorted(set.union(*(answers[k][1] for k in batch)))}
            continue
        for key in batch:
            if key not in found:
                target, rules = answers[key]
                yield {"url": target, "error": "missing public answer", "rules": sorted(rules)}


def audit(pages, caches, fetch=None, *, all_guides=False):
    issues = []
    answers = {}
    pdfs = {url for url in pages if urlsplit(url).path.lower().endswith(".pdf")}
    pins = json.loads(PDF_PINS.read_text(encoding="utf-8")) if pdfs else {}
    for url, fragments in sorted(pages.items()):
        # Only bare answer permalinks can use the API. Any fragment still
        # requires the destination HTML, including on a Stack Exchange page.
        if all_guides and set(fragments) == {""} and (match := ANSWER.fullmatch(url)):
            answers[int(match[1])] = url, fragments[""]
            continue
        try:
            raw = snapshot(url, caches, fetch)
            if url in pdfs:
                digest = sha256(raw).hexdigest()
                for fragment, rules in sorted(fragments.items()):
                    target = url + ("#" + fragment if fragment else "")
                    if fragment and not PDF_PAGE.fullmatch(fragment):
                        error = "unsupported PDF page fragment"
                    elif not raw.startswith(b"%PDF-") or digest != pins.get(target):
                        error = "missing or mismatched PDF guide pin"
                    else:
                        continue
                    issues.append({"url": target, "error": error, "rules": sorted(rules)})
                continue
            page = Page(raw)
            if all_guides:
                title = normalize(page.title)
                if not page.text or not title:
                    raise ValueError("missing HTML title or document text")
                if re.match(r"404\b|page not found|access denied|just a moment\.{3}|ページが見つかりません", title):
                    raise ValueError("possible error or challenge page")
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
    issues.extend(audit_answers(answers, caches, fetch))
    report = {"pages": len(pages), "targets": sum(map(len, pages.values())), "issues": issues}
    if all_guides:
        report.update(htmlPages=len(pages) - len(answers) - len(pdfs), pdfDocuments=len(pdfs),
                      answerLinks=len(answers))
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cache", type=Path, nargs="*", help="existing snapshot directories")
    parser.add_argument("--fetch-missing", type=Path, help="download missing pages with curl into a new directory")
    parser.add_argument("--all-guides", action="store_true",
                        help="also check whole pages and direct Japanese Stack Exchange answer IDs")
    args = parser.parse_args()
    if not (args.cache or args.fetch_missing):
        parser.error("provide a snapshot directory or --fetch-missing")
    pages = targets(public_catalog()[0], all_guides=args.all_guides)
    if args.fetch_missing:
        fetch_path = Path(os.path.abspath(args.fetch_missing))
        if fetch_path.resolve() != fetch_path:
            parser.error(f"Unexpected symlink target: {args.fetch_missing}")
        fetch_path.mkdir(parents=True, exist_ok=True)
        args.fetch_missing = fetch_path
    report = audit(pages, args.cache, args.fetch_missing, all_guides=args.all_guides)
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return int(bool(report["issues"]))


if __name__ == "__main__":
    raise SystemExit(main())
