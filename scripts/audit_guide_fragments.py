"""Check external guide destinations against private publisher snapshots."""
import argparse
from collections import Counter, defaultdict
from hashlib import sha256
from html import unescape
from html.parser import HTMLParser
import json
import os
from pathlib import Path
import re
import subprocess
import tempfile
import time
from urllib.parse import quote, unquote, urldefrag, urlsplit

from content import ROOT, load_registry, public_catalog


def normalize(text):
    return " ".join(text.casefold().split())


def heading_key(url):
    """日本語NET reuses generated IDs such as i-3 across very different senses."""
    parsed = urlsplit(url)
    anchor = parsed.fragment.partition(":~:")[0]
    if parsed.hostname == "nihongokyoshi-net.com" and parsed.fragment:
        return urldefrag(url).url + "#" + (anchor or parsed.fragment)
    return None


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
        self.headings = {}
        self._sections = []
        self._heading = None
        self.parts = []
        self.title = ""
        self.canonicals = []
        self.skip = []
        # Aozora Bunko declares Shift_JIS, including Windows extensions.
        charset = "cp932" if re.search(rb'charset\s*=\s*["\']?shift[-_]jis', raw[:4096], re.I) else "utf-8-sig"
        self.feed(raw.decode(charset))
        self.close()
        self.blocks = [normalize(s) for s in "".join(self.parts).split("\0")]
        self.text = " ".join(filter(None, self.blocks))

    def handle_starttag(self, tag, attrs):
        if tag == "link" and self.skip == ["head"]:
            link = dict(attrs)
            if "canonical" in (link.get("rel") or "").casefold().split():
                self.canonicals.append(link.get("href") or "")
        if tag in ("head", "title", "script", "style", "template", "noscript"):
            self.skip.append(tag)
            return
        if self.skip:
            return
        # An old-style name and id may refer to the same anchor element.
        anchors = {value for key, value in attrs
                   if value and (key == "id" or (key == "name" and tag == "a"))}
        self.anchors.update(anchors)
        if tag in self.BLOCKS:
            self.parts.append("\0")
            self._heading = None
            if tag in ("h1", "h2", "h3", "h4", "h5", "h6"):
                self._heading = (tag, anchors, len(self.parts))
        elif tag == "br":
            self.parts.append(" ")
        elif self._heading:
            # Some publishers put the ID on an inline span inside the heading.
            self._heading[1].update(anchors)

    def handle_endtag(self, tag):
        if self.skip and tag == self.skip[-1]:
            self.skip.pop()
        elif not self.skip and tag in self.BLOCKS:
            if self._heading and tag == self._heading[0]:
                _, anchors, start = self._heading
                text = normalize("".join(self.parts[start:]))
                self.headings.update(dict.fromkeys(anchors, text))
                self._sections.append((int(tag[1]), start, anchors, text))
            self._heading = None
            self.parts.append("\0")

    def handle_data(self, data):
        if self.skip in (["head", "title"], ["title"]):
            self.title += data
        elif not self.skip:
            self.parts.append(data.replace("\0", "\ufffd"))

    def verify_grammar_entry(self, url):
        # Bunpro's から for cause and から for origin have the same title and level.
        parsed = urlsplit(url)
        if parsed.hostname == "bunpro.jp" and parsed.path.startswith("/grammar_points/"):
            if [unquote(link) for link in self.canonicals] != [unquote(urldefrag(url).url)]:
                raise ValueError("Changed Bunpro grammar entry")

    def _heading_paths(self):
        path = []
        for i, (rank, start, ids, text) in enumerate(self._sections):
            while path and path[-1][0] >= rank:
                path.pop()
            path.append((rank, text, ids))
            end = self._sections[i + 1][1] if i + 1 < len(self._sections) else len(self.parts)
            yield tuple(path), normalize("".join(self.parts[start:end]).replace("\0", " "))

    def heading_digest(self, fragment):
        """Bind an anchor or each unique text target to its heading hierarchy."""
        anchor, _, directives = fragment.partition(":~:")
        anchor = unquote(anchor, errors="strict")
        sections = list(self._heading_paths())
        def labels(path):
            return [(rank, text) for rank, text, _ in path]

        heading = None
        if anchor:
            if self.anchors[anchor] != 1 or not self.headings.get(anchor):
                raise ValueError("expected one anchored heading")
            heading = next(labels(path) for path, _ in sections if anchor in path[-1][2])
        paths = []
        for directive in directives.split("&") if directives else ():
            snippet = normalize(unquote(directive.partition("=")[2], errors="strict"))
            path = next((path for path, text in sections if snippet and snippet in text), None)
            if path is None:
                raise ValueError("text without a containing heading")
            if heading and not any(anchor in ids for _, _, ids in path):
                raise ValueError("text outside the anchored section")
            paths.append(labels(path))
        return sha256(json.dumps(heading or paths, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()

    def check_target(self, url):
        fragment = urlsplit(url).fragment
        errors = list(self.check(fragment))
        if errors:
            raise ValueError(", ".join(errors))
        if key := heading_key(url):
            pins = json.loads(HEADING_PINS.read_bytes())
            if not isinstance(pins, dict) or self.heading_digest(fragment) != pins.get(key):
                raise ValueError("missing or changed guide heading pin")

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


def is_word_guide(url):
    parsed = urlsplit(url)
    return ((parsed.hostname == "jisho.org" and parsed.path.startswith("/word/"))
            or (parsed.hostname == "openjlpt.com" and parsed.path.startswith("/en/vocabulary/"))
            or (parsed.hostname == "bunpro.jp" and parsed.path.startswith("/vocabs/")))


class _JishoPage(Page):
    """Read only visible entry identities and badges, excluding templates and scripts."""

    def __init__(self, raw):
        self.entries = 0
        self.ids = []
        self.levels = []
        self.badge = False
        super().__init__(raw)

    def handle_starttag(self, tag, attrs):
        super().handle_starttag(tag, attrs)
        if self.skip:
            return
        attrs = dict(attrs)
        classes = (attrs.get("class") or "").split()
        if tag == "div" and "concept_light" in classes:
            self.entries += 1
        if tag == "a":
            match = re.fullmatch(r"https://www\.edrdg\.org/jmwsgi/edform\.py\?svc=jmdict&sid=&q=(\d+)&a=2",
                                 attrs.get("href") or "")
            if match:
                self.ids.append(int(match[1]))
        if tag == "span" and "concept_light-tag" in classes and "label" in classes:
            self.badge = True

    def handle_endtag(self, tag):
        if tag == "span" and not self.skip:
            self.badge = False
        super().handle_endtag(tag)

    def handle_data(self, data):
        if self.badge and not self.skip and (label := re.fullmatch(r"JLPT N([1-5])", data.strip())):
            self.levels.append(label[1])
        super().handle_data(data)


def field_levels(page, label):
    """Match only the value block immediately following the publisher's field label."""
    blocks = [s for s in page.blocks if s]
    values = [value for key, value in zip(blocks, blocks[1:]) if key == label]
    if len(values) != 1:
        return []
    match = re.fullmatch(r"(?:jlpt )?n([1-5])", values[0])
    return [match[1]] if match else []


def word_levels(raw, url, jmdict_id):
    """Verify the word before using any rating. Unrated dictionary guides are valid."""
    if not is_word_guide(url) or type(jmdict_id) is not int or jmdict_id <= 0:
        raise ValueError("Expected a direct word guide and a lesson JMdict ID")
    if urlsplit(url).hostname == "jisho.org":
        page = _JishoPage(raw)
        if page.ids != [jmdict_id] or page.entries != 1:
            raise ValueError("Changed Jisho entry or JMdict identity")
        return page.levels
    if urlsplit(url).hostname == "openjlpt.com":
        expected = f"https://openjlpt.com/en/vocabulary/{jmdict_id}"
        links = re.findall(r'<link\s+rel="canonical"\s+href="([^"]+)"', raw.decode("utf-8"))
        if urldefrag(url).url != expected or links != [expected]:
            raise ValueError("Changed OpenJLPT entry or JMdict identity")
        return field_levels(Page(raw), "jlpt level")
    word = bunpro_entry(raw)
    if (word.get("type_snake") != "vocab" or type(word.get("jmdict_id")) is not int
            or word["jmdict_id"] != jmdict_id):
        raise ValueError("Changed Bunpro entry or JMdict identity")
    if not isinstance(word.get("jlpt_level"), str):
        raise ValueError("Invalid Bunpro word rating field")
    return re.findall(r"^N([1-5])$", word["jlpt_level"])


def bunpro_page(raw):
    """Both vocabulary and grammar pages include other entries with their own ratings."""
    payloads = re.findall(rb'<script\b[^>]*\bid="__NEXT_DATA__"[^>]*>(.*?)</script>', raw, re.S)
    if len(payloads) != 1:
        raise ValueError("Missing or ambiguous Bunpro entry data")
    try:
        page = json.loads(payloads[0])["props"]["pageProps"]
        if not isinstance(page["reviewable"], dict):
            raise ValueError("Invalid Bunpro entry data")
        return page
    except (KeyError, TypeError, json.JSONDecodeError) as exc:
        raise ValueError("Invalid Bunpro entry data") from exc


def bunpro_entry(raw):
    return bunpro_page(raw)["reviewable"]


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


def supplement_targets(rows):
    """Use the selected sense IDs to verify direct dictionary links."""
    pages = defaultdict(lambda: defaultdict(set))
    word_ids = {}
    for row in rows:
        rule = f"supplement:{row['id']}"
        entries = {int(match[1]) for ref in row["references"]
                   if (match := re.fullmatch(r"jmdict:([1-9][0-9]*)[.][1-9][0-9]*", ref))}
        if len(entries) == 1:
            word_ids[rule] = entries.pop()
        for guide in row["guides"]:
            url, fragment = urldefrag(guide["url"])
            # Preserve escapes in publisher URLs and encode literal Japanese paths.
            pages[quote(url, safe=":/?[]@!$&'()*+,;=%")][fragment].add(rule)
    return pages, word_ids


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
HEADING_PINS = ROOT / "references/guide-headings.json"


def answer_metadata_error(item, ref):
    """Flag snapshot changes for review without replacing the credited revision."""
    if item.get("is_accepted") is not True:
        return "imported answer is no longer marked accepted"
    if item.get("content_license") != "CC BY-SA 4.0":
        return "unexpected license on imported answer"
    owner = item.get("owner")
    if (not isinstance(owner, dict) or type(owner.get("user_id")) is not int
            or owner["user_id"] != ref["authorID"] or not isinstance(owner.get("display_name"), str)
            or unescape(owner["display_name"]) != ref["author"]):
        return "imported answer author differs from pinned credit"
    return None


def audit_answers(answers, caches, fetch, answer_refs):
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
            found = {}
            for item in data["items"]:
                key = item.get("answer_id") if isinstance(item, dict) else None
                if (type(key) is not int or key not in batch or key in found
                        or type(item.get("question_id")) is not int or item["question_id"] <= 0):
                    raise ValueError("invalid Stack Exchange answer identity")
                found[key] = item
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
            error = None
            if key not in found:
                error = "missing public answer"
            elif key in answer_refs:
                error = answer_metadata_error(found[key], answer_refs[key])
            if error:
                target, rules = answers[key]
                yield {"url": target, "error": error, "rules": sorted(rules)}


def audit(pages, caches, fetch=None, *, all_guides=False, word_ids=None, answer_refs=None):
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
            page.verify_grammar_entry(url)
            if is_word_guide(url):
                for rid in sorted(set.union(*fragments.values())):
                    word_levels(raw, url, (word_ids or {}).get(rid))
            if all_guides:
                title = normalize(page.title)
                if not page.text or not title:
                    raise ValueError("missing HTML title or document text")
                if re.match(r"404\b|page not found|access denied|just a moment\.{3}|ページが見つかりません", title):
                    raise ValueError("possible error or challenge page")
                if (url.startswith("https://www.kanshudo.com/grammar/")
                        and (title.startswith("grammar-poi search")
                             or "no grammar points were found matching search" in page.text)):
                    raise ValueError("Kanshudo returned search results instead of the linked grammar entry")
        except (OSError, ValueError, subprocess.CalledProcessError) as exc:
            issues.append({"url": url, "error": str(exc), "rules": sorted(set.union(*fragments.values()))})
            continue
        for fragment, rules in sorted(fragments.items()):
            target = url + "#" + fragment if fragment else url
            try:
                page.check_target(target)
            except (OSError, ValueError) as exc:
                issues.append({"url": target, "error": str(exc), "rules": sorted(rules)})
    issues.extend(audit_answers(answers, caches, fetch, answer_refs or {}))
    report = {"pages": len(pages), "targets": sum(map(len, pages.values())), "issues": issues}
    if all_guides:
        report.update(htmlPages=len(pages) - len(answers) - len(pdfs), pdfDocuments=len(pdfs),
                      answerLinks=len(answers))
        if answer_refs:
            report["importedAnswers"] = len(answers.keys() & answer_refs.keys())
    return report


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("cache", type=Path, nargs="*", help="existing snapshot directories")
    parser.add_argument("--fetch-missing", type=Path, help="download missing pages with curl into a new directory")
    modes = parser.add_mutually_exclusive_group()
    modes.add_argument("--word-guides", action="store_true",
                       help="check only direct dictionary guides that identify a JMdict entry")
    modes.add_argument("--answer-guides", action="store_true",
                       help="check direct Stack Exchange answers and imported answer credits")
    modes.add_argument("--all-guides", action="store_true",
                        help="also check whole pages and direct Japanese Stack Exchange answer IDs")
    modes.add_argument("--supplement", action="store_true",
                       help="check all supplemental lessons, including direct JMdict identities")
    args = parser.parse_args()
    if not (args.cache or args.fetch_missing):
        parser.error("provide a snapshot directory or --fetch-missing")
    whole_pages = args.all_guides or args.word_guides or args.answer_guides or args.supplement
    if args.supplement:
        pages, word_ids = supplement_targets(json.loads((ROOT / "references/supplement.json").read_bytes()))
    else:
        rows, _ = public_catalog()
        word_ids = {row["ruleID"]: row.get("jmdictId") for *_, row in rows}
        pages = targets(rows, all_guides=whole_pages)
    if args.word_guides:
        pages = {url: refs for url, refs in pages.items() if is_word_guide(url)}
    if args.answer_guides:
        pages = {url: refs for url, refs in pages.items() if ANSWER.fullmatch(url) and set(refs) == {""}}
    answer_refs = {}
    if args.all_guides or args.answer_guides:
        registry = load_registry(ROOT / "references/registry.json")
        answer_refs = {ref["answerID"]: ref for ref in registry["references"] if ref["sourceID"] == "jlse"}
    if args.fetch_missing:
        fetch_path = Path(os.path.abspath(args.fetch_missing))
        if fetch_path.resolve() != fetch_path:
            parser.error(f"Unexpected symlink target: {args.fetch_missing}")
        fetch_path.mkdir(parents=True, exist_ok=True)
        args.fetch_missing = fetch_path
    report = audit(pages, args.cache, args.fetch_missing, all_guides=whole_pages, word_ids=word_ids,
                   answer_refs=answer_refs)
    print(json.dumps(report, indent=2, ensure_ascii=False))
    return int(bool(report["issues"]))


if __name__ == "__main__":
    raise SystemExit(main())
