"""Extract reviewed passages from pinned Japanese Language Stack Exchange answers."""
import argparse
import gzip
import hashlib
import html
import io
import json
import os
from pathlib import Path
import re
import tempfile
from urllib.request import Request, urlopen

from build_source_catalog import write_catalog
from content import REGISTRY_SCHEMA, ROOT, collect_rows, load_registry

SITE = "https://japanese.stackexchange.com"
LIMIT = 1024 * 1024


def select_answer(payload, ref):
    items = json.loads(payload).get("items", [])
    if len(items) != 1:
        raise ValueError("Expected exactly one answer revision")
    item = items[0]
    author = item.get("user", {})
    if (item.get("post_type") != "answer" or item.get("post_id") != ref["answerID"]
            or item.get("revision_guid") != ref["revisionGUID"]
            or item.get("revision_number") != ref["revisionNumber"]
            or item.get("content_license") != "CC BY-SA 4.0"
            or author.get("user_id") != ref["authorID"] or not isinstance(author.get("display_name"), str)
            or html.unescape(author["display_name"]) != ref["author"]):
        raise ValueError("Unexpected answer revision, author or license")
    body = item.get("body")
    if not isinstance(body, str) or hashlib.sha256(body.encode()).hexdigest() != ref["bodySHA256"]:
        raise ValueError("Answer body SHA-256 mismatch")
    return select_blocks(body, ref["selector"])


def render_inline(raw):
    """Preserve labels and destinations, including bare internal permalinks."""
    internal = (r"https://japanese\.stackexchange\.com/"
                r"(?:[aq]/[1-9][0-9]*/[1-9][0-9]*|questions/linked/[1-9][0-9]*\?lq=1)")
    inline = (r"<(strong|em|code)>([^<>]+)</\1>"
              rf'|<a href="({internal})">([^<>]+)</a>')

    def plain(match):
        if match[1]:
            return match[2]
        url, label = match[3], match[4]
        return label if label == url else f"{label} ({url})"

    text = html.unescape(re.sub(inline, plain, raw)).strip()
    if not text or re.search(r"[<>\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ufffd]", text):
        raise ValueError("Unsupported answer markup or damaged text")
    return text


def render_list(raw, ordered):
    lines = []
    rest = raw.strip()
    while rest:
        item = re.match(r"<li>(.*?)</li>", rest, re.S)
        if not item:
            raise ValueError("Expected flat answer list items")
        prefix = f"{len(lines) + 1}. " if ordered else "• "
        lines.append(prefix + render_inline(item[1]))
        rest = rest[item.end():].lstrip()
    if not lines:
        raise ValueError("Empty answer list")
    return "\n".join(lines)


def read_linked_list(body):
    """Read text bullets followed by one level of bare Japanese Stack Exchange question links."""
    if not body.startswith("<ul>"):
        raise ValueError("Expected a linked answer list")
    rest = body[4:].lstrip()
    lines = []
    while rest.startswith("<li>"):
        item = re.match(r"<li>([^<>]+)<ul>\s*", rest)
        if not item:
            raise ValueError("Expected a label and a question list")
        lines.append("• " + render_inline(item[1]))
        rest = rest[item.end():]
        links = []
        while rest.startswith("<li>"):
            link = re.match(r'<li><a href="(https://japanese\.stackexchange\.com/q/[1-9][0-9]*/[1-9][0-9]*)">'
                            r'\1</a></li>\s*', rest)
            if not link:
                raise ValueError("Expected a self-labelled question permalink")
            links.append("  • " + link[1])
            rest = rest[link.end():]
        close = re.match(r"</ul>\s*</li>\s*", rest)
        if not links or not close:
            raise ValueError("Incomplete question list")
        lines.extend(links)
        rest = rest[close.end():]
    if not lines or not rest.startswith("</ul>"):
        raise ValueError("Incomplete linked answer list")
    return "\n".join(lines), rest[5:].lstrip()


