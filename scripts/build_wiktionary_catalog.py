"""Resolve reviewed Japanese senses from pinned English or Japanese Wiktionary revisions."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import tempfile
from urllib.parse import quote, urlencode
from urllib.request import Request, urlopen

from build_source_catalog import write_catalog
from content import ROOT, collect_rows, load_registry

LIMIT = 2 * 1024 * 1024
EDITIONS = {"en": "wiktionary", "ja": "jawiktionary"}
JA_HEADINGS = {
    "{{ja}}": "日本語", "{{L|ja}}": "日本語", "{{ojp}}": "古典日本語", "{{L|ojp}}": "古典日本語",
    "{{adj}}": "形容詞", "{{etym}}1": "語源1", "{{noun}}：並": "名詞：並",
    "{{adverb}}": "副詞", "{{parti}}": "助詞", "{{suffix}}": "接尾辞", "{{conj}}": "接続詞",
    "{{noun}}": "名詞", "{{verb}}": "動詞", "{{verb}}：掛ける": "動詞：掛ける",
    "{{suffix}}：毎": "接尾辞：毎", "{{auxverb}}": "助動詞", "{{adv}}": "副詞", "{{noun}}・事": "名詞・事",
    "{{verb}}:為る・成る": "動詞:為る・成る",
}


# These source lines label the etymology after a break, even when the definition
# itself is unnumbered. Render the complete definition without the separate etymology.
JA_DIALECT_ETYMOLOGY = (
    r"<br>\s*語源：(?:「\[\[へん\]\]」と同じく、)?「[^<>「」]+」"
    r"(?:が転じたもの|の略|の転)。?(?:「せん」の非口腔音化。)?"
)


def wiki_base(reference):
    source = reference.get("sourceID", "wiktionary")
    if source not in EDITIONS.values():
        raise ValueError("Unknown Wiktionary edition")
    return "https://ja.wiktionary.org/w/" if source == "jawiktionary" else "https://en.wiktionary.org/w/"


def render_japanese(line):
    """Preserve Japanese punctuation and wording, including simple links, emphasis and readings."""
    term = r"[ぁ-ゖァ-ヺ一-龯ー々]+"
    link = rf"\[\[({term})(?:\|({term}))?\]\]"
    line = re.sub(r"'''([ぁ-ゖ]+)'''", r"\1", line)
    line = re.sub(r"\{\{ふりがな\|([一-龯]+)\|([ぁ-ゖ]+)\}\}", r"\1（\2）", line)
    line = re.sub(r"'{3}(\[\[[ぁ-ゖ]+\]\])'{3}", r"\1", line)
    line = re.sub(JA_DIALECT_ETYMOLOGY + "$", "", line)
    ruby = r"([一-龯]+)\|([ぁ-ゖ]+)\|([ぁ-ゖ]+)"
    line = re.sub(r"\{\{おくりがな2\|" + ruby + r"\|[ぁ-ゖ]+\}\}", r"\1（\2）\3", line)
    line = re.sub(r"\{\{おくりがな3\|" + ruby + r"\|" + ruby + r"\|[ぁ-ゖ]+\}\}",
                  r"\1（\2）\3\4（\5）\6", line)
    text = re.sub(link, lambda m: m[2] or m[1], line.strip())
    if not re.search(term, text) or re.search(r"[\[\]{}|<>=&#':\x00-\x1f\u200b]", text):
        raise ValueError("Unsupported Japanese Wiktionary markup")
    return text


def definition_line(wikitext, selector, edition="en"):
    """Count definitions within the exact section, skipping quotations and examples."""
    path = selector["sectionPath"]
    wanted = selector["definitionPath"]
    if edition not in EDITIONS:
        raise ValueError("Unknown Wiktionary edition")
    japanese = edition == "ja"
    roots = ("日本語", "古典日本語") if japanese else ("Japanese",)
    if not path or path[0] not in roots or not wanted or any(type(i) != int or i < 1 for i in wanted):
        raise ValueError("Expected a Japanese section and positive definition indices")
    # Both editions allow a definition immediately after the number marker.
    # Never count #*, #: or deeper quotations as definitions, even on backtracking.
    definition = re.compile(r"(#+)(?![#*:;])[ \t]*(\S.*)")
    sections, numbers, matches, prose, numbered = [], [], [], [], 0
    for number, line in enumerate(wikitext.splitlines(), 1):
        heading = re.fullmatch(r"(={2,6})\s*(.+?)\s*\1[ \t]*", line)
        if heading:
            depth = len(heading[1])
            sections = [(n, s) for n, s in sections if n < depth]
            name = JA_HEADINGS.get(heading[2], heading[2]) if japanese else heading[2]
            sections.append((depth, name))
            numbers.clear()
        elif [name for _, name in sections] == path and (item := definition.fullmatch(line)):
            numbered += 1
            depth = len(item[1])
            if depth > len(numbers) + 1:
                raise ValueError("Skipped Wiktionary definition depth")
            del numbers[depth:]
            if len(numbers) < depth:
                numbers.append(0)
            numbers[-1] += 1
            if numbers == wanted:
                matches.append((number, item[2]))
        elif (japanese and [name for _, name in sections] == path
              and path == ["日本語", "助動詞"]
              and re.fullmatch(r"（主に関西）[^<]*\[\[ない\]\]" + JA_DIALECT_ETYMOLOGY, line)):
            prose.append((number, line))
    if numbered == 0 and len(prose) == 1 and wanted == [1]:
        matches = prose
    if len(matches) != 1:
        raise ValueError("Wiktionary selector must identify exactly one definition")
    return matches[0]


def select_definition(wikitext, selector, edition="en"):
    _, line = definition_line(wikitext, selector, edition)
    return render_japanese(line) if edition == "ja" else render_definition(line)


def render_definition(line):
    """Render only the small, reviewed subset of Wiktionary inline syntax."""
    # Sense IDs are anchors, without visible text.
    line = line.removeprefix("{{senseid|ja|but}} ")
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
    line = line.replace("{{lb|ja|used after an adjective in the <i>te</i>-form}} ",
                        "{{lb|ja|used after an adjective in the te-form}} ", 1)
    line = line.replace("{{lb|ja|attaches to verbs in {{ja-lg|ren'yōkei}}}} ",
                        "{{lb|ja|attaches to verbs in ren'yōkei}} ", 1)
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
    line = re.sub(r"\{\{ja-(?:r|l)\|(-?[ぁ-ゖ]+)\}\}", r"\1", line)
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
    line = re.sub(r"\{\{(?:synonym of|syn of)\|ja\|じゃない\|tr=ja nai\|t=not be\|pos=negative copula\}\}$",
                  "synonym of じゃない (ja nai, “not be”, negative copula)", line)
    line = re.sub(r"\{\{contraction of\|ja\|ておる\|tr=-te oru\}\}$",
                  "contraction of ておる (-te oru)", line)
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
            "informal", "familiar", "men's speech", "colloquial", "idiom", "idiomatic", "time",
            "archaic", "used after an adjective in the te-form",
            "formal", "literary", "interrogative", "emphatic", "conjunctive", "after a phrase",
            "with transitive verb", "with intransitive verb", "women's speech", "dated",
            "temporal", "spatial", "negative polarity", "binding particle", "used with negative verbs",
            "after a plain verb", "after a verb in the past tense",
            "suffix", "in a question", "final", "with units", "mild emphatic", "more emphatic",
            "Kansai", "Kansai dialect", "Fukuoka", "Hokuriku", "Shikoku", "final particle",
            "attaches to verbs in ren'yōkei",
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


def render_usage(line):
    """Render one reviewed English Wiktionary usage paragraph or top-level bullet."""
    text = line.removeprefix("* ").strip()
    if (not re.match(r"[A-Z{]", text) or not re.search(r"[.!?]$", text)
            or re.search(r"[<>\x00-\x1f\u200b]|https?://|&[#a-zA-Z0-9]+;", text)):
        raise ValueError("Expected a complete Wiktionary usage note")
    # Handle only the displayed fields used by the reviewed notes. Omit
    # link targets and spacing/reading delimiters specific to ja-r.
    text = re.sub(r"\[\[([a-zA-Zぁ-ゖ一-龯]+)\]\]", r"\1", text)
    text = re.sub(r"''(-?[a-z]+(?: [a-z]+)*)''", r"\1", text)
    text = re.sub(r"\{\{m\+?\|en\|(to|into)\}\}", r"\1", text)
    text = re.sub(r"\{\{(?:m|l)\|ja\|([ぁ-ゖ一-龯]+)\|tr=([a-z]+(?: [a-z]+)*)\}\}", r"\1 (\2)", text)
    text = re.sub(r"\{\{(?:m|l|lang)\|ja\|([ぁ-ゖ一-龯]+)\}\}", r"\1", text)

    text = re.sub(r"'{3}([ぁ-ゖ一-龯]+)'{3}", r"\1", text)

    def reading(match):
        term, kana, gloss, romanization, meaning = match.groups()
        term = term.replace("%", "").replace(" ", "").replace(".", "")
        details = []
        if kana and kana.replace("%", "").replace(" ", "") != term:
            details.append(kana.replace("%", ""))
        if romanization:
            details.append(romanization)
        if gloss or meaning:
            details.append("“" + (gloss or meaning) + "”")
        return term + (" (" + ", ".join(details) + ")" if details else "")

    text = re.sub(
        r"\{\{ja-r\|(-?[ぁ-ゖ一-龯]+(?:[ %.][ぁ-ゖ一-龯]+)*)"
        r"(?:\|([ぁ-ゖ]+(?:[ %][ぁ-ゖ]+)*)(?:\|([a-z]+(?: [a-z]+)*))?"
        r"|\|rom=([a-z]+)|\|gloss=([a-z]+))?(?:\|linkto=-)?\}\}", reading, text,
    )
    if re.search(r"[\[\]{}|=#]|''", text):
        raise ValueError("Unsupported Wiktionary usage markup")
    return text


def select_usage_notes(wikitext, selector, edition="en"):
    """Require exact lines directly under the selected sense's Usage notes subheading."""
    if "usageLines" not in selector:
        return []
    lines = selector["usageLines"]
    if (edition != "en" or selector["sectionPath"][0] != "Japanese" or not isinstance(lines, list)
            or not lines or any(type(n) is not int or n < 1 for n in lines) or sorted(set(lines)) != lines):
        raise ValueError("Expected ordered English Wiktionary usage lines")
    path = selector["sectionPath"] + ["Usage notes"]
    sections, notes = [], []
    for number, line in enumerate(wikitext.splitlines(), 1):
        heading = re.fullmatch(r"(={2,6})\s*(.+?)\s*\1[ \t]*", line)
        if heading:
            depth = len(heading[1])
            sections = [(n, s) for n, s in sections if n < depth]
            sections.append((depth, heading[2]))
        elif number in lines and [s for _, s in sections] == path:
            notes.append({"line": number, "text": render_usage(line)})
    if len(notes) != len(lines):
        raise ValueError("Wiktionary usage line outside selected Usage notes section")
    return notes


