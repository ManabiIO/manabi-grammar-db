"""Resolve reviewed Japanese senses from pinned English Wiktionary revisions."""
import argparse
import hashlib
import json
from pathlib import Path
import re
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from build_source_catalog import write_catalog
from content import ROOT, collect_rows, load_registry

LIMIT = 2 * 1024 * 1024
BASE = "https://en.wiktionary.org/w/"


def select_definition(wikitext, selector):
    """Count definitions within the exact section, skipping quotations and examples."""
    path = selector["sectionPath"]
    wanted = selector["definitionPath"]
    if not path or path[0] != "Japanese" or not wanted or any(type(i) != int or i < 1 for i in wanted):
        raise ValueError("Expected a Japanese section and positive definition indices")
    sections, numbers, matches = [], [], []
    for line in wikitext.splitlines():
        heading = re.fullmatch(r"(={2,6})\s*(.+?)\s*\1", line)
        if heading:
            depth = len(heading[1])
            sections = [(n, s) for n, s in sections if n < depth]
            sections.append((depth, heading[2]))
            numbers.clear()
        elif [name for _, name in sections] == path and (item := re.fullmatch(r"(#+) (.+)", line)):
            depth = len(item[1])
            if depth > len(numbers) + 1:
                raise ValueError("Skipped Wiktionary definition depth")
            del numbers[depth:]
            if len(numbers) < depth:
                numbers.append(0)
            numbers[-1] += 1
            if numbers == wanted:
                matches.append(item[2])
    if len(matches) != 1:
        raise ValueError("Wiktionary selector must identify exactly one definition")
    return render_definition(matches[0])


