#!/usr/bin/env python3
from __future__ import annotations

import argparse
import hashlib
import json
import os
import sqlite3
import sys
from pathlib import Path
import shutil
import tempfile
import uuid

from build_companion_db import add_companion_arguments, load_companion_inputs, populate_companion_tables
from content import ROOT as DBROOT, collect_public_rows as load_rows
from content import effective_jmdict_mappings, public_catalog, validate_learning_equivalences
from schema_contract import check_row_schema

SCHEMAS = DBROOT / "schemas"

OUTDIR = DBROOT / "dist"
DBFILE = OUTDIR / "manabi-grammar.sqlite"
JS_CLIENT_ZIP = DBROOT / "js-client" / "dist" / "js-client" / "manabi-grammar-db-client.zip"

def collect_rows() -> list[tuple[str, str, int, dict]]:
    check_row_schema()
    try:
        return load_rows(DBROOT)
    except ValueError as error:
        raise SystemExit(str(error)) from error


def create_database(
    rows: list[tuple[str, str, int, dict]],
    relationships: list[dict] | None = None,
    *,
    include_companion: bool = True,
    companion_kwargs: dict | None = None,
) -> None:
    validate_learning_equivalences(rows)
    for _, _, _, data in rows:
        if {"pattern", "compiledPattern", "authoringPattern", "analysisStatus", "analysisSuppression", "testData"} & data.keys():
            raise ValueError("Public content database cannot contain private matching fields")
    if OUTDIR.resolve() != OUTDIR or (DBFILE.exists() and DBFILE.resolve() != DBFILE):
        raise ValueError(f"Unexpected database output target: {DBFILE}")
    OUTDIR.mkdir(exist_ok=True)
    trash = Path.home() / ".Trash"
    if trash.resolve() != trash:
        raise ValueError(f"Unexpected Trash target: {trash}")
    trash.mkdir(exist_ok=True)
    with tempfile.NamedTemporaryFile(prefix=".grammar-", suffix=".sqlite", dir=OUTDIR, delete=False) as temporary:
        staged = Path(temporary.name)
    connection = None
    built = False
    try:
        connection = sqlite3.connect(staged)
        # Distribute a complete single-file snapshot that sqlite3_deserialize can read.
        connection.execute("PRAGMA journal_mode=DELETE;")
        connection.execute("PRAGMA synchronous=NORMAL;")
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS grammar (
              targetLanguage TEXT NOT NULL,
              headword        TEXT NOT NULL,
              variant         INTEGER NOT NULL DEFAULT 1,
              data            TEXT NOT NULL,
              CHECK (variant >= 1),
              PRIMARY KEY (targetLanguage, headword, variant)
            ) STRICT;
            """
        )
        connection.executemany(
            "INSERT INTO grammar(targetLanguage, headword, variant, data) VALUES (?, ?, ?, ?)",
            [
                (target, head, variant, json.dumps(data, ensure_ascii=False, separators=(",", ":")))
                for target, head, variant, data in rows
            ],
        )
        connection.execute("CREATE UNIQUE INDEX grammar_rule_id ON grammar(json_extract(data, '$.ruleID'))")
        connection.execute(
            "CREATE INDEX grammar_jmdict_id ON grammar(json_extract(data, '$.jmdictId')) "
            "WHERE json_extract(data, '$.jmdictId') IS NOT NULL"
        )
        connection.execute("""CREATE TABLE grammar_jmdict_mappings (
            targetLanguage TEXT NOT NULL,
            headword TEXT NOT NULL,
            variant INTEGER NOT NULL CHECK (variant >= 1),
            ruleID TEXT NOT NULL,
            ruleVersion INTEGER NOT NULL,
            mappingIndex INTEGER NOT NULL CHECK (mappingIndex >= 0),
            position INTEGER NOT NULL CHECK (position >= 0),
            comboLength INTEGER NOT NULL CHECK (comboLength >= 1),
            jmdictID INTEGER NOT NULL CHECK (jmdictID >= 1),
            comboKey TEXT NOT NULL,
            form TEXT,
            PRIMARY KEY (ruleID, mappingIndex, position)
        ) STRICT, WITHOUT ROWID""")
        connection.execute(
            "CREATE INDEX grammar_jmdict_mappings_jmdict ON grammar_jmdict_mappings(jmdictID, comboLength, ruleID)"
        )
        connection.execute(
            "CREATE INDEX grammar_jmdict_mappings_combo ON grammar_jmdict_mappings(comboKey, ruleID)"
        )
        jmdict_mapping_rows = []
        for target, head, variant, data in rows:
            mappings = effective_jmdict_mappings(data)
            if not mappings:
                continue
            rule_id = data["ruleID"]
            rule_version = data.get("ruleVersion", 1)
            for mapping_index, mapping in enumerate(mappings):
                ids = mapping["ids"]
                combo_key = "+".join(str(i) for i in ids)
                combo_length = len(ids)
                form = mapping.get("form")
                for pos, jid in enumerate(ids):
                    jmdict_mapping_rows.append((
                        target, head, variant, rule_id, rule_version,
                        mapping_index, pos, combo_length, jid, combo_key, form,
                    ))
        connection.executemany(
            """INSERT INTO grammar_jmdict_mappings
               (targetLanguage, headword, variant, ruleID, ruleVersion,
                mappingIndex, position, comboLength, jmdictID, comboKey, form)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            jmdict_mapping_rows,
        )
        connection.execute("""CREATE TABLE grammar_relationships (
            originReferenceID TEXT NOT NULL,
            originRuleID TEXT NOT NULL,
            originRuleVersion INTEGER NOT NULL,
            targetReferenceID TEXT NOT NULL,
            targetRuleID TEXT NOT NULL,
            targetRuleVersion INTEGER NOT NULL,
            position INTEGER NOT NULL CHECK (position >= 0),
            sourceID TEXT NOT NULL,
            sourceName TEXT NOT NULL,
            attribution TEXT NOT NULL,
            licenseID TEXT NOT NULL,
            licenseURL TEXT NOT NULL,
            sourceURL TEXT NOT NULL,
            attributionURL TEXT NOT NULL,
            archiveTag TEXT NOT NULL,
            archiveCommit TEXT NOT NULL,
            archiveSHA256 TEXT NOT NULL,
            archiveURL TEXT NOT NULL,
            PRIMARY KEY (originReferenceID, position)
        ) STRICT, WITHOUT ROWID""")
        connection.execute(
            "CREATE INDEX grammar_relationships_origin_rule ON grammar_relationships(originRuleID, position)"
        )
        connection.execute(
            "CREATE INDEX grammar_relationships_target_rule ON grammar_relationships(targetRuleID, originRuleID, position)"
        )
        relationship_fields = (
            "originReferenceID", "originRuleID", "originRuleVersion", "targetReferenceID",
            "targetRuleID", "targetRuleVersion", "position", "sourceID", "sourceName",
            "attribution", "licenseID", "licenseURL", "sourceURL", "attributionURL",
            "archiveTag", "archiveCommit", "archiveSHA256", "archiveURL",
        )
        connection.executemany(
            f"INSERT INTO grammar_relationships ({', '.join(relationship_fields)}) VALUES "
            f"({', '.join('?' for _ in relationship_fields)})",
            [tuple(link[field] for field in relationship_fields) for link in relationships or ()],
        )
        # Additive, normalized read surfaces; legacy JSON/Swift clients still
        # read exactly the same grammar table. No duplicated authored bodies.
        connection.execute("""CREATE VIEW grammar_explanations AS
            SELECT g.targetLanguage, g.headword, g.variant,
                   json_extract(g.data, '$.ruleID') AS ruleID,
                   json_extract(g.data, '$.ruleVersion') AS ruleVersion,
                   explanation.key AS contentLocale, explanation.value AS sections
            FROM grammar AS g, json_each(g.data, '$.info') AS explanation""")
        connection.execute("""CREATE VIEW grammar_guides AS
            SELECT e.targetLanguage, e.headword, e.variant, e.ruleID, e.ruleVersion, e.contentLocale,
                   CAST(guide.key AS INTEGER) AS guideIndex,
                   json_extract(guide.value, '$.name') AS name,
                   json_extract(guide.value, '$.url') AS url,
                   coalesce(json_extract(guide.value, '$.recommended'), 0) AS recommended,
                   coalesce(json_extract(guide.value, '$.exampleLink'), 0) AS exampleLink
            FROM grammar_explanations AS e, json_each(e.sections, '$.Guides') AS guide""")
        connection.execute("""CREATE VIEW grammar_examples AS
            SELECT g.targetLanguage, g.headword, g.variant,
                   json_extract(g.data, '$.ruleID') AS ruleID,
                   json_extract(g.data, '$.ruleVersion') AS ruleVersion,
                   CAST(example.key AS INTEGER) AS exampleIndex,
                   json_extract(example.value, '$.sentence') AS sentence,
                   json_extract(example.value, '$.translations') AS translations,
                   json_extract(example.value, '$.translationOrigin') AS translationOrigin,
                   json_extract(example.value, '$.provenance') AS provenance,
                   json_extract(example.value, '$.translationEvidence') AS translationEvidence,
                   json_extract(example.value, '$.sourceUrl') AS sourceUrl,
                   json_extract(example.value, '$.provenance.provider') AS provider,
                   json_extract(example.value, '$.provenance.license.id') AS licenseID,
                   json_extract(example.value, '$.provenance.license.url') AS licenseURL
            FROM grammar AS g, json_each(g.data, '$.exampleSentences') AS example""")
        connection.execute("""CREATE VIEW grammar_example_translations AS
            SELECT e.targetLanguage, e.headword, e.variant, e.ruleID, e.ruleVersion, e.exampleIndex, e.sentence,
                   translation.key AS contentLocale, translation.value AS translation,
                   e.translationOrigin, e.provenance, e.translationEvidence, e.sourceUrl,
                   e.provider, e.licenseID, e.licenseURL
            FROM grammar_examples AS e, json_each(e.translations) AS translation""")
        connection.execute("""CREATE VIEW grammar_example_variants AS
            SELECT g.targetLanguage, g.headword, g.variant,
                   json_extract(g.data, '$.ruleID') AS ruleID,
                   json_extract(g.data, '$.ruleVersion') AS ruleVersion,
                   CAST(example.key AS INTEGER) AS exampleIndex,
                   json_extract(example.value, '$.illustratedVariant.form') AS form,
                   json_extract(example.value, '$.illustratedVariant.guideURLs') AS guideURLs
            FROM grammar AS g, json_each(g.data, '$.exampleSentences') AS example
            WHERE json_type(example.value, '$.illustratedVariant') = 'object'""")
        connection.execute("""CREATE TABLE grammar_reference_bindings (
            targetLanguage TEXT NOT NULL,
            headword TEXT NOT NULL,
            variant INTEGER NOT NULL CHECK (variant >= 1),
            ruleID TEXT NOT NULL,
            ruleVersion INTEGER NOT NULL,
            explanationLocale TEXT NOT NULL,
            referenceID TEXT NOT NULL,
            PRIMARY KEY (referenceID, targetLanguage, headword, variant, explanationLocale)
        ) STRICT, WITHOUT ROWID""")
        connection.execute(
            "CREATE INDEX grammar_reference_bindings_rule ON grammar_reference_bindings(ruleID, explanationLocale)"
        )
        connection.executemany(
            """INSERT INTO grammar_reference_bindings
               (targetLanguage, headword, variant, ruleID, ruleVersion, explanationLocale, referenceID)
               VALUES (?, ?, ?, ?, ?, ?, ?)""",
            [
                (target, head, variant, data["ruleID"], binding["ruleVersion"], binding["readerLanguage"], reference_id)
                for target, head, variant, data in rows
                for binding in data.get("referenceBindings", ())
                for reference_id in binding.get("references", ())
            ],
        )
        # A shared citation is an editorial overlap, separate from source-declared links.
        connection.execute("""CREATE VIEW grammar_shared_references AS
            WITH bindings AS MATERIALIZED (SELECT * FROM grammar_reference_bindings)
            SELECT a.targetLanguage, a.explanationLocale, a.ruleID, a.ruleVersion,
                   a.referenceID, b.ruleID AS otherRuleID, b.ruleVersion AS otherRuleVersion
            FROM bindings AS a JOIN bindings AS b
              ON a.referenceID = b.referenceID AND a.ruleID <> b.ruleID
             AND a.explanationLocale = b.explanationLocale AND a.targetLanguage = b.targetLanguage""")
        if include_companion and all("ruleID" in data for _, _, _, data in rows):
            extra = dict(companion_kwargs or {})
            if extra.get("registry_sha256") is None:
                reg_path = DBROOT / "references/registry.json"
                if reg_path.is_file():
                    extra["registry_sha256"] = hashlib.sha256(reg_path.read_bytes()).hexdigest()
            populate_companion_tables(connection, rows=rows, **extra)
        examples_view = "SELECT 'sentence-db' AS sourceKind, * FROM grammar_examples"
        if include_companion:
            examples_view += """
                UNION ALL
                SELECT 'publisher', d.targetLanguage, d.headword, d.variant, e.ruleID, e.ruleVersion,
                       coalesce(json_array_length(g.data, '$.exampleSentences'), 0),
                       json_extract(e.data, '$.sentence'), json_extract(e.data, '$.translations'),
                       json_extract(e.data, '$.translationOrigin'), json_extract(e.data, '$.provenance'),
                       json_extract(e.data, '$.translationEvidence'), json_extract(e.data, '$.sourceUrl'),
                       json_extract(e.data, '$.provenance.provider'), json_extract(e.data, '$.provenance.license.id'),
                       json_extract(e.data, '$.provenance.license.url')
                FROM lesson_source_examples e JOIN display_metadata d USING (ruleID, ruleVersion)
                JOIN grammar g USING (targetLanguage, headword, variant)"""
        connection.execute("CREATE VIEW grammar_lesson_examples AS " + examples_view)
        # Supplements preview the headword but keep their appended index in the lesson.
        preview_filter = "e.exampleIndex = 0"
        if include_companion:
            preview_filter = """e.sourceKind = 'publisher' OR (e.exampleIndex = 0 AND NOT EXISTS (
                SELECT 1 FROM lesson_source_examples p WHERE p.ruleID = e.ruleID AND p.ruleVersion = e.ruleVersion
            ))"""
        connection.execute("""CREATE VIEW grammar_lesson_previews AS
            SELECT e.*, json_extract(g.data, '$.exampleSentences[' || e.exampleIndex || '].illustratedVariant')
                   AS illustratedVariant
            FROM grammar_lesson_examples e JOIN grammar g USING (targetLanguage, headword, variant)
            WHERE """ + preview_filter)
        connection.commit()
        connection.execute("VACUUM;")
        if connection.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise ValueError("Generated grammar database failed integrity validation")
        built = True
    finally:
        if connection is not None:
            connection.close()
        if not built:
            shutil.move(str(staged), str(trash / f"manabi-failed-grammar-{uuid.uuid4()}.sqlite"))

    os.chmod(staged, 0o644)

    # Publication is a single atomic replacement. A failed build or backup leaves
    # the prior snapshot available, rather than exposing an incomplete database.
    try:
        if DBFILE.exists():
            shutil.copy2(DBFILE, trash / f"manabi-grammar-{uuid.uuid4()}.sqlite")
        staged.replace(DBFILE)
    finally:
        if staged.exists():
            shutil.move(str(staged), str(trash / f"manabi-failed-grammar-{uuid.uuid4()}.sqlite"))