def render_example(raw):
    """Only plain, bilingual Japanese usage examples. Reject refs, quotes and named parameters."""
    match = re.fullmatch(r"\{\{ja-usex(?:-inline)?\|([^{}<>=\x00-\x1f]+)\}\}", raw)
    if not match:
        raise ValueError("Unsupported Wiktionary example template")
    # Resolve simple links before splitting arguments, since a displayed
    # inflection may differ from the target. Require labels on section links.
    link = (r"\[\[([^\[\]|:#]+)(?:(?:#(?:Verb|Etymology)[ _][1-9][0-9]*)?"
            r"\|([^\[\]|:#]+))?\]\]")
    value = re.sub(link, lambda m: m[2] or m[1], match[1])
    value = re.sub(r"'''((?:[^'|]|'(?!'))+)'''", r"\1", value)
    if re.search(r"[\[\]]|''|https?://", value):
        raise ValueError("Unsupported Wiktionary example markup")
    parts = value.split("|")
    if len(parts) == 3:
        reading = parts.pop(1)
        if not re.fullmatch(r"[ぁ-ゖァ-ヺー。、？！「」…!% ^.-]+", reading) or not re.search(r"[ぁ-ゖァ-ヺ]", reading):
            raise ValueError("Unexpected Wiktionary example reading")
    if len(parts) != 2:
        raise ValueError("Expected a Japanese example and its English translation")
    # Spaces and % mark divisions for the reading and transliteration.
    sentence = parts[0].replace(" ", "").replace("%", "")
    english = parts[1]
    if (not re.fullmatch(r"[一-龯ぁ-ゖァ-ヺー々０-９。、？！「」…!]+", sentence)
            or not re.search(r"[一-龯ぁ-ゖァ-ヺ]", sentence)
            or not re.fullmatch(r"""[a-zA-Z0-9 ,.!?'’"/;()—→…-]+""", english)
            or english.strip() != english or not re.search(r"[A-Za-z]", english)):
        raise ValueError("Unsupported Wiktionary example text")
    return {"sentence": sentence, "translations": {"en": english}, "translationOrigin": "source-unknown"}


