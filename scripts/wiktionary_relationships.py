"""Read sense-specific English Wiktionary declarations from verified revisions."""
import hashlib
import json
import re
from urllib.parse import quote

from build_wiktionary_catalog import definition_line, read_revision, select_definition, wiki_base

REVIEW_SHA256 = "b75f60cf075bc8e8f314f78b4be104d3ce542989919d50f820d3f96031c6a542"
TERM = r"[ぁ-ゖァ-ヺ一-龯々ー]+"
FIELDS = {"tr": "romanization", "q": "qualifier", "pos": "register", "t": "gloss", "kana": "reading"}


def sense_digest(ref):
    selector = ref["selector"]
    identity = [ref["revision"], ref["pageID"], ref["pageTitle"], ref["wikitextSHA256"],
                selector["sectionPath"], selector["definitionPath"]]
    return hashlib.sha256(json.dumps(identity, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()


def parse_terms(line, depth, kind):
    """Keep the entire list in order, including qualifiers and unresolved terms."""
    template = {"synonym": "syn(?:onyms)?", "antonym": "ant(?:onyms)?"}.get(kind)
    if not template:
        raise ValueError("Unknown Wiktionary relationship kind")
    match = re.fullmatch("#" * depth + r": \{\{" + template + r"\|ja\|(.+)\}\}", line)
    if not match:
        raise ValueError("Expected a Wiktionary relationship at the selected definition depth")

    def reading(m):
        if m[2]:
            return m[1] + "<kana:" + m[2] + ">"
        if m[3]:
            return m[1] + "<tr:" + m[3] + ">"
        return m[1]

    body = re.sub(r"\{\{ja-r\|(" + TERM + r")(?:\|([ぁ-ゖ]+)|\|rom=([a-z]+))?\}\}", reading, match[1])
    terms = []

    def assign(number, field, value):
        if field == "t":
            value = re.sub(r"\[\[([a-z ]+)\]\]", r"\1", value)
        if (not 1 <= number <= len(terms) or FIELDS[field] in terms[number - 1]
                or not re.fullmatch(r"[a-zA-Zāēīōūぁ-ゖ,; /-]+", value) or not value.strip()):
            raise ValueError("Invalid Wiktionary relationship qualifier")
        terms[number - 1][FIELDS[field]] = value

    for part in body.split("|"):
        term = re.fullmatch("(" + TERM + r")(?:<(tr|t|kana):([^<>]+)>)?", part)
        parameter = re.fullmatch(r"(tr|q|pos|t)([1-9][0-9]*)?=(.+)", part)
        if term:
            terms.append({"label": term[1]})
            if term[2]:
                assign(len(terms), term[2], term[3])
        elif parameter:
            assign(int(parameter[2] or 1), parameter[1], parameter[3])
        else:
            raise ValueError("Unsupported Wiktionary relationship markup")
    return terms


def extract(ref, text, group):
    number, _ = definition_line(text, ref["selector"])
    lines = text.splitlines()
    if group["line"] != number + 1 or number >= len(lines):
        raise ValueError(f"{ref['id']}: expected a declaration immediately following the selected sense")
    terms = parse_terms(lines[number], len(ref["selector"]["definitionPath"]), group["kind"])
    if len(terms) != len(group["targets"]):
        raise ValueError(f"{ref['id']}: incomplete Wiktionary relationship list")
    fields = ("label", "reading", "romanization", "qualifier", "register", "gloss")
    data = [[term.get(k) for k in fields] for term in terms]
    rendered = json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode()
    if hashlib.sha256(rendered).hexdigest() != group["termsSHA256"]:
        raise ValueError(f"{ref['id']}: Wiktionary terms or qualifiers changed")
    return terms


def reviewed_graph(registry, cache, root):
    raw = (root / "references/wiktionary-relationships.json").read_bytes()
    if hashlib.sha256(raw).hexdigest() != REVIEW_SHA256:
        raise ValueError("Wiktionary relationship review SHA-256 mismatch")
    review = json.loads(raw)
    source = next(s for s in registry["sources"] if s["id"] == "wiktionary")
    if (review["sourceID"] != source["id"] or source["licenseID"] != "CC-BY-SA-4.0"
            or source["licenseURL"] != "https://creativecommons.org/licenses/by-sa/4.0/"
            or not source["attribution"].strip() or not source["modifications"].strip()):
        raise ValueError("Missing Wiktionary license or attribution")
    header = {**source, "attributionURL": "https://en.wiktionary.org/",
              "modifications": "Selected complete synonym and antonym lists under pinned Japanese senses. "
                               "Rendered markup as plain text. Manabi reviewed destination senses and lesson bindings."}
    refs = {r["id"]: r for r in registry["references"] if r["sourceID"] == "wiktionary"}
    records, texts = {}, {}
    for key, expected in review["senses"].items():
        ref = refs.get(key)
        if not ref or sense_digest(ref) != expected:
            raise ValueError(f"Missing or changed Wiktionary sense: {key}")
        text = read_revision(ref, cache.absolute(), offline=True)
        select_definition(text, ref["selector"])
        texts[key] = text
        url = wiki_base(ref) + "index.php?title=" + quote(ref["pageTitle"], safe="")
        records[key] = {k: ref[k] for k in ("title", "pageID", "pageTitle", "revision", "wikitextSHA256", "selector")}
        records[key].update(sourceURL=f"{url}&oldid={ref['revision']}#Japanese", historyURL=url + "&action=history")
    links = []
    used = set()
    for origin, group in review["groups"].items():
        terms = extract(refs[origin], texts[origin], group)
        used.add(origin)
        for i, (term, target) in enumerate(zip(terms, group["targets"], strict=True)):
            if target is not None:
                if target not in records:
                    raise ValueError(f"Unreviewed Wiktionary destination: {target}")
                used.add(target)
                title = refs[target]["pageTitle"]
                if title != term["label"]:
                    # The publisher gives the kana reading on the selected adverb.
                    spelling = "{{ja-pos|adverb|" + term["label"] + "}}"
                    if (target != "wiktionary:ja-seizei-limit" or title != "精々" or term["label"] != "せいぜい"
                            or spelling not in texts[target].splitlines()):
                        raise ValueError(f"Unverified Wiktionary spelling: {target}")
            links.append({"origin": origin, "kind": group["kind"], "position": i,
                          "targets": [target] if target else [], "sourceLine": group["line"],
                          "reviewedAt": review["reviewedAt"], **term})
    if used != records.keys():
        raise ValueError("Unused Wiktionary sense in relationship review")
    return header, records, links
