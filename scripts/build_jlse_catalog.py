"""Extract reviewed opening paragraphs from pinned Japanese Language Stack Exchange answers."""
import argparse
import gzip
import hashlib
import html
import io
import json
from pathlib import Path
import re
from urllib.request import Request, urlopen

from build_source_catalog import write_catalog
from content import ROOT, collect_rows, load_registry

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
    first, end, _ = body.partition("</p>")
    if not end or not first.startswith("<p>"):
        raise ValueError("Expected an opening paragraph")
    # One pass over flat inline elements. Never discard arbitrary markup,
    # nested tags, hyperlinks to other sites or the text of a citation.
    inline = (r"<(strong|em|code)>([^<>]+)</\1>"
              r'|<a href="(https://japanese\.stackexchange\.com/a/[1-9][0-9]*/[1-9][0-9]*)">([^<>]+)</a>')
    text = re.sub(inline, lambda m: m[2] if m[1] else f"{m[4]} ({m[3]})", first[3:])
    excerpt = html.unescape(text).strip()
    if not excerpt or re.search(r"[<>\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ufffd]", excerpt):
        raise ValueError("Unsupported opening paragraph markup or damaged text")
    return excerpt


def read_answer(ref, cache, offline):
    path = cache.absolute() / (ref["revisionGUID"] + ".json")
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
        with path.open("xb") as file:
            file.write(payload)
    return excerpt


def build_catalog(cache, offline=False, root=ROOT):
    registry = load_registry(root / "references/registry.json")
    source = next((s for s in registry["sources"] if s["id"] == "jlse"), None)
    if not source or source["licenseID"] != "CC-BY-SA-4.0":
        raise ValueError("Expected Japanese Language Stack Exchange under CC BY-SA 4.0")
    refs = {r["id"]: r for r in registry["references"] if r["sourceID"] == "jlse"}
    entries, used = [], set()
    for language, _, _, data in collect_rows(root, registry=registry):
        for binding in data.get("referenceBindings", []):
            for key in binding["references"]:
                if key not in refs:
                    continue
                if language != "ja" or binding["readerLanguage"] != "en":
                    raise ValueError(f"Unsupported answer binding: {key}")
                ref = refs[key]
                entries.append({
                    **{k: v for k, v in ref.items() if k != "id"}, "referenceID": key,
                    "ruleID": data["ruleID"], "ruleVersion": data["ruleVersion"],
                    "excerpt": read_answer(ref, cache, offline),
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
