"""One lossless authoring/identity/validation path for lint and SQLite builds."""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path
from urllib.parse import urlsplit

import yaml
from jsonschema import Draft202012Validator, FormatChecker
try:
    import jsonschema_rs as _jsonschema_rs
except ImportError:
    _jsonschema_rs = None
from markdown_it import MarkdownIt

from local_translation import source_only
from schema_contract import ROOT, row_schema
from talpco_examples import validate_talpco
import ami_examples as ami
import storybook_examples as storybooks
import kyoto_examples as kyoto
import realpersonachat as chat
import vfd_examples as vfd
import wikipedia_examples as wikipedia
import tanaka
from tatoeba_reviews import validate_direct_translation

PROVIDER_VALIDATORS = {
    storybooks.PROVIDER: storybooks.validate,
    chat.PROVIDER: chat.validate, vfd.PROVIDER: vfd.validate, wikipedia.PROVIDER: wikipedia.validate,
    kyoto.PROVIDER: kyoto.validate_kyoto, "TALPCo": validate_talpco, ami.PROVIDER: ami.validate,
}

SCHEMAS = ROOT / "schemas"
YAML_SCHEMA = json.loads((SCHEMAS / "grammar-yaml.schema.json").read_text(encoding="utf-8"))
ROW_SCHEMA = row_schema(YAML_SCHEMA)
REGISTRY_SCHEMA = json.loads((SCHEMAS / "reference-registry.schema.json").read_text(encoding="utf-8"))
LANG_RE = re.compile(r"^[a-z]{2,3}$")
LANG_DIR_RE = re.compile(r"^grammar-([a-z]{2,3})$")
EXPLANATION_LOCALE_RE = re.compile(r"^[a-z]{2,3}(?:-[A-Z][a-z]{3})?(?:-(?:[A-Z]{2}|[0-9]{3}))?$")
LANG_FILE_RE = re.compile(r"^(?P<stem>.+)\.(?P<lang>[a-z]{2,3}(?:-[A-Z][a-z]{3})?(?:-(?:[A-Z]{2}|[0-9]{3}))?)\.md$")
AUTHORING_HEADINGS = {"matching scope", "recognized parts", "detector coverage", "matcher notes"}
AUTHORING_PROSE = re.compile(
    r"\b(?:(?:this|the(?: current)?) (?:matcher|detector|parser)|MeCab|IPADIC|JMdict identity|"
    r"(?:context|ending) component|tokenization|confidence (?:remains|is) unassessed|"
    r"form evidence is tentative)\b", re.IGNORECASE
)


def validate_learner_meaning(meaning, source):
    """Meaning teaches the language; implementation notes have a private owner.

    Inspect rendered prose/headings rather than raw Markdown, so literal fenced
    examples remain lossless. This guards known authoring boilerplate; editorial
    review still determines whether an explanation is useful and correct.
    """
    tokens = MarkdownIt("commonmark").parse(meaning)
    for index, token in enumerate(tokens):
        if token.type == "heading_open" and tokens[index + 1].content.casefold() in AUTHORING_HEADINGS:
            raise ValueError(f"{source}: private matching notes cannot be a learner Meaning")
        if token.type == "inline":
            prose = "".join(child.content if child.type in {"text", "code_inline"} else
                            " " if child.type in {"softbreak", "hardbreak"} else ""
                            for child in token.children or [])
            if AUTHORING_PROSE.search(prose):
                raise ValueError(f"{source}: private matching notes cannot be a learner Meaning")


class StrictLoader(yaml.SafeLoader):
    """PyYAML safe scalar semantics, with only true/false implicit booleans.

    This is deliberately not advertised as a complete YAML 1.2 implementation.
    Mapping keys must be strings; aliases and merge keys are not authoring syntax.
    """
    yaml_implicit_resolvers = {
        key: [(tag, expr) for tag, expr in items if tag != "tag:yaml.org,2002:bool"]
        for key, items in yaml.SafeLoader.yaml_implicit_resolvers.items()
    }

    def compose_node(self, parent, index):
        if self.check_event(yaml.AliasEvent):
            event = self.peek_event()
            raise yaml.YAMLError(f"YAML aliases are unsupported at line {event.start_mark.line + 1}")
        return super().compose_node(parent, index)

    def construct_mapping(self, node, deep=False):
        mapping = {}
        for key_node, value_node in node.value:
            if key_node.tag == "tag:yaml.org,2002:merge":
                raise yaml.YAMLError(f"YAML merge keys are unsupported at line {key_node.start_mark.line + 1}")
            key = self.construct_object(key_node, deep=deep)
            if not isinstance(key, str):
                raise yaml.YAMLError(f"Mapping keys must be strings at line {key_node.start_mark.line + 1}")
            if key in mapping:
                raise yaml.YAMLError(f"Duplicate key '{key}' at line {key_node.start_mark.line + 1}")
            mapping[key] = self.construct_object(value_node, deep=deep)
        return mapping