def render_definition(line):
    """Render only the small, reviewed subset of Wiktionary inline syntax."""
    line = line.strip().rstrip("\u200b").strip()
    line = re.sub(r"^''\((after interrogatives)\)'' ", r"{{q|\1}} ", line)
    line = re.sub(r"\(''(someone does something)''\)$", r"(\1)", line)
    # A Japanese mention with gloss, romanization and an italicized grammatical
    # label. Consume the whole template before rejecting any other emphasis.
    line = re.sub(
        r"\{\{m\|ja\|([一-龯ぁ-ゖ]+)\|tr=([a-zōū]+)\|lit=([a-z ]+)"
        r"\|pos=([A-Za-z ]+)''(-[a-z]+)'' ([a-z]+)\}\}",
        r"\1 (\2, literally “\3”, \4\5 \6)", line,
    )
    if re.search(r"[<>]|''|https?://|[\x00-\x1f\u200b]", line):
        raise ValueError("Unsupported Wiktionary markup")
    # Accept only section links with explicit display text. A target
    # containing a namespace or an undisplayed anchor stays unsupported.
    anchor = r"[a-z]+#(?:Verb(?: 2)?|Pronoun|English:_appear)\|([a-z]+)"
    link = r"([^\[\]{}|:#=]+)(?:\|([^\[\]{}|=]+))?"
    line = re.sub(r"\[\[(?:" + anchor + "|" + link + r")\]\]", lambda m: m[1] or m[3] or m[2], line)
    if "[" in line or "]" in line:
        raise ValueError("Unsupported Wiktionary link")

    # Expand only simple display terms. Keep explicit transliterations, and
    # ignore only a kana category sort key at the end of a Japanese label.
    line = re.sub(r"\{\{m\|ja\|([ぁ-ゖ]+)\|tr=([a-z]+)\}\}", r"\1 (\2)", line)
    line = re.sub(r"\{\{ja-r\|(-?[ぁ-ゖ]+)\}\}", r"\1", line)
    line = re.sub(r"\{\{lang\|ja\|([ぁ-ゖ一-龯]+)\}\}", r"\1", line)
    line = re.sub(r"\{\{see\|ja\|([ぁ-ゖ]+)\|tr=([a-z]+)\|noast=1\}\}$", r"see \1 (\2)", line)
    line = re.sub(r" \{\{\+obj\|ja\|(verb in) \{\{ja-lg\|(ren'yōkei)\}\}\}\}$", r" (\1 \2)", line)
    line = re.sub(r"\{\{w\|([a-z]+(?: [a-z]+)*)\}\}", r"\1", line)
    line = re.sub(r"^(\{\{(?:lb|label)\|ja\|[^{}=]+)\|sort=[ぁ-ゖ]+(\}\} )", r"\1\2", line)
    line = re.sub(r"\{\{lit\|nocap=1\|([a-z]+(?: [a-z]+| \([a-z ]+\))*)\}\}$",
                  r"literally “\1”", line)
    alternative = re.fullmatch(
        r"(\{\{lb\|ja\|more\|_\|emphatic\}\} )?"
        r"\{\{(?:alternative form of|alt of|alt form)\|ja\|([ぁ-ゖ一-龯]+)"
        r"(?:\|tr=([a-zōū]+))?(?:\|t=([a-z]+(?: [a-z]+)*))?\}\}", line,
    )
    if alternative:
        label, term, reading, gloss = alternative.groups()
        line = (label or "") + "alternative form of " + term
        if reading:
            line += f" ({reading})"
        if gloss:
            line += f" (“{gloss}”)"
    if "=" in line:
        raise ValueError("Unsupported Wiktionary parameter")

    prefix = ""
    date = re.match(r"\{\{defdate\|(from (?:early [1-9][0-9]00s|[1-9][0-9]{2,3}))\}\} ", line)
    if date:
        prefix = f"({date[1]}) "
        line = line[date.end():]
    spelling = re.match(r"\{\{ja-def\|([ぁ-ゖ一-龯]+(?:\|[ぁ-ゖ一-龯]+)*)\}\} ", line)
    if spelling:
        prefix += "(" + spelling[1].replace("|", ", ") + ") "
        line = line[spelling.end():]
    label = re.match(r"\{\{(?:lb|label)\|ja\|([^{}]+)\}\} ", line)
    if label:
        # Wiktionary uses |_| to join adjacent label words without a comma.
        labels = label[1].replace("|_|", " ").split("|")
        supported = {
            "informal", "familiar", "men's speech", "colloquial", "idiomatic", "time",
            "formal", "literary", "interrogative", "emphatic", "conjunctive", "after a phrase",
            "with transitive verb", "with intransitive verb", "women's speech", "dated",
            "temporal", "spatial", "negative polarity", "used with negative verbs",
            "after a plain verb", "after a verb in the past tense",
            "suffix", "in a question", "final", "with units", "mild emphatic", "more emphatic",
            "in a conditional phrase in -ば or -たら", "male speech in modern Japanese",
            "added after the dictionary form of a verb", "added after the stem form of a verb",
        }
        if not set(labels) <= supported:
            raise ValueError("Unsupported Wiktionary label")
        prefix += "(" + ", ".join(labels) + ") "
        line = line[label.end():]
    qualifier = re.match(r"\{\{q\|([^{}|]+)\}\} ", line)
    if qualifier:
        prefix += f"({qualifier[1]}) "
        line = line[qualifier.end():]
    line = re.sub(r" \{\{defdate\|(from [1-9][0-9]{2,3})\}\}$", r" (\1)", line)
    line = re.sub(r" \{\{(?:gl|gloss)\|([^{}|]+)\}\}$", r" (\1)", line)
    text = re.sub(r"\{\{(?:ng|non-gloss|n-g)\|([^{}|]+)\}\}", r"\1", line).strip()
    if not text or re.search(r"[{}|]", text):
        raise ValueError("Unsupported Wiktionary markup")
    return prefix + text[0].upper() + text[1:] + ("" if text.endswith((".", "!", "?", "…")) else ".")