def select_examples(wikitext, selector, edition="en"):
    """Keep only reviewed lines in the run of examples directly under this exact sense."""
    if "exampleLines" not in selector:
        return []
    lines = selector["exampleLines"]
    if (edition != "en" or not isinstance(lines, list) or not lines
            or any(type(n) != int or n < 1 for n in lines) or sorted(set(lines)) != lines):
        raise ValueError("Expected ordered English Wiktionary example lines")
    start, _ = definition_line(wikitext, selector)
    depth = len(selector["definitionPath"])
    marker = "#" * depth + ": "
    source = wikitext.splitlines()
    if start < len(source) and source[start].startswith(marker + "{{syn"):
        # Some senses declare synonyms before their examples. Only consume
        # one complete same-depth declaration, using the graph's parser.
        from wiktionary_relationships import parse_terms
        parse_terms(source[start], depth, "synonym")
        start += 1
    examples = []
    for number, line in enumerate(source[start:], start + 1):
        if not line.startswith(marker + "{{ja-usex"):
            break
        if number in lines:
            examples.append({"line": number, **render_example(line[len(marker):])})
    if len(examples) != len(lines):
        raise ValueError("Wiktionary example outside the selected definition")
    return examples


def download(reference):
    revision = reference["revision"]
    query = urlencode({"action": "query", "revids": revision, "prop": "revisions",
                       "rvprop": "ids|content", "rvslots": "main", "format": "json"})
    request = Request(wiki_base(reference) + "api.php?" + query, headers={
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
    if reference.get("sourceID") == "jawiktionary":
        cache = cache / "ja"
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
        with tempfile.NamedTemporaryFile(dir=cache, prefix=".wikitext-", delete=False) as stage_file:
            stage_file.write(data)
            staged = Path(stage_file.name)
        try:
            os.chmod(staged, 0o644)
            os.link(staged, path)
        except FileExistsError:
            pass
        finally:
            staged.unlink(missing_ok=True)
    return text


def catalog_entry(reference, wikitext):
    """Render a reviewed reference independently of its rule or supplement placement."""
    edition = reference["contentLanguage"]
    if EDITIONS.get(edition) != reference["sourceID"] or reference["targetLanguage"] != "ja":
        raise ValueError(f"Unsupported Wiktionary reference: {reference['id']}")
    revision = reference["revision"]
    selector = reference["selector"]
    base = wiki_base(reference) + "index.php?title=" + quote(reference["pageTitle"], safe="")
    fragment = "#Japanese" if edition == "en" else ""
    notes = select_usage_notes(wikitext, selector, edition)
    examples = select_examples(wikitext, selector, edition)
    return {
        "referenceID": reference["id"], "title": reference["title"],
        "pageID": reference["pageID"], "pageTitle": reference["pageTitle"],
        "revision": revision, "wikitextSHA256": reference["wikitextSHA256"],
        "selector": selector, "reviewedAt": reference["reviewedAt"],
        "contentLanguage": edition, "targetLanguage": "ja",
        "excerpt": select_definition(wikitext, selector, edition),
        **({"usageNotes": notes} if notes else {}),
        **({"usageExamples": examples} if examples else {}),
        "sourceURL": f"{base}&oldid={revision}{fragment}", "historyURL": base + "&action=history",
    }


def build_catalog(cache, offline=False, root=ROOT, edition="en"):
    source_id = EDITIONS[edition]
    registry = load_registry(root / "references/registry.json")
    source = next((s for s in registry["sources"] if s["id"] == source_id), None)
    if (not source or source["licenseID"] != "CC-BY-SA-4.0"
            or source["licenseURL"] != "https://creativecommons.org/licenses/by-sa/4.0/"
            or not source["attribution"].strip() or not source["modifications"].strip()):
        raise ValueError("Expected Wiktionary attribution and CC BY-SA 4.0")
    references = {r["id"]: r for r in registry["references"] if r["sourceID"] == source_id}
    cache_dir = Path(os.path.abspath(cache))
    entries, used, identities, revision_texts = [], set(), {}, {}
    for language, _, _, data in collect_rows(root, registry=registry):
        for binding in data.get("referenceBindings", []):
            for key in binding["references"]:
                if key not in references:
                    continue
                ref = references[key]
                if (language, binding["readerLanguage"], ref["contentLanguage"]) != ("ja", "en", edition):
                    raise ValueError(f"Unsupported Wiktionary language binding: {key}")
                revision = ref["revision"]
                identity = (ref["pageID"], ref["pageTitle"], ref["wikitextSHA256"])
                if identities.setdefault(revision, identity) != identity:
                    raise ValueError(f"Conflicting Wiktionary page identities for revision {revision}")
                cache_key = (revision, ref["wikitextSHA256"])
                if cache_key not in revision_texts:
                    revision_texts[cache_key] = read_revision(ref, cache_dir, offline)
                entries.append({
                    "ruleID": data["ruleID"], "ruleVersion": data["ruleVersion"],
                    **catalog_entry(ref, revision_texts[cache_key]),
                })
                used.add(key)
    if not entries or used != references.keys():
        raise ValueError("Every Wiktionary selector must have a current rule binding")
    return {"schemaVersion": 1, "source": source, "entries": entries}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--edition", choices=EDITIONS, default="en", help="Wiktionary language edition")
    parser.add_argument("--cache", required=True, type=Path, help="directory for SHA-pinned .wikitext files")
    parser.add_argument("--offline", action="store_true", help="require all revisions in the cache")
    parser.add_argument("--output", required=True, type=Path, help="new JSON file")
    args = parser.parse_args()
    try:
        write_catalog(args.output, build_catalog(args.cache, args.offline, edition=args.edition))
    except (OSError, ValueError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