StrictLoader.add_implicit_resolver(
    "tag:yaml.org,2002:bool", re.compile(r"^(?:true|false|True|False|TRUE|FALSE)$"), list("tTfF")
)

_BOOL_RESOLVER_RE = re.compile(r"^(?:true|false|True|False|TRUE|FALSE)$")
_FORMAT_CHECKER = FormatChecker()
_VALIDATOR_CACHE: dict[int, tuple[dict, Draft202012Validator]] = {}
_RS_VALIDATOR_CACHE: dict[int, tuple[dict, object]] = {}

if hasattr(yaml, "CSafeLoader"):
    class _StrictCLoader(yaml.CSafeLoader):
        yaml_implicit_resolvers = {
            key: [(tag, expr) for tag, expr in items if tag != "tag:yaml.org,2002:bool"]
            for key, items in yaml.CSafeLoader.yaml_implicit_resolvers.items()
        }
        construct_mapping = StrictLoader.construct_mapping

    _StrictCLoader.add_implicit_resolver("tag:yaml.org,2002:bool", _BOOL_RESOLVER_RE, list("tTfF"))
else:
    _StrictCLoader = None


def _has_yaml_alias(cleaned: str) -> bool:
    if "*" not in cleaned or _StrictCLoader is None:
        return False
    loader = yaml.CSafeLoader(cleaned)
    try:
        while loader.check_event():
            if isinstance(loader.get_event(), yaml.AliasEvent):
                return True
        return False
    finally:
        loader.dispose()


def load_yaml(text, source="<yaml>"):
    cleaned = text.removeprefix("\ufeff")
    try:
        loader = _StrictCLoader if (_StrictCLoader is not None and not _has_yaml_alias(cleaned)) else StrictLoader
        data = yaml.load(cleaned, Loader=loader)
    except yaml.YAMLError as error:
        raise ValueError(f"{source}: {error}") from error
    if not isinstance(data, dict):
        raise ValueError(f"{source}: YAML root must be a mapping/object")
    return data


def source_locations(text, source):
    """Common YAML node positions for compiler/debugger diagnostics."""
    locations = {}
    def walk(node, path):
        locations[path] = node.start_mark.line + 1
        if isinstance(node, yaml.MappingNode):
            for key, value in node.value:
                walk(value, path + "." + key.value)
        elif isinstance(node, yaml.SequenceNode):
            for index, value in enumerate(node.value):
                walk(value, path + f"[{index}]")
    walk(yaml.compose(text.removeprefix("\ufeff"), Loader=StrictLoader), source)
    return locations


def _validator(schema):
    key = id(schema)
    cached = _VALIDATOR_CACHE.get(key)
    if cached is not None and cached[0] is schema:
        return cached[1]
    validator = Draft202012Validator(schema, format_checker=_FORMAT_CHECKER)
    if len(_VALIDATOR_CACHE) >= 64:
        _VALIDATOR_CACHE.clear()
    _VALIDATOR_CACHE[key] = (schema, validator)
    return validator


def _rs_validator(schema):
    if _jsonschema_rs is None:
        return None
    key = id(schema)
    cached = _RS_VALIDATOR_CACHE.get(key)
    if cached is not None and cached[0] is schema:
        return cached[1]
    validator = _jsonschema_rs.Draft202012Validator(schema, validate_formats=True)
    if len(_RS_VALIDATOR_CACHE) >= 64:
        _RS_VALIDATOR_CACHE.clear()
    _RS_VALIDATOR_CACHE[key] = (schema, validator)
    return validator


def validate(data, schema, source):
    rs = _rs_validator(schema)
    if rs is not None and rs.is_valid(data):
        return
    validator = _validator(schema)
    errors = list(validator.iter_errors(data))
    if errors:
        details = "; ".join(f"{'.'.join(map(str, error.absolute_path)) or '<root>'}: {error.message}" for error in errors)
        raise ValueError(f"{source}: {details}")