def download(reference):
    revision = reference["revision"]
    query = urlencode({"action": "query", "revids": revision, "prop": "revisions",
                       "rvprop": "ids|content", "rvslots": "main", "format": "json"})
    request = Request(BASE + "api.php?" + query, headers={
        "User-Agent": "ManabiGrammarReferenceBuild/1.0 (+https://manabi.io)"
    })
    with urlopen(request, timeout=30) as response:
        payload = response.read(LIMIT + 1)
    if len(payload) > LIMIT:
        raise ValueError("Oversized Wiktionary response")
    pages = json.loads(payload).get("query", {}).get("pages", {})
    page = pages.get(str(reference["pageID"]), {})
    revisions = page.get("revisions", [])
    if (len(pages) != 1 or page.get("pageid") != reference["pageID"]
            or page.get("title") != reference["pageTitle"] or len(revisions) != 1
            or revisions[0].get("revid") != revision):
        raise ValueError(f"Unexpected Wiktionary identity for revision {revision}")
    value = revisions[0].get("slots", {}).get("main", {}).get("*")
    if not isinstance(value, str):
        raise ValueError("Missing Wiktionary revision text")
    return value.encode("utf-8")


def read_revision(reference, cache, offline):
    revision, sha = reference["revision"], reference["wikitextSHA256"]
    path = cache / f"{revision}-{sha}.wikitext"
    if path.resolve() != path:
        raise ValueError(f"Unexpected cache path: {path}")
    exists = path.exists()
    if exists:
        with path.open("rb") as file:
            data = file.read(LIMIT + 1)
    elif offline:
        raise ValueError(f"Missing pinned revision: {path}")
    else:
        data = download(reference)
    if len(data) > LIMIT or hashlib.sha256(data).hexdigest() != sha:
        raise ValueError(f"Wiktionary SHA-256 mismatch for revision {revision}")
    text = data.decode("utf-8")
    if not exists:
        cache.mkdir(parents=True, exist_ok=True)
        with path.open("xb") as file:
            file.write(data)
    return text


def build_catalog(cache, offline=False, root=ROOT):
    registry = load_registry(root / "references/registry.json")
    source = next((s for s in registry["sources"] if s["id"] == "wiktionary"), None)
    if (not source or source["licenseID"] != "CC-BY-SA-4.0"
            or source["licenseURL"] != "https://creativecommons.org/licenses/by-sa/4.0/"
            or not source["attribution"].strip() or not source["modifications"].strip()):
        raise ValueError("Expected English Wiktionary attribution and CC BY-SA 4.0")
    references = {r["id"]: r for r in registry["references"] if r["sourceID"] == "wiktionary"}
    entries, used, identities = [], set(), {}
    for language, _, _, data in collect_rows(root, registry=registry):
        for binding in data.get("referenceBindings", []):
            for key in binding["references"]:
                if key not in references:
                    continue
                ref = references[key]
                if (language, binding["readerLanguage"], ref["contentLanguage"]) != ("ja", "en", "en"):
                    raise ValueError(f"Unsupported Wiktionary language binding: {key}")
                revision = ref["revision"]
                identity = (ref["pageID"], ref["pageTitle"], ref["wikitextSHA256"])
                if identities.setdefault(revision, identity) != identity:
                    raise ValueError(f"Conflicting Wiktionary page identities for revision {revision}")
                text = read_revision(ref, cache.absolute(), offline)
                base = BASE + "index.php?title=" + quote(ref["pageTitle"], safe="")
                entries.append({
                    "ruleID": data["ruleID"], "ruleVersion": data["ruleVersion"], "referenceID": key,
                    "title": ref["title"], "pageID": ref["pageID"], "pageTitle": ref["pageTitle"],
                    "revision": revision, "wikitextSHA256": ref["wikitextSHA256"], "selector": ref["selector"],
                    "reviewedAt": ref["reviewedAt"], "contentLanguage": "en", "targetLanguage": "ja",
                    "excerpt": select_definition(text, ref["selector"]),
                    "sourceURL": f"{base}&oldid={revision}#Japanese", "historyURL": base + "&action=history",
                })
                used.add(key)
    if not entries or used != references.keys():
        raise ValueError("Every Wiktionary selector must have a current rule binding")
    return {"schemaVersion": 1, "source": source, "entries": entries}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--cache", required=True, type=Path, help="directory for SHA-pinned .wikitext files")
    parser.add_argument("--offline", action="store_true", help="require all revisions in the cache")
    parser.add_argument("--output", required=True, type=Path, help="new JSON file")
    args = parser.parse_args()
    try:
        write_catalog(args.output, build_catalog(args.cache, args.offline))
    except (OSError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
