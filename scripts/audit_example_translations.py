"""Report English examples, reading reviews, and wording records at a Git revision."""

from __future__ import annotations

import argparse
from io import BytesIO
import json
import os
from pathlib import PurePosixPath
import subprocess
from urllib.parse import quote

import yaml

from content import (
    LANG_DIR_RE, ROOT, YAML_SCHEMA, StrictLoader, entry_identity, load_yaml,
    parse_markdown_sections, validate, validate_example_provenance,
)
from validate_meaning_evidence import bind_example_reading_reviews, registry_indexes, validate_record

PUBLIC_REPOSITORY = "https://github.com/ManabiIO/manabi-grammar-db"
PROVENANCE_SCHEMA = {"$defs": YAML_SCHEMA["$defs"], "$ref": "#/$defs/exampleProvenance"}
MEANING_LEDGER = PurePosixPath("docs/meaning-evidence.json")
REFERENCE_REGISTRY = PurePosixPath("references/registry.json")
REGULAR_BLOB_MODES = {b"100644", b"100755"}


def git(repo, *args, input_bytes=None):
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        input=input_bytes,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env={**os.environ, "GIT_NO_LAZY_FETCH": "1", "GIT_NO_REPLACE_OBJECTS": "1"},
        check=True,
    ).stdout


def committed_files(repo, commit):
    files = {}
    for entry in git(repo, "ls-tree", "-rz", "--full-tree", commit).split(b"\0"):
        if not entry:
            continue
        metadata, filename = entry.split(b"\t", 1)
        mode, kind, object_id = metadata.split(b" ")
        files[PurePosixPath(filename.decode("utf-8"))] = (mode, kind, object_id)
    return files


def committed_text(repo, commit, tree, path):
    entry = tree.get(path)
    if entry is None or entry[0] not in REGULAR_BLOB_MODES or entry[1] != b"blob":
        raise ValueError(f"{commit}:{path}: expected a regular committed file")
    return git(repo, "cat-file", "blob", entry[2].decode("ascii")).decode("utf-8-sig")


def grammar_yaml_at(repo, commit, tree):
    files = [
        (path, object_id) for path, (mode, kind, object_id) in tree.items()
        if kind == b"blob" and mode in REGULAR_BLOB_MODES and len(path.parts) == 2
        and LANG_DIR_RE.fullmatch(path.parts[0]) and path.suffix == ".yaml"
    ]
    batch = b"".join(object_id + b"\n" for _, object_id in files)
    output = BytesIO(git(repo, "cat-file", "--batch", input_bytes=batch))
    for path, expected_id in files:
        header = output.readline().split()
        if len(header) != 3 or header[:2] != [expected_id, b"blob"]:
            raise ValueError(f"{commit}:{path}: missing Git blob")
        text = output.read(int(header[2]))
        if output.read(1) != b"\n":
            raise ValueError(f"{commit}:{path}: truncated Git blob")
        yield path, text.decode("utf-8-sig")


def reading_review_records(repo, commit, tree):
    if MEANING_LEDGER not in tree:
        return {}
    ledger = json.loads(committed_text(repo, commit, tree, MEANING_LEDGER))
    if (not isinstance(ledger, dict) or ledger.get("schemaVersion") != 1
            or not isinstance(ledger.get("entries"), list)):
        raise ValueError(f"{commit}:{MEANING_LEDGER}: invalid Meaning ledger")
    records = {}
    seen_paths = set()
    for record in ledger["entries"]:
        if not isinstance(record, dict):
            raise ValueError(f"{commit}:{MEANING_LEDGER}: evidence record must be an object")
        relative = record.get("path")
        if not isinstance(relative, str) or relative in seen_paths:
            raise ValueError(f"{commit}:{MEANING_LEDGER}: invalid or duplicate evidence path: {relative!r}")
        seen_paths.add(relative)
        if "exampleReadingReviews" not in record:
            continue
        path = PurePosixPath(relative)
        if (len(path.parts) != 2 or not LANG_DIR_RE.fullmatch(path.parts[0])
                or not path.name.endswith(".en.md") or path.as_posix() != relative):
            raise ValueError(f"{commit}:{MEANING_LEDGER}: invalid English reading review path: {relative!r}")
        yaml_path = path.with_name(path.name[:-6] + ".yaml")
        records[yaml_path] = (path, record)
    return records


def validated_reading_reviews(repo, commit, tree, path, record, data, reference_ids, bindings):
    relative = f"{commit}:{path}"
    headword, _variant = entry_identity(path.name[:-6])
    meaning = parse_markdown_sections(committed_text(repo, commit, tree, path), headword, relative).get("Meaning")
    if meaning is None:
        raise ValueError(f"{relative}: example reading reviews need an English Meaning section")
    rule_id = data.get("ruleID")
    errors = validate_record(relative, meaning, record, data, rule_id, bindings.get(rule_id, set()), reference_ids)
    if errors:
        raise ValueError("; ".join(errors))
    return bind_example_reading_reviews(relative, record, data)