def validate_example_sentences(data, source):
    first_seen = {}
    for index, example in enumerate(data.get("exampleSentences", [])):
        prefix = f"{source}: exampleSentences[{index}]"
        if not example["sentence"].strip():
            raise ValueError(f"{prefix}.sentence: must contain non-whitespace text")
        for locale, translation in example.get("translations", {}).items():
            if not translation.strip():
                raise ValueError(f"{prefix}.translations.{locale}: must contain non-whitespace text")
        identity = json.dumps(example, sort_keys=True)
        if identity in first_seen:
            raise ValueError(f"{prefix}: duplicate of exampleSentences[{first_seen[identity]}]")
        first_seen[identity] = index


def validate_tatoeba_record(record, expected_language, prefix):
    """Validate the identity and immutable wording for one native record."""
    errors = []
    if not isinstance(record, dict):
        return [f"{prefix}: Tatoeba record must be an object"]
    language = record.get("language")
    sentence_id = record.get("sentenceID")
    if not isinstance(language, str) or language != expected_language:
        errors.append(f"{prefix}: expected a {expected_language} Tatoeba record")
    if not isinstance(sentence_id, str) or not sentence_id.isdecimal() or int(sentence_id) <= 0:
        errors.append(f"{prefix}: Tatoeba sentenceID must be a positive decimal string")
    else:
        expected_url = f"https://tatoeba.org/en/sentences/show/{sentence_id}"
        if record.get("url") != expected_url:
            errors.append(f"{prefix}: Tatoeba URL must match its native sentenceID")
    text = record.get("publishedText")
    digest = record.get("publishedTextSHA256")
    if not isinstance(text, str) or not text.strip():
        errors.append(f"{prefix}: published Tatoeba wording is required")
    elif hashlib.sha256(text.encode("utf-8")).hexdigest() != digest:
        errors.append(f"{prefix}: published Tatoeba wording digest does not match")
    return errors


def validate_tatoeba_original(example, target, context):
    provenance = example["provenance"]
    original = provenance["original"]
    errors = validate_tatoeba_record(original, "ja", context)
    if errors:
        raise ValueError("; ".join(errors))
    if (target != "ja" or provenance["provider"] != "Tatoeba" or "translation" in provenance
            or provenance["license"] != {"id": "CC BY 2.0 FR", "url": "https://creativecommons.org/licenses/by/2.0/fr/"}
            or source_only(example) != {"sentence": original["publishedText"], "provenance": provenance}
            or example.get("translationOrigin") != "ai"):
        raise ValueError(f"{context}: expected a Tatoeba original with labeled local English")


def validate_example_provenance(data, target_language, source):
    for index, example in enumerate(data.get("exampleSentences", [])):
        provenance = example.get("provenance")
        if provenance is None:
            continue
        prefix = f"{source}: exampleSentences[{index}].provenance"
        if check_provider := PROVIDER_VALIDATORS.get(provenance.get("provider")):
            check_provider(example, target_language, prefix)
            continue
        if provenance.get("translationRelation") == "original-only":
            validate_tatoeba_original(example, target_language, prefix)
            continue
        original = provenance["original"]
        translation = provenance["translation"]
        if "corpusID" in original:
            tanaka.validate_pair(provenance)
        errors = validate_tatoeba_record(original, target_language, f"{prefix}.original")
        translation_language = translation["language"]
        errors.extend(validate_tatoeba_record(
            translation, translation_language, f"{prefix}.translation"
        ))
        if original.get("publishedText") != example["sentence"]:
            errors.append(f"{prefix}: original published wording must match example.sentence")
        translations = example.get("translations", {})
        if translation_language not in translations:
            errors.append(f"{prefix}: translation record language has no matching example translation")
        else:
            current_translation = translations[translation_language]
            published_translation = translation.get("publishedText")
            relation = provenance["translationRelation"]
            if relation == "direct" and published_translation != current_translation:
                errors.append(f"{prefix}: direct translation wording must match the current example translation")
            if relation == "alternative" and published_translation == current_translation:
                errors.append(f"{prefix}: alternative translation wording must differ from the current example translation")
        if errors:
            raise ValueError("; ".join(errors))


