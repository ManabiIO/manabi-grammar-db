#!/usr/bin/env python3
"""Validate grammar JMdict mappings and learning equivalents against a JMdict snapshot."""
from __future__ import annotations

import argparse
import json
import sqlite3
import tarfile
from pathlib import Path

from content import ROOT, collect_rows, effective_jmdict_mappings


def load_valid_jmdict_ids(path: Path) -> set[int]:
    if path.suffix in {".sqlite", ".db"}:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "jmdict_terms" in tables:
                return {int(r[0]) for r in conn.execute("SELECT DISTINCT jmdictID FROM jmdict_terms")}
            if "entries" in tables:
                return {int(r[0]) for r in conn.execute("SELECT id FROM entries")}
            raise ValueError(f"Unrecognized JMdict SQLite schema in {path}: {sorted(tables)}")
        finally:
            conn.close()
    if path.suffix == ".json":
        data = json.loads(path.read_text(encoding="utf-8"))
        return {int(w["id"]) for w in data["words"]}
    # Support tar.gz containing jmdict-all-*.json
    with tarfile.open(path, "r:*") as tf:
        for member in tf.getmembers():
            if member.name.endswith(".json"):
                data = json.load(tf.extractfile(member))
                return {int(w["id"]) for w in data["words"]}
    raise ValueError(f"Unsupported JMdict source format: {path}")


GRAMMATICAL_POS_TAGS = frozenset({
    "prt", "conj", "aux", "aux-v", "aux-adj", "exp", "suf", "pref",
    "adv", "adv-to", "pn", "int", "cop", "ctr", "adj-pn", "n-adv", "n-t", "n-suf",
})


def _metadata_from_jmdict_words(words: list[dict]) -> tuple[set[int], dict[int, dict], dict[str, list[int]]]:
    entries: dict[int, dict] = {}
    by_kana: dict[str, list[int]] = {}
    for w in words:
        eid_int = int(w["id"])
        kanji_list = [k["text"].strip() for k in w.get("kanji", ()) if k.get("text", "").strip()]
        kana_list = [k["text"].strip() for k in w.get("kana", ()) if k.get("text", "").strip()]
        pos_set = {p.strip() for s in w.get("sense", ()) for p in s.get("partOfSpeech", ()) if p.strip()}
        gloss_parts = [
            "; ".join(g["text"] for g in s.get("gloss", ()) if g.get("text"))
            for s in w.get("sense", ())
        ]
        entries[eid_int] = {
            "kanji": ",".join(kanji_list),
            "kana": kana_list,
            "pos": pos_set,
            "glosses": " | ".join(p for p in gloss_parts if p),
        }
        for k in kana_list:
            by_kana.setdefault(k, []).append(eid_int)
    return set(entries.keys()), entries, by_kana


def load_jmdict_metadata(path: Path) -> tuple[set[int], dict[int, dict] | None, dict[str, list[int]] | None]:
    """Load valid JMdict IDs and, when available, full entry POS/kana metadata for homograph checks."""
    if path.suffix in {".sqlite", ".db"}:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            if "entries" in tables:
                cols = {r[1] for r in conn.execute("PRAGMA table_info(entries)")}
                if {"id", "kanji", "kana", "pos", "glosses"}.issubset(cols):
                    entries: dict[int, dict] = {}
                    by_kana: dict[str, list[int]] = {}
                    for eid, kanji, kana, pos, glosses in conn.execute(
                        "SELECT id, kanji, kana, pos, glosses FROM entries"
                    ):
                        eid_int = int(eid)
                        pos_set = {p.strip() for p in (pos or "").split(",") if p.strip()}
                        kana_list = [k.strip() for k in (kana or "").split(",") if k.strip()]
                        entries[eid_int] = {
                            "kanji": kanji or "",
                            "kana": kana_list,
                            "pos": pos_set,
                            "glosses": glosses or "",
                        }
                        for k in kana_list:
                            by_kana.setdefault(k, []).append(eid_int)
                    return set(entries.keys()), entries, by_kana
                return {int(r[0]) for r in conn.execute("SELECT id FROM entries")}, None, None
            if "jmdict_terms" in tables:
                return {int(r[0]) for r in conn.execute("SELECT DISTINCT jmdictID FROM jmdict_terms")}, None, None
            raise ValueError(f"Unrecognized JMdict SQLite schema in {path}: {sorted(tables)}")
        finally:
            conn.close()
    if path.suffix == ".json":
        data = json.loads(path.read_text(encoding="utf-8"))
        return _metadata_from_jmdict_words(data["words"])
    with tarfile.open(path, "r:*") as tf:
        for member in tf.getmembers():
            if member.name.endswith(".json"):
                data = json.load(tf.extractfile(member))
                return _metadata_from_jmdict_words(data["words"])
    return load_valid_jmdict_ids(path), None, None