def mapping_fields(node):
    return {key.value: (key, value) for key, value in node.value}


def exact_lines(text, field):
    key, value = field
    start = key.start_mark.index
    end = value.end_mark.index
    # Block scalars' end marks can extend past their last source line.
    end = start + len(text[start:end].rstrip())
    return [text.count("\n", 0, start) + 1, text.count("\n", 0, end) + 1]


def english_translations(example):
    return {
        locale: translation
        for locale, translation in example.get("translations", {}).items()
        if locale == "en" or locale.startswith("en-")
    }


def audit_example_translations(repo=ROOT, revision="HEAD"):
    commit = git(repo, "rev-parse", "--verify", "--end-of-options", f"{revision}^{{commit}}")
    commit = commit.decode("ascii").strip()
    tree = committed_files(repo, commit)
    review_records = reading_review_records(repo, commit, tree)
    reference_ids, bindings = {}, {}
    if review_records:
        registry = json.loads(committed_text(repo, commit, tree, REFERENCE_REGISTRY))
        reference_ids, bindings = registry_indexes(registry)
    rows = []
    for path, text in grammar_yaml_at(repo, commit, tree):
        source = f"{commit}:{path}"
        data = load_yaml(text, source)
        target = path.parts[0].removeprefix("grammar-")
        examples = data.get("exampleSentences", [])
        review_record = review_records.pop(path, None)
        if review_record is None and not any(english_translations(example) for example in examples):
            continue
        if data.get("targetLanguage", target) != target:
            raise ValueError(f"{source}: targetLanguage must match the grammar directory")
        for index, example in enumerate(examples):
            if "provenance" in example:
                validate(example["provenance"], PROVENANCE_SCHEMA,
                         f"{source}: exampleSentences[{index}].provenance")
        validate_example_provenance(data, target, source)
        reviews = {}
        if review_record is not None:
            meaning_path, record = review_record
            reviews = validated_reading_reviews(repo, commit, tree, meaning_path, record, data,
                                                reference_ids, bindings)
        if not examples:
            continue
        root_node = yaml.compose(text, Loader=StrictLoader)
        sequence = mapping_fields(root_node)["exampleSentences"][1]
        for example, node in zip(examples, sequence.value, strict=True):
            translations = english_translations(example)
            if not translations:
                continue
            fields = mapping_fields(node)
            sentence_lines = exact_lines(text, fields["sentence"])
            translation_fields = mapping_fields(fields["translations"][1])
            provenance = example.get("provenance")
            for locale, english in translations.items():
                translation_lines = exact_lines(text, translation_fields[locale])
                first = min(sentence_lines[0], translation_lines[0])
                last = max(sentence_lines[1], translation_lines[1])
                pair = (
                    provenance if provenance and (
                        provenance.get("translation", {}).get("language") == locale
                        or (provenance.get("translationRelation") == "english-original"
                            and provenance["original"]["language"] == locale)
                    )
                    else None
                )
                anchor = f"L{first}" if first == last else f"L{first}-L{last}"
                rows.append({
                    "ruleID": data.get("ruleID"),
                    "targetLanguage": target,
                    "sentence": example["sentence"],
                    "english": english,
                    "translationLanguage": locale,
                    "translationOrigin": example.get("translationOrigin") if locale == "en" else None,
                    "translationEvidence": example.get("translationEvidence") if locale == "en" else None,
                    "projectPublication": {
                        "url": f"{PUBLIC_REPOSITORY}/blob/{commit}/{quote(path.as_posix())}#{anchor}",
                        "sentenceLines": sentence_lines,
                        "translationLines": translation_lines,
                    },
                    "exampleSourceUrl": example.get("sourceUrl"),
                    "externalProvenance": pair,
                    **({"originalProvenance": provenance} if provenance and "translation" not in provenance else {}),
                    "readingReview": reviews.get((example["sentence"], english)) if locale == "en" else None,
                })
    if review_records:
        raise ValueError(f"{commit}:{MEANING_LEDGER}: reading review has no committed YAML: {next(iter(review_records))}")
    return {"revision": commit, "examples": rows}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "revision", nargs="?", default="HEAD", help="committed Git revision (default: HEAD)"
    )
    args = parser.parse_args()
    try:
        result = audit_example_translations(revision=args.revision)
    except subprocess.CalledProcessError as error:
        detail = error.stderr.decode("utf-8", errors="replace").strip()
        parser.error(detail or "Git could not read the revision")
    except ValueError as error:
        parser.error(str(error))
    print(json.dumps(result, ensure_ascii=False, indent=2))


if __name__ == "__main__":
    main()