def web_url(value):
    try:
        parsed = urlsplit(value)
        return (parsed.scheme in {"http", "https"} and bool(parsed.hostname)
                and not parsed.username and not parsed.password and parsed.port != 0
                and not re.search(r"[\s\x00-\x1f\x7f]", value))
    except (ValueError, TypeError):
        return False


def entry_identity(stem):
    """The terminal .vN suffix is reserved; legacy bare stems mean variant 1."""
    match = re.fullmatch(r"(.+)\.v([0-9]+)", stem)
    if match:
        headword, number = match.groups()
        if str(int(number)) != number or not 2 <= int(number) <= 2147483647:
            raise ValueError(f"Invalid variant suffix in '{stem}'; use .v2, .v3, ...")
        return headword, int(number)
    if not stem or re.search(r"\.v[^.]*$", stem):
        raise ValueError(f"Invalid/reserved variant suffix in '{stem}'")
    return stem, 1


def entry_stem(headword, variant=1):
    if not headword or headword in {".", ".."} or any(c in headword for c in "/\\\n\r\0"):
        raise ValueError("Headword must be a single safe filename")
    if entry_identity(headword) != (headword, 1):
        raise ValueError("Headword cannot end in the reserved .vN suffix")
    if type(variant) is not int or not 1 <= variant <= 2147483647:
        raise ValueError("Variant must be an integer from 1 through 2147483647")
    return headword if variant == 1 else f"{headword}.v{variant}"


def parse_markdown_sections(text, headword=None, source="<markdown>"):
    text = text.removeprefix("\ufeff").replace("\r\n", "\n").replace("\r", "\n")
    # CommonMark source maps count CR/LF lines, not Unicode paragraph separators.
    lines = text.split("\n")
    if not lines or not lines[0].startswith("# "):
        raise ValueError(f"{source}: line 1 must be the document H1")
    expected = headword if headword is not None else lines[0][2:]
    if lines[0] != f"# {expected}":
        raise ValueError(f"{source}: line 1 must be exactly '# {expected}'")
    tokens = MarkdownIt("commonmark").parse(text)
    headings = [(token, tokens[index + 1].content) for index, token in enumerate(tokens)
                if token.type == "heading_open"]
    titles = [(token, name) for token, name in headings if token.tag == "h1"]
    if len(titles) != 1 or titles[0][0].level != 0 or titles[0][0].map != [0, 1]:
        raise ValueError(f"{source}: exactly one document H1 is allowed")
    structural = [(token, name) for token, name in headings if token.tag == "h2" and token.level == 0]
    if any(token.tag in {"h1", "h2"} and token.level != 0 for token, _ in headings):
        raise ValueError(f"{source}: nested H1/H2 headings are unsupported; use H3–H6 in Meaning")
    first_section = structural[0][0].map[0] if structural else len(lines)
    if any(line.strip() for line in lines[1:first_section]):
        raise ValueError(f"{source}: content must belong to a recognized H2 section")
    sections = {}
    for index, (token, name) in enumerate(structural):
        start = token.map[0]
        end = structural[index + 1][0].map[0] if index + 1 < len(structural) else len(lines)
        if name not in {"Meaning", "Guides", "Q&A", "Related"} or lines[start] != f"## {name}":
            raise ValueError(f"{source}:{start + 1}: unknown/noncanonical H2 '{name}'")
        if name in sections:
            raise ValueError(f"{source}:{start + 1}: duplicate H2 '{name}'")
        body = lines[start + 1:end]
        if name == "Meaning":
            # Trim separator lines only. Stripping characters would turn a
            # leading indented code block into prose and erase hard breaks.
            while body and not body[0].strip():
                body.pop(0)
            while body and not body[-1].strip():
                body.pop()
            meaning = "\n".join(body)
            if not meaning:
                raise ValueError(f"{source}:{start + 1}: Meaning must include descriptive text")
            validate_learner_meaning(meaning, source)
            sections[name] = meaning
            continue
        section = {} if name == "Related" else []
        sections[name] = section
        group = None
        for offset, line in enumerate(body, start + 2):
            stripped = line.strip()
            if not stripped:
                continue
            if name == "Related" and line.startswith("### "):
                group = line[4:].strip()
                if not group or group in section:
                    raise ValueError(f"{source}:{offset}: empty or duplicate Related group '{group}'")
                section[group] = []  # Empty groups are preserved, never silently discarded.
                continue
            match = re.fullmatch(r"- (?P<star>⭐ )?\[(?P<name>[^\]]+)\]\((?P<url>[^\s)]+)(?P<example> \"Example\")?\)(?: - (?P<desc>.+))?", stripped)
            if not match or not web_url(match["url"]):
                raise ValueError(f"{source}:{offset}: expected '- [Name](https://...) - description'")
            resource = {"name": match["name"], "url": match["url"]}
            if match["example"]:
                url = urlsplit(resource["url"])
                if name != "Guides" or url.scheme != "https" or not url.fragment:
                    raise ValueError(f"{source}:{offset}: Example requires a guide with an HTTPS fragment")
                resource["exampleLink"] = True
            if match["star"]:
                resource["recommended"] = True
            if match["desc"]:
                resource["description"] = match["desc"]
            if name == "Related":
                if group is None:
                    raise ValueError(f"{source}:{offset}: Related links require a '### <headword>' group")
                if any(item["url"] == resource["url"] for item in section[group]):
                    raise ValueError(f"{source}:{offset}: duplicate Related URL '{resource['url']}' in group '{group}'")
                section[group].append(resource)
            else:
                if any(item["url"] == resource["url"] for item in section):
                    raise ValueError(f"{source}:{offset}: duplicate {name} URL '{resource['url']}'")
                section.append(resource)
    return sections