def passage_block(body, tag):
    """Read one reviewed unit at the cursor, never search forward into another block."""
    if tag == "secondItem":
        match = re.match(r"<ol>\s*<li>([^<>]+)</li>\s*<li>([^<>]+)</li>\s*(?=<li>|</ol>)", body)
        if not match:
            raise ValueError("Expected two plain opening list items")
        render_inline(match[1])
        return render_inline(match[2]), body[match.end():]
    if tag in ("quote", "illustration"):
        match = re.match(r"<blockquote>\s*<p>(.*?)</p>\s*</blockquote>", body, re.S)
        if not match:
            raise ValueError("Expected a single answer illustration or skipped quotation")
        raw = match[1]
        if tag == "quote":
            # Only a skipped quotation may contain a line break or emphasis.
            return "\n".join(map(render_inline, raw.split("<br />\n"))), body[match.end():].lstrip()
        if "<" in raw or ">" in raw:
            raise ValueError("Expected plain text inside the author's illustration")
        return render_inline(raw), body[match.end():].lstrip()

    block = tag if tag in ("h3", "ul") else "p"
    start = f"<{block}>"
    before, end, rest = body.partition(f"</{block}>")
    if not end or not before.startswith(start):
        raise ValueError(f"Expected answer block {block}")
    raw = before[len(start):]
    if tag == "ul":
        return render_list(raw, False), rest.lstrip()
    if tag == "firstLine":
        raw, br, following = raw.partition("<br />\n")
        if not br or not following.strip():
            raise ValueError("Expected a line break followed by more text")
    elif tag in ("secondSentence", "firstTwoSentences"):
        # The two reviewed openings are plain prose, with neither abbreviations
        # nor inline links. Include both sentences only for the comparison.
        match = re.fullmatch(r"([^<>.!?。！？\n]+\.) ([^<>.!?。！？\n]+\.) [^<>\n]+", raw)
        if not match:
            raise ValueError("Expected two plain opening sentences with following context")
        raw = match[2] if tag == "secondSentence" else raw[:match.end(2)]
    elif tag == "p":
        # Preserve the contributor's Jisho citation in the suffix comparison.
        raw = re.sub(r'<a href="(https://jisho\.org/search/(?:%[A-F0-9]{2})+)" '
                     r'rel="nofollow noreferrer">([^<>]+)</a>', r'\2 (\1)', raw)
    return render_inline(raw), rest.lstrip()


def select_passage(body, selector):
    """Check both the reviewed prefix structure and the final displayed UTF-8 text."""
    path = selector["path"]
    if (selector.keys() != {"path", "excerptSHA256"}
            or path not in REGISTRY_SCHEMA["$defs"]["reviewedAnswerPath"]["enum"]):
        raise ValueError("Unreviewed answer passage")
    for tag in path["skip"]:
        if tag == "p":
            # The introduction to the comparison cites a dictionary. Never
            # enable this destination in a selected paragraph.
            lead, end, rest = body.partition("</p>")
            lead = re.sub(r'<a href="https://kotobank\.jp/word/(?:%[A-F0-9]{2})+-[1-9][0-9]*" '
                          r'rel="nofollow noreferrer">([^<>]+)</a>', r'\1', lead)
            body = lead + end + rest
        _, body = passage_block(body, tag)
    blocks = []
    for tag in path["take"]:
        text, body = passage_block(body, tag)
        blocks.append(text)
    excerpt = "\n\n".join(blocks)
    if hashlib.sha256(excerpt.encode()).hexdigest() != selector["excerptSHA256"]:
        raise ValueError("Rendered answer excerpt SHA-256 mismatch")
    return excerpt


def select_blocks(body, selector):
    """Read a contiguous excerpt from an explicitly reviewed HTML prefix."""
    if isinstance(selector, dict) and "path" in selector:
        return select_passage(body, selector)
    if selector == "firstSentence":
        # Only a plain opening statement with a reviewed full stop inside the paragraph.
        match = re.match(r"<p>([^<>.!?。！？\n]+\.) [^<>\n]+</p>", body)
        if not match:
            raise ValueError("Expected a plain opening sentence")
        return render_inline(match[1])
    if selector == "firstParagraph":
        selector = {"skip": [], "take": ["p"]}
    if (not isinstance(selector, dict) or selector.keys() != {"skip", "take"}
            or not all(isinstance(tags, list) for tags in selector.values())
            or len(selector["skip"]) > 3 or not selector["take"]
            or (len(selector["take"]) > 3 and selector["take"] != ["p", "ul", "p", "ul"])):
        raise ValueError("Invalid answer selector")
    result = []
    for operation in ("skip", "take"):
        for tag in selector[operation]:
            allowed = ("p", "h2", "h3") if operation == "skip" else ("p", "h2", "ul", "ol", "pattern", "linkedList")
            if tag not in allowed:
                raise ValueError("Unsupported answer block")
            if tag == "linkedList":
                text, body = read_linked_list(body)
                result.append(text)
                continue
            if tag == "pattern":
                # A contributor's bilingual template, not a general quotation
                # extractor. Require two plain lines with identical placeholders.
                match = re.match(r"<blockquote>\s*<p>([^<>\n]+)<br />\n([^<>\n]+)</p>\s*</blockquote>", body)
                if not match:
                    raise ValueError("Expected a two-line answer pattern")
                lines = [render_inline(line) for line in match.groups()]
                if any(re.findall(r"\[[A-Z]\]", line) != ["[A]", "[B]", "[C]"] for line in lines):
                    raise ValueError("Mismatched answer pattern slots")
                result.append("\n".join(lines))
                body = body[match.end():].lstrip()
                continue
            # Never search past a quote, list or other container for a match.
            start, end = f"<{tag}>", f"</{tag}>"
            block, close, rest = body.partition(end)
            if not close or not block.startswith(start):
                raise ValueError(f"Expected answer block {tag}")
            raw = block[len(start):]
            body = rest.lstrip()
            if operation == "skip":
                # A skipped paragraph can cite a dictionary. Never copy external
                # links into the excerpt or skip past nested markup.
                raw = re.sub(r'<a href="https://dictionary\.goo\.ne\.jp/word/(?:%[A-F0-9]{2})+/" '
                             r'rel="nofollow noreferrer">([^<>]+)</a>', r'\1', raw)
                render_inline(raw)
            elif tag in ("ol", "ul"):
                result.append(render_list(raw, tag == "ol"))
            else:
                result.append(render_inline(raw))
    return "\n\n".join(result)


