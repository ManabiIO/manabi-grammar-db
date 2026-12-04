"""Report English examples and their publication and attribution records at a Git revision."""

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
    LANG_DIR_RE, ROOT, YAML_SCHEMA, StrictLoader, load_yaml, validate, validate_example_provenance,
)

PUBLIC_REPOSITORY = "https://github.com/ManabiIO/manabi-grammar-db"
PROVENANCE_SCHEMA = {"$defs": YAML_SCHEMA["$defs"], "$ref": "#/$defs/exampleProvenance"}


def git(repo, *args, input_bytes=None):
    return subprocess.run(
        ["git", "-C", str(repo), *args],
        input=input_bytes,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        env={**os.environ, "GIT_NO_LAZY_FETCH": "1", "GIT_NO_REPLACE_OBJECTS": "1"},
        check=True,
    ).stdout


def grammar_yaml_at(repo, commit):
    files = []
    for entry in git(repo, "ls-tree", "-rz", "--full-tree", commit).split(b"\0"):
        if not entry:
            continue
        metadata, filename = entry.split(b"\t", 1)
        mode, kind, object_id = metadata.split(b" ")
        path = PurePosixPath(filename.decode("utf-8"))
        if (kind == b"blob" and mode in {b"100644", b"100755"} and len(path.parts) == 2
                and LANG_DIR_RE.fullmatch(path.parts[0]) and path.suffix == ".yaml"):
            files.append((path.as_posix(), object_id))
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
    rows = []
    for path, text in grammar_yaml_at(repo, commit):
        source = f"{commit}:{path}"
        data = load_yaml(text, source)
        target = path.split("/", 1)[0].removeprefix("grammar-")
        examples = data.get("exampleSentences", [])
        if not any(english_translations(example) for example in examples):
            continue
        if data.get("targetLanguage", target) != target:
            raise ValueError(f"{source}: targetLanguage must match the grammar directory")
        for index, example in enumerate(examples):
            if "provenance" in example:
                validate(example["provenance"], PROVENANCE_SCHEMA,
                         f"{source}: exampleSentences[{index}].provenance")
        validate_example_provenance(data, target, source)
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
                    provenance if provenance and provenance["translation"]["language"] == locale
                    else None
                )
                anchor = f"L{first}" if first == last else f"L{first}-L{last}"
                rows.append({
                    "ruleID": data["ruleID"],
                    "targetLanguage": target,
                    "sentence": example["sentence"],
                    "english": english,
                    "translationLanguage": locale,
                    "projectPublication": {
                        "url": f"{PUBLIC_REPOSITORY}/blob/{commit}/{quote(path)}#{anchor}",
                        "sentenceLines": sentence_lines,
                        "translationLines": translation_lines,
                    },
                    "exampleSourceUrl": example.get("sourceUrl"),
                    "externalProvenance": pair,
                })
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