def load_registry(path):
    # Fixture repositories with no citations need no registry. Real canonical
    # builds package the registry even when all its collections are empty.
    if not path.exists():
        if path == ROOT / "references/registry.json":
            raise ValueError(f"{path}: canonical reference registry is required")
        return {"schemaVersion": 1, "sources": [], "references": [], "bindings": []}
    def unique_pairs(pairs):
        result = {}
        for key, value in pairs:
            if key in result:
                raise ValueError(f"{path}: duplicate JSON key '{key}'")
            result[key] = value
        return result
    registry = json.loads(path.read_text(encoding="utf-8-sig"), object_pairs_hook=unique_pairs)
    validate(registry, REGISTRY_SCHEMA, path)
    sources, references, bindings = {}, {}, set()
    for item in registry["sources"]:
        if item["id"] in sources:
            raise ValueError(f"{path}: duplicate source ID {item['id']}")
        if (item["id"] == "takoboto") != ("release" in item):
            raise ValueError(f"{path}: Takoboto requires one pinned release; Wiktionary uses per-page revisions")
        sources[item["id"]] = item
    for item in registry["references"]:
        if item["id"] in references or item["sourceID"] not in sources or not item["id"].startswith(item["sourceID"] + ":"):
            raise ValueError(f"{path}: duplicate/unknown source reference {item['id']}")
        if item["sourceID"] == "takoboto" and item["id"] != f"takoboto:{item['entryID']}":
            raise ValueError(f"{path}: foreign entry ID disagrees with reference ID")
        if (item["sourceID"] == "ninjal"
                and item["id"] != f"ninjal:{item['memberSHA256'][:16]}.{item['sense']}"):
            raise ValueError(f"{path}: NINJAL member or sense disagrees with reference ID")
        if item["sourceID"] == "jlse" and item["id"] != f"jlse:{item['answerID']}.{item['revisionNumber']}":
            raise ValueError(f"{path}: answer revision disagrees with reference ID")
        references[item["id"]] = item
    for binding in registry["bindings"]:
        key = binding["ruleID"], binding["readerLanguage"]
        if key in bindings or any(ref not in references for ref in binding["references"]):
            raise ValueError(f"{path}: duplicate binding or unresolved reference for {key}")
        for ref in binding["references"]:
            for proof in references[ref].get("senseEvidence", ()):
                if proof["senseReferenceID"] not in binding["references"]:
                    raise ValueError(f"{path}: JGram evidence needs a NINJAL sense on the same rule: {ref}")
        bindings.add(key)
    return registry


def validate_jmdict_mappings(data, source):
    mappings = data.get("jmdictMappings")
    if mappings is None:
        return
    seen = set()
    for index, mapping in enumerate(mappings):
        key = tuple(mapping["ids"])
        if key in seen:
            raise ValueError(f"{source}: duplicate jmdictMappings[{index}] ID sequence {list(key)}")
        seen.add(key)


