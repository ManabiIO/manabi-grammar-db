"""Build the credited English and Japanese sources for all current lessons."""
import argparse
import hashlib
from pathlib import Path
import sqlite3

import source_examples
from build_jlse_catalog import build_catalog as answers
from build_ninjal_catalog import build_catalog as ninjal
from build_source_catalog import build_source_catalog, write_catalog
from build_wiktionary_catalog import build_catalog as wiktionary
from content import ROOT, load_registry, public_catalog


def project(registry, rows, catalogs):
    """Join only exact, versioned placements. Keep one copy of each credited entry."""
    expected_sources = {s["id"]: s for s in registry["sources"]}
    refs = {r["id"]: r for r in registry["references"]}
    sources, entries, lessons = {}, {}, {}
    remaining = set()
    for b in registry["bindings"]:
        rule = b["ruleID"]
        if b["readerLanguage"] != "en" or rule in lessons or not b["references"]:
            raise ValueError(f"Expected one English reader binding for {rule}")
        lessons[rule] = {k: b[k] for k in ("ruleVersion", "readerLanguage", "references")}
        remaining.update((rule, b["ruleVersion"], key) for key in b["references"])
    if {data["ruleID"]: data["ruleVersion"] for *_, data in rows} != {
            rule: b["ruleVersion"] for rule, b in lessons.items()}:
        raise ValueError("Every current lesson needs a versioned source binding")

    for catalog in catalogs:
        source = catalog["source"]
        name = source["id"]
        if (catalog["schemaVersion"] != 1 or name in sources or name not in expected_sources
                or any(source.get(k) != v for k, v in expected_sources[name].items())):
            raise ValueError(f"Duplicate or inconsistent source header: {name}")
        sources[name] = source
        for entry in catalog["entries"]:
            key = entry["referenceID"]
            placements = entry["bindings"] if name == "ninjal" else [entry]
            if not placements:  # The comparison catalog also has unbound NINJAL senses.
                continue
            ref = refs.get(key)
            if (not ref or ref["sourceID"] != name
                    or any(entry[k] != ref[k] for k in entry.keys() & ref.keys())):
                raise ValueError(f"Source identity mismatch: {key}")
            for b in placements:
                claim = b["ruleID"], b["ruleVersion"], key
                if claim not in remaining:
                    raise ValueError(f"Unexpected, duplicate or stale placement: {claim}")
                remaining.remove(claim)
            # The separate graph may point outside this set of lessons. Keep
            # only display-safe formation segments for NINJAL, never raw tags.
            omit = {"id", "ruleID", "ruleVersion", "bindings", "relationships"}
            if name == "ninjal":
                omit.add("formations")
            record = {k: v for k, v in {**ref, **entry}.items() if k not in omit}
            if entries.setdefault(key, record) != record:
                raise ValueError(f"Conflicting content for shared reference: {key}")

    if remaining or sources.keys() != expected_sources.keys() or entries.keys() != refs.keys():
        raise ValueError(f"Incomplete lesson sources. Missing placements: {sorted(remaining)[:5]}")
    return {"schemaVersion": 1, "sources": sources, "entries": entries, "lessons": lessons}


def build(takoboto, archive, wiki_cache, answer_cache, offline, *, example_cache=None):
    path = ROOT / "references/registry.json"
    digest = hashlib.sha256(path.read_bytes()).hexdigest()
    registry = load_registry(path)
    rows, _ = public_catalog()
    result = project(registry, rows, [
        build_source_catalog(takoboto),
        wiktionary(wiki_cache, offline),
        wiktionary(wiki_cache, offline, edition="ja"),
        ninjal(archive),
        answers(answer_cache, offline),
    ])
    if example_cache is not None:
        result["sourceExamples"] = source_examples.build(
            rows, registry, takoboto, example_cache, offline, archive, result["sources"]["ninjal"])
    if hashlib.sha256(path.read_bytes()).hexdigest() != digest:
        raise ValueError("Reference registry changed during build")
    return {**result, "registrySHA256": digest}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--takoboto", type=Path, required=True, help="pinned grammar.sqlite")
    parser.add_argument("--ninjal", type=Path, required=True, help="pinned XML ZIP")
    parser.add_argument("--wiki-cache", type=Path, required=True, help="both Wiktionary editions")
    parser.add_argument("--answer-cache", type=Path, required=True, help="Stack Exchange revisions")
    parser.add_argument("--example-cache", type=Path,
                        help="select JGram, NINJAL and literary examples using a Wikisource and Aozora cache")
    parser.add_argument("--offline", action="store_true", help="require all requested caches to be populated")
    parser.add_argument("--output", type=Path, required=True, help="new JSON path outside the repository")
    args = parser.parse_args()
    try:
        if args.output.resolve().is_relative_to(ROOT):
            raise ValueError("Keep licensed catalogs outside the repository")
        result = build(args.takoboto, args.ninjal, args.wiki_cache, args.answer_cache, args.offline,
                       example_cache=args.example_cache)
        write_catalog(args.output, result)
        print(f"{len(result['lessons'])} lessons, {len(result['entries'])} references, "
              f"{len(result['sources'])} sources, {len(result.get('sourceExamples', {}))} supplemental examples, "
              f"SHA-256 {hashlib.sha256(args.output.read_bytes()).hexdigest()}")
    except (OSError, ValueError, EOFError, sqlite3.Error) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