def read_answer(ref, cache, offline):
    path = Path(os.path.abspath(cache)) / (ref["revisionGUID"] + ".json")
    if path != path.resolve():
        raise ValueError(f"Unexpected cache path: {path}")
    exists = path.exists()
    if exists:
        with path.open("rb") as file:
            payload = file.read(LIMIT + 1)
    elif offline:
        raise ValueError(f"Missing pinned answer: {path}")
    else:
        url = ("https://api.stackexchange.com/2.3/revisions/" + ref["revisionGUID"]
               + "?site=japanese&filter=withbody")
        with urlopen(Request(url, headers={"User-Agent": "ManabiGrammarReferenceBuild/1.0 (+https://manabi.io)"}),
                     timeout=30) as response:
            payload = response.read(LIMIT + 1)
        if len(payload) <= LIMIT and payload.startswith(b"\x1f\x8b"):
            with gzip.GzipFile(fileobj=io.BytesIO(payload)) as stream:
                payload = stream.read(LIMIT + 1)
    if len(payload) > LIMIT:
        raise ValueError("Oversized answer response")
    excerpt = select_answer(payload, ref)
    if not exists:
        path.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.NamedTemporaryFile(dir=path.parent, prefix=".jlse-", delete=False) as stage_file:
            stage_file.write(payload)
            staged = Path(stage_file.name)
        try:
            os.chmod(staged, 0o644)
            os.link(staged, path)
        except FileExistsError:
            pass
        finally:
            staged.unlink(missing_ok=True)
    return excerpt


def build_catalog(cache, offline=False, root=ROOT):
    registry = load_registry(root / "references/registry.json")
    source = next((s for s in registry["sources"] if s["id"] == "jlse"), None)
    if (not source or source["licenseID"] != "CC-BY-SA-4.0"
            or source.get("licenseURL") != "https://creativecommons.org/licenses/by-sa/4.0/"
            or not source.get("attribution", "").strip()
            or not source.get("modifications", "").strip()):
        raise ValueError("Expected Japanese Language Stack Exchange under CC BY-SA 4.0")
    refs = {r["id"]: r for r in registry["references"] if r["sourceID"] == "jlse"}
    cache_dir = Path(os.path.abspath(cache))
    entries, used, excerpts = [], set(), {}
    for language, _, _, data in collect_rows(root, registry=registry):
        for binding in data.get("referenceBindings", []):
            for key in binding["references"]:
                if key not in refs:
                    continue
                if language != "ja" or binding["readerLanguage"] != "en":
                    raise ValueError(f"Unsupported answer binding: {key}")
                ref = refs[key]
                cache_key = (ref["revisionGUID"], ref["bodySHA256"])
                if cache_key not in excerpts:
                    excerpts[cache_key] = read_answer(ref, cache_dir, offline)
                entries.append({
                    **{k: v for k, v in ref.items() if k != "id"}, "referenceID": key,
                    "ruleID": data["ruleID"], "ruleVersion": data["ruleVersion"],
                    "excerpt": excerpts[cache_key],
                    "sourceURL": f"{SITE}/a/{ref['answerID']}",
                    "authorURL": f"{SITE}/users/{ref['authorID']}",
                    "revisionURL": f"{SITE}/revisions/{ref['answerID']}/{ref['revisionNumber']}",
                })
                used.add(key)
    if not used or used != refs.keys():
        raise ValueError("Every selected answer must have a current binding")
    return {"schemaVersion": 1, "source": source, "entries": entries}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--offline", action="store_true")
    parser.add_argument("--output", type=Path, required=True)
    args = parser.parse_args()
    try:
        write_catalog(args.output, build_catalog(args.cache, args.offline))
    except (OSError, ValueError, EOFError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