def effective_jmdict_mappings(data):
    """Return deduplicated ordered JMdict mappings combining jmdictId and jmdictMappings."""
    result = []
    seen = set()
    primary = data.get("jmdictId")
    mappings = data.get("jmdictMappings") or ()
    # If jmdictId is already listed explicitly in jmdictMappings, keep its metadata/order.
    explicit_singles = {tuple(m["ids"]) for m in mappings if len(m["ids"]) == 1}
    if primary is not None and (primary,) not in explicit_singles:
        seen.add((primary,))
        result.append({"ids": [primary], "form": None})
    for mapping in mappings:
        key = tuple(mapping["ids"])
        if key in seen:
            continue
        seen.add(key)
        result.append({"ids": list(mapping["ids"]), "form": mapping.get("form")})
    return result


def validate_learning_equivalences(rows):
    """Each reviewed word has exactly one standalone grammar rule."""
    field = "learningEquivalentJmdictId"
    owners = {}
    for *_, data in rows:
        if field not in data:
            continue
        rule_id = data["ruleID"]
        word_id = data[field]
        if type(word_id) is not int or not 1 <= word_id <= 2147483647:
            raise ValueError(f"{rule_id}: {field} must be a positive 32-bit integer")
        primary = data.get("jmdictId")
        if type(primary) is not int or word_id != primary:
            raise ValueError(f"{rule_id}: {field} must match the primary jmdictId")
        ids = [mapping["ids"] for mapping in effective_jmdict_mappings(data)]
        if ids != [[word_id]] or type(ids[0][0]) is not int:
            raise ValueError(f"{rule_id}: {field} requires exactly one JMdict mapping, to this word alone")
        if word_id in owners:
            raise ValueError(f"{rule_id}: {field} {word_id} is already claimed by {owners[word_id]}")
        owners[word_id] = rule_id

    if not owners:
        return
    for *_, data in rows:
        for mapping in effective_jmdict_mappings(data):
            if len(mapping["ids"]) != 1:
                continue
            word_id = mapping["ids"][0]
            owner = owners.get(word_id)
            if owner is not None and data["ruleID"] != owner:
                raise ValueError(
                    f"{owner}: {field} {word_id} is a standalone mapping on {data['ruleID']}"
                )


def collect_rows(root=ROOT, registry=None):
    rows, identities, rule_ids = [], set(), set()
    for directory in sorted(root.iterdir()):
        if not directory.is_dir() or not directory.name.startswith("grammar-"):
            continue
        match = LANG_DIR_RE.fullmatch(directory.name)
        if not match:
            raise ValueError(f"{directory}: expected grammar-<2–3 lowercase language letters>")
        target = match[1]
        markdown = {}
        for path in sorted(directory.glob("*.md")):
            match = LANG_FILE_RE.fullmatch(path.name)
            if not match:
                raise ValueError(f"{path}: expected <headword>[.vN].<canonical explanation locale>.md")
            stem, reader = match["stem"], match["lang"]
            headword, variant = entry_identity(stem)
            if not (directory / f"{stem}.yaml").is_file():
                raise ValueError(f"{path}: no sibling YAML '{stem}.yaml'")
            markdown.setdefault((headword, variant), {})[reader] = parse_markdown_sections(
                path.read_text(encoding="utf-8"), headword, path
            )
        for path in sorted(directory.glob("*.yaml")):
            headword, variant = entry_identity(path.stem)
            data = load_yaml(path.read_text(encoding="utf-8"), path)
            validate(data, YAML_SCHEMA, path)  # No lossy aliases, filtering or numeric coercion.
            validate_jmdict_mappings(data, path)
            validate_example_sentences(data, path)
            validate_example_provenance(data, target, path)
            data.setdefault("targetLanguage", target)
            data.setdefault("headword", headword)
            data.setdefault("variant", variant)
            if (data["targetLanguage"], data["headword"], data["variant"]) != (target, headword, variant):
                raise ValueError(f"{path}: entry identity must match its directory and filename")
            if not data["ruleID"].startswith(f"grammar.{target}."):
                raise ValueError(f"{path}: ruleID must match target language {target}")
            if data["ruleID"] in rule_ids:
                raise ValueError(f"{path}: duplicate ruleID '{data['ruleID']}'")
            key = target, headword, variant
            if key in identities:
                raise ValueError(f"{path}: duplicate grammar identity {key}")
            identities.add(key)
            rule_ids.add(data["ruleID"])
            data["info"] = markdown.get((headword, variant), {})
            rows.append((*key, data))
    validate_learning_equivalences(rows)
    registry = registry if registry is not None else load_registry(root / "references/registry.json")
    by_rule = {row[3]["ruleID"]: row[3] for row in rows}
    references = {item["id"]: item for item in registry["references"]}
    for binding in registry["bindings"]:
        data = by_rule.get(binding["ruleID"])
        if data is None or binding["ruleVersion"] != data["ruleVersion"]:
            raise ValueError(f"Stale or missing rule reference binding: {binding['ruleID']}")
        if binding["readerLanguage"] not in data["info"]:
            raise ValueError(f"Binding has no companion reader Markdown: {binding['ruleID']}/{binding['readerLanguage']}")
        if any(references[ref]["targetLanguage"] != data["targetLanguage"] for ref in binding["references"]):
            raise ValueError(f"Binding target language mismatch: {binding['ruleID']}")
        data.setdefault("referenceBindings", []).append({key: value for key, value in binding.items() if key != "ruleID"})
    for target, headword, variant, data in rows:
        validate(data, ROW_SCHEMA, f"{target}/{headword}/{variant}")
    return rows


