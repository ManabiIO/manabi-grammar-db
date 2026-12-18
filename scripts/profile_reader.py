"""Profile the native Reader search and matching APIs against a paired SQLite snapshot."""

from __future__ import annotations

import argparse
import hashlib
import os
import sqlite3
import subprocess
from contextlib import closing
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BENCHMARK = "GrammarReadOnlyMatcherBenchmarkTests"


def check_pair(grammar: Path, companion: Path, registry: Path) -> str:
    """Reject mismatched public and companion builds before timing the Swift client."""
    with registry.open("rb") as file:
        registry_sha = hashlib.file_digest(file, "sha256").hexdigest()

    with closing(sqlite3.connect(grammar.as_uri() + "?mode=ro", uri=True)) as db:
        public_rows = db.execute("""
            SELECT json_extract(data, '$.ruleID'), json_extract(data, '$.ruleVersion'),
                   targetLanguage, headword, variant
            FROM grammar ORDER BY 1
        """).fetchall()

    with closing(sqlite3.connect(companion.as_uri() + "?mode=ro", uri=True)) as db:
        metadata = dict(db.execute("SELECT key, value FROM companion_metadata"))
        if metadata.get("registrySHA256") != registry_sha:
            raise ValueError("Companion registry digest differs from the supplied registry")
        companion_rows = db.execute("""
            SELECT ruleID, ruleVersion, targetLanguage, headword, variant
            FROM display_metadata ORDER BY ruleID
        """).fetchall()
    if not public_rows or public_rows != companion_rows:
        raise ValueError("Public grammar and companion identities or versions differ")
    return registry_sha


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--swift-package", type=Path, required=True, help="manabi-grammar-swift checkout")
    parser.add_argument("--companion", type=Path, required=True)
    parser.add_argument("--grammar-db", type=Path, default=ROOT / "dist/manabi-grammar.sqlite")
    parser.add_argument("--registry", type=Path, default=ROOT / "dist/reference-registry.json")
    args = parser.parse_args()
    package = args.swift_package.resolve(strict=True)
    if not (package / "Tests/ManabiGrammarDBTests" / f"{BENCHMARK}.swift").is_file():
        parser.error(f"Swift checkout lacks {BENCHMARK}")
    grammar = args.grammar_db.resolve(strict=True)
    companion = args.companion.resolve(strict=True)
    registry_sha = check_pair(grammar, companion, args.registry)
    return subprocess.run(
        ["swift", "test", "-c", "release", "--jobs", "2", "--filter", BENCHMARK],
        cwd=package,
        env={
            **os.environ,
            "MANABI_GRAMMAR_BENCHMARK": "1",
            "MANABI_GRAMMAR_DATABASE": str(grammar),
            "MANABI_GRAMMAR_COMPANION": str(companion),
            "MANABI_GRAMMAR_REGISTRY_SHA256": registry_sha,
        },
    ).returncode


if __name__ == "__main__":
    raise SystemExit(main())