def copy_file_atomically(source: Path, target: Path) -> None:
    """Publish copied bytes and metadata without truncating an existing asset."""
    if target.resolve() != target:
        raise ValueError(f"Unexpected distribution output target: {target}")
    staged = None
    try:
        with tempfile.NamedTemporaryFile(prefix=".distribution-", dir=target.parent, delete=False) as temporary:
            staged = Path(temporary.name)
        shutil.copy2(source, staged)
        if target.resolve() != target:
            raise ValueError(f"Unexpected distribution output target: {target}")
        staged.replace(target)
    finally:
        if staged is not None:
            staged.unlink(missing_ok=True)


def copy_schemas() -> None:
    for schema_name in ("grammar-table-row.schema.json", "grammar-yaml.schema.json", "reference-registry.schema.json"):
        source = SCHEMAS / schema_name
        target = OUTDIR / schema_name
        if target.resolve() != target:
            raise ValueError(f"Unexpected schema output target: {target}")
        target.write_text(source.read_text(encoding="utf-8"), encoding="utf-8")


def copy_js_client_bundle() -> None:
    if not JS_CLIENT_ZIP.exists():
        raise SystemExit(
            "JS client bundle was not found. Ensure 'mise run client-build' has completed successfully."
        )
    target = OUTDIR / "manabi-grammar-db-client.zip"
    if target.resolve() != target:
        raise ValueError(f"Unexpected client output target: {target}")
    copy_file_atomically(JS_CLIENT_ZIP, target)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build consolidated public CC-BY-SA manabi-grammar.sqlite")
    add_companion_arguments(parser)
    args = parser.parse_args(argv)
    if not JS_CLIENT_ZIP.is_file():
        raise SystemExit("JS client bundle missing. Run 'mise run client-build' before rebuilding the database.")
    check_row_schema()
    rows, relationships = public_catalog(DBROOT)
    row_versions = {data["ruleID"]: int(data.get("ruleVersion", 1)) for _, _, _, data in rows}
    try:
        companion_kwargs = load_companion_inputs(args, row_versions)
    except ValueError as error:
        parser.error(str(error))
    create_database(rows, relationships, companion_kwargs=companion_kwargs)
    copy_schemas()
    copy_js_client_bundle()
    registry = DBROOT / "references/registry.json"
    registry_target = OUTDIR / "reference-registry.json"
    if registry_target.resolve() != registry_target:
        raise ValueError(f"Unexpected registry output target: {registry_target}")
    copy_file_atomically(registry, registry_target)
    print(f"Wrote {DBFILE} with {len(rows)} rows")
    return 0


if __name__ == "__main__":
    sys.exit(main())