def illustrates_form(sentence, form):
    """Check reviewed surface evidence, including one internal slot in a Japanese construction."""
    if "〜" not in form:
        return form in sentence
    left, _, right = form.partition("〜")
    if not left or not right or "〜" in right:
        return False
    # A slot must stay inside one Japanese expression, never across punctuation or a space.
    return re.search(re.escape(left) + r"[ぁ-ゖァ-ヺー一-鿿々]+" + re.escape(right), sentence) is not None


def validate_source_content(rows):
    """Apply the publishing policy separately from the historical interchange schema."""
    if rejected := kyoto.review_matches(rows, kyoto.EXCLUSIONS):
        raise ValueError(f"Excluded Kyoto translation: {rejected[0]}")
    for _, _, _, data in rows:
        rule_id = data["ruleID"]
        if "levelLabel" in data:
            raise ValueError(f"{rule_id}: use the source catalog for attributed levels")
        for locale, sections in data["info"].items():
            if locale not in {"en", "ja"}:
                raise ValueError(f"{rule_id}/{locale}: only English or Japanese resources are supported")
            groups = [sections.get("Guides", []), sections.get("Q&A", []), *sections.get("Related", {}).values()]
            if any("description" in link for group in groups for link in group):
                raise ValueError(f"{rule_id}/{locale}: use the source title without an inline description")
            if "Meaning" in sections:
                raise ValueError(f"{rule_id}/{locale}: use a pinned source or a Guide instead of inline Meaning")
        if data["examples"]:
            raise ValueError(f"{rule_id}: legacy example URLs lack sentence provenance")
        for index, example in enumerate(data.get("exampleSentences", [])):
            prefix = f"{rule_id}: exampleSentences[{index}]"
            variant = example.get("illustratedVariant")
            if variant is not None:
                form = variant["form"]
                guides = {g["url"] for section in data["info"].values() for g in section.get("Guides", ())}
                if (form not in data.get("alternativeForms", ()) or not illustrates_form(example["sentence"], form)
                        or not variant["guideURLs"] or not set(variant["guideURLs"]) <= guides):
                    raise ValueError(f"{prefix}: expected a documented alternative form in this example and its guides")
            provenance = example.get("provenance", {})
            if check_provider := PROVIDER_VALIDATORS.get(provenance.get("provider")):
                check_provider(example, data["targetLanguage"], prefix)
                continue
            if provenance.get("provider") != "Tatoeba" or "sentenceDB" not in provenance:
                raise ValueError(f"{prefix}: a verified Sentence DB source is required")
            if provenance.get("translationRelation") == "original-only":
                validate_tatoeba_original(example, data["targetLanguage"], prefix)
                continue
            if provenance["license"] != {"id": "CC BY 2.0 FR", "url": "https://creativecommons.org/licenses/by/2.0/fr/"}:
                raise ValueError(f"{prefix}: incorrect Tatoeba license")
            if set(example.get("translations", {})) != {"en"} or provenance["translation"]["language"] != "en":
                raise ValueError(f"{prefix}: expected a single credited English translation")
            origin = example.get("translationOrigin")
            if origin in {"human", "human-reviewed"}:
                evidence = example.get("translationEvidence", "")
                if not web_url(evidence) or urlsplit(evidence).scheme != "https":
                    raise ValueError(f"{prefix}: human translation claims require evidence (HTTPS URL)")
            elif origin not in {"source-unknown", "ai"} or "translationEvidence" in example:
                raise ValueError(f"{prefix}: invalid or missing translationOrigin or evidence")
            if "sourceUrl" in example and (not web_url(example["sourceUrl"]) or urlsplit(example["sourceUrl"]).scheme != "https"):
                raise ValueError(f"{prefix}: sourceUrl must use https")
            if (origin == "ai") != (provenance["translationRelation"] == "alternative"):
                raise ValueError(f"{prefix}: distinguish AI wording from a direct source translation")
            if provenance["translationRelation"] == "direct":
                validate_direct_translation(example, prefix)
            elif "attribution" in provenance:
                raise ValueError(f"{prefix}: Tatoeba review credit requires a direct translation")
    return rows