def validate_mappings(
    rows,
    valid_ids: set[int] | None = None,
    *,
    entry_metadata: dict[int, dict] | None = None,
    by_kana: dict[str, list[int]] | None = None,
) -> dict:
    errors = []
    warnings = []
    mapped_points = 0
    single_id_points = 0
    combo_only_points = 0
    total_mappings = 0
    total_combos = 0
    unmapped = []

    for language, headword, variant, data in rows:
        rule_id = data["ruleID"]
        mappings = effective_jmdict_mappings(data)
        if not mappings:
            unmapped.append({"ruleID": rule_id, "headword": headword, "variant": variant})
            continue
        mapped_points += 1
        has_single = any(len(m["ids"]) == 1 for m in mappings)
        if has_single:
            single_id_points += 1
        else:
            combo_only_points += 1
        total_mappings += len(mappings)
        total_combos += sum(1 for m in mappings if len(m["ids"]) >= 2)
        if valid_ids is not None:
            equivalent = data.get("learningEquivalentJmdictId")
            for idx, m in enumerate(mappings):
                for jid in m["ids"]:
                    if jid not in valid_ids:
                        field = ("learningEquivalentJmdictId" if m["ids"] == [equivalent]
                                 else f"mapping[{idx}]")
                        errors.append(
                            f"{rule_id} ({headword}): {field} references unknown JMdict ID {jid}"
                        )
        if entry_metadata is not None and by_kana is not None:
            for idx, m in enumerate(mappings):
                if len(m["ids"]) != 1:
                    continue
                jid = m["ids"][0]
                meta = entry_metadata.get(jid)
                if not meta or (meta["pos"] & GRAMMATICAL_POS_TAGS):
                    continue
                # If the mapped JMdict entry's kanji explicitly appears in the grammar headword
                # (e.g. 〜際 -> 際, 旨 -> 旨), it is an intentional kanji match rather than a kana homograph error.
                kanji_forms = [k.strip() for k in (meta.get("kanji") or "").replace("/", ",").split(",") if k.strip()]
                if any(kf in headword for kf in kanji_forms):
                    continue
                # Flag non-grammatical single-ID entries if a grammatical homograph shares the exact reading
                gram_alts = []
                for reading in meta["kana"]:
                    for alt_id in by_kana.get(reading, ()):
                        if alt_id != jid and (entry_metadata[alt_id]["pos"] & GRAMMATICAL_POS_TAGS):
                            gram_alts.append(alt_id)
                if gram_alts:
                    warnings.append({
                        "ruleID": rule_id,
                        "headword": headword,
                        "mappingIndex": idx,
                        "jmdictId": jid,
                        "pos": sorted(meta["pos"]),
                        "glosses": meta["glosses"][:120],
                        "grammaticalHomographs": sorted(set(gram_alts))[:5],
                    })

    return {
        "totalPoints": len(rows),
        "mappedPoints": mapped_points,
        "unmappedPoints": len(unmapped),
        "singleIdPoints": single_id_points,
        "comboOnlyPoints": combo_only_points,
        "totalMappings": total_mappings,
        "totalCombos": total_combos,
        "coveragePercent": round((mapped_points / len(rows) * 100.0), 2) if rows else 0.0,
        "errors": errors,
        "warnings": warnings,
        "unmapped": unmapped,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--jmdict", type=Path, help="Optional JMdict SQLite/JSON/tar.gz to verify ID existence")
    parser.add_argument("--require-full", action="store_true", help="Fail if any entry lacks JMdict mappings")
    args = parser.parse_args(argv)

    valid_ids = entry_metadata = by_kana = None
    if args.jmdict:
        valid_ids, entry_metadata, by_kana = load_jmdict_metadata(args.jmdict)
    rows = collect_rows(ROOT)
    report = validate_mappings(rows, valid_ids, entry_metadata=entry_metadata, by_kana=by_kana)
    print(json.dumps(report, ensure_ascii=False, indent=2))
    if report["errors"]:
        return 1
    if args.require_full and report["unmappedPoints"] > 0:
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