def example_digest(rows):
    """Tie the verified pairs and full credits to the grammar senses they illustrate."""
    selections = sorted(
        (data["ruleID"], data["ruleVersion"], data["exampleSentences"])
        for _, _, _, data in rows if data.get("exampleSentences")
    )
    payload = json.dumps(selections, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(payload.encode()).hexdigest()


def collect_public_rows(root=ROOT, *, registry=None):
    rows = validate_source_content(collect_rows(root, registry=registry))
    credits = kyoto.credits(rows)
    if credits and (root / "docs/kyoto.md").read_text(encoding="utf-8") != credits:
        raise ValueError("Kyoto contributor credits do not match the selected articles")
    if chat.examples(rows) and (root / "docs/realpersonachat.md").read_text(encoding="utf-8") != chat.credits(rows):
        raise ValueError("RealPersonaChat credits do not match the selected dialogues")
    pin = root / "references/sentence-db.sha256"
    if pin.exists() or any(data.get("exampleSentences") for *_, data in rows):
        if not pin.is_file() or pin.read_text(encoding="ascii").strip() != example_digest(rows):
            raise ValueError("Sentence DB selections changed. Reverify with scripts/verify_sentence_db.py --print-lock")
    return rows


def validate_guides(data, *, allow_missing=False):
    """A guide belongs to this sense, even when several variants share a title."""
    guides = [link for sections in data["info"].values() for link in sections.get("Guides", ())]
    if not guides and not allow_missing:
        raise ValueError(f"{data['ruleID']}: missing focused guide")
    bindings = {ref for binding in data.get("referenceBindings", ()) for ref in binding["references"]}
    for locale, sections in data["info"].items():
        seen_urls = set()
        for section_name in ("Guides", "Q&A", "Related"):
            links = (
                [item for group in sections.get("Related", {}).values() for item in group]
                if section_name == "Related"
                else sections.get(section_name, ())
            )
            for link in links:
                raw_url = link["url"]
                if section_name == "Guides":
                    if raw_url in seen_urls:
                        raise ValueError(f"{data['ruleID']}/{locale}: duplicate guide URL '{raw_url}'")
                    seen_urls.add(raw_url)
                url = urlsplit(raw_url)
                if url.scheme != "https":
                    raise ValueError(f"{data['ruleID']}/{locale}: {section_name} links must use https")
                if url.hostname in {"takoboto.jp", "www.takoboto.jp"} and url.path.lower().startswith("/bunpo/"):
                    entry = re.fullmatch(r"/bunpo/([0-9]+)/?", url.path, re.IGNORECASE)
                    if not entry or f"takoboto:{entry[1]}" not in bindings:
                        raise ValueError(f"{data['ruleID']}: Takoboto {section_name} link does not match this variant's binding")


def public_catalog(root=ROOT, *, allow_missing_guides=False):
    """Validate the same source coverage and graph for lint, audits and SQLite."""
    from grammar_relationships import normalize_relationships
    registry = load_registry(root / "references/registry.json")
    rows = collect_public_rows(root, registry=registry)
    for _, _, _, data in rows:
        validate_guides(data, allow_missing=allow_missing_guides)
    relationships = normalize_relationships(root / "references/jgram-relationships.json", registry, rows)
    return rows, relationships


if __name__ == "__main__":
    import sys
    if sys.argv[1:] != ["--json"]: raise SystemExit("Usage: python scripts/content.py --json")
    print(json.dumps(public_catalog()[0], ensure_ascii=False, separators=(",", ":")))
