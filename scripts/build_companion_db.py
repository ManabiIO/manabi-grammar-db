#!/usr/bin/env python3
"""Populate metadata, search-index, JMdict-matcher, and reference tables in SQLite.

Combines:
- Clean display metadata & duplicate-cluster diagnostics derived from the public DB
- Packed binary search index (MBGFTS01) and JMdict matcher (MBGJMD01)
- Optional verified lesson-sources.json (JGram, Wiktionary, etc.) or reference-catalog
- Optional verified combined relationship graph JSON (graph.json)
- Optional editorial overlay JSON (concise summaries, curated levels, frequency tiers)

The consolidated CC-BY-SA `manabi-grammar.sqlite` produced by `build_db.py` embeds
these tables directly via `populate_companion_tables()`. `build_companion_database()`
is retained as a standalone compatibility wrapper.
"""
from __future__ import annotations

import argparse
from collections import defaultdict
import hashlib
import json
import os
from pathlib import Path
import re
import sqlite3
import struct
import tempfile
import zlib

import jlpt_levels
import source_examples
from build_search_index import build_binary_jmdict_matcher, build_binary_search_index
from content import ROOT, effective_jmdict_mappings, public_catalog


SCHEMA_VERSION = 2


def clean_display_title(headword: str) -> str:
    """Produce a cleaner learner-facing title from legacy JGram headword strings."""
    s = headword.strip()
    # Explicit legacy JGram formatting overrides
    explicit = {
        "あまり　+　動詞(否定形)": "あまり〜ない",
        "あまり〜（動詞）〜ない": "あまり〜ない",
        "たり する　form": "〜たり〜たりする",
        "た形 積もりで": "た積もりで",
        "〜ことに　「は」": "〜ことに(は)",
        "(よ)うが, (よ)うと　ようが　ようと": "(よ)うが / (よ)うと",
        "(よ)うと〜まい, (よ)うが〜まい, ようと〜まい, よう": "(よ)うと〜まい / (よ)うが〜まい",
        "わけには　いかない": "わけにはいかない",
        "に あたらない": "にあたらない",
        "~ず もがな": "〜ずもがな",
        "かたがた(旁)": "かたがた",
        "これ(此・是・之・惟)、それ(其), あれ(彼)": "これ・それ・あれ",
        "そばから, 傍から": "そばから",
        "今ごろになって ~も": "今ごろになって〜も",
    }
    if s in explicit:
        return explicit[s]
    # Strip trailing Japanese full stop (e.g. かい。 / かしら。)
    s = re.sub(r"。+$", "", s)
    # Strip legacy JGram variant numbers like "掛かる　２" or "ほど-2"
    s = re.sub(r"(?:[\s　]+[１２３４５12345]|-\d+)$", "", s)
    # Strip verbose parenthetical kanji/reading glosses when preceded by space
    s = re.sub(r"[\s　]+[（(][^）)]+[）)]$", "", s)
    # Normalize ASCII tilde, fullwidth tilde (U+FF5E), middle-dot ellipsis, and fullwidth parentheses
    s = s.replace("~", "〜").replace("～", "〜").replace("・・・", "〜").replace("（", "(").replace("）", ")")
    s = re.sub(r"〜{2,}", "〜", s)
    # Clean legacy JGram formulas like "て形+しまう" -> "てしまう", "て形+ある" -> "てある", "た形ところで" -> "たところで"
    s = re.sub(r"て形\s*[+＋]\s*", "て", s)
    s = re.sub(r"て形(?=[か-ん])", "て", s)
    s = re.sub(r"た形(?=[か-ん])", "た", s)
    # Clean "stem + 出す" -> "〜出す"
    s = re.sub(r"^stem\s*\+\s*", "〜", s)
    # Normalize variant separators (";", ",", "／", " or ") to uniform " / "
    s = re.sub(r"\s+or\s+", " / ", s)
    s = re.sub(r"\s*[;,／]\s*", " / ", s)
    # Remove stray spaces right after middle dot / Japanese comma and collapse whitespace
    s = re.sub(r"([・、])[\s　]+", r"\1", s)
    s = re.sub(r"[\s　]+", " ", s).strip()
    return s


def parse_jlpt_level(value) -> int | None:
    """Normalize integer (1..5) or string ('N1'..'N5', '1'..'5') JLPT level values."""
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return value if 1 <= value <= 5 else None
    if isinstance(value, str):
        m = re.fullmatch(r"\s*[Nn]?([1-5])\s*", value)
        return int(m.group(1)) if m else None
    return None


def extract_sense_hint(rule_id: str) -> str | None:
    """Derive a human-readable disambiguation hint from semantic ruleID slugs
    (e.g. grammar.ja.souda.appearance -> 'appearance', skipping opaque source IDs)."""
    parts = rule_id.split(".")
    if len(parts) < 4 or parts[2] == "source":
        return None
    slug = parts[-1].strip()
    if not slug or slug.isdigit():
        return None
    return slug.replace("-", " ")


def extract_example_preview(data: dict) -> tuple[str | None, str | None]:
    """Return the first example sentence and English translation (when available) for quick disambiguation."""
    examples = data.get("exampleSentences") or ()
    if not examples:
        return None, None
    first = examples[0]
    sentence = _compact_preview(first.get("sentence"), max_len=140)
    translations = first.get("translations") or {}
    en = _compact_preview(translations.get("en"), max_len=160)
    return sentence, en


def normalized_duplicate_key(headword: str) -> str:
    s = re.sub(r"\.v\d+$", "", headword)
    s = re.sub(r"[（(][^）)]*[）)]", "", s)
    s = s.replace("~", "〜").replace("～", "〜")
    s = re.sub(r"[・、,;/／\s　\-+＋。2２]", "", s)
    # Preserve interior 〜 (so 〜つ〜つ stays distinct from つつ) while stripping leading/trailing 〜.
    s = s.strip("〜")
    return s.strip()


def _compact_preview(text: str | None, max_len: int = 180) -> str | None:
    if not isinstance(text, str):
        return None
    cleaned = re.sub(r"\s+", " ", text).strip()
    if not cleaned:
        return None
    if len(cleaned) <= max_len:
        return cleaned
    window = cleaned[: max_len - 1]
    # Prefer cutting cleanly at a semicolon or sentence boundary in the latter half.
    cut = -1
    for sep in ("; ", ". "):
        idx = window.rfind(sep)
        if idx >= max_len // 2:
            cut = max(cut, idx)
    if cut >= 0:
        clipped = window[:cut].rstrip(" ,;:-–—(\"'“「『")
    else:
        space = window.rfind(" ")
        clipped = window[:space] if space >= max_len // 2 else window
        clipped = clipped.rstrip(" ,;:-–—(\"'“「『")
    # Avoid leaving an unclosed double quote from a truncated inline gloss.
    if clipped.count('"') % 2 == 1:
        q = clipped.rfind('"')
        if q >= max_len // 3:
            clipped = clipped[:q].rstrip(" ,;:-–—(")
    return (clipped or window.rstrip()) + "…"


def _clean_summary_preview(text: str | None, max_len: int = 180) -> str | None:
    """Clean display-only summary previews (stripping legacy JGram shorthand like 'Vm, ', 'Vm、N ', 'Vte ' and fixing punctuation)
    while leaving verbatim licensed text untouched inside lesson_source_entries."""
    if not isinstance(text, str):
        return None
    s = re.sub(r"\s+", " ", text).strip()
    if not s:
        return None
    s = re.sub(
        r"^(?:V(?:te|ta|ru|nai|m|s|t|i)|Adj|Na|N)(?:[、,]\s*(?:V(?:te|ta|ru|nai|m|s|t|i)?|Adj|Na|N))*\s*(?:[、,]\s*|\s+(?=\(|[a-z]))",
        "",
        s,
    )
    s = re.sub(r"^(?:V|N)\s*(?:[、,]\s*|\s+(?=\())", "", s)
    s = re.sub(r"([A-Za-z])`([A-Za-z])", r"\1'\2", s)
    s = re.sub(r";(?=\S)", "; ", s)
    s = re.sub(r"_{2,}", "…", s)
    return _compact_preview(s, max_len=max_len)


def compress_json_blob(payload: dict) -> bytes:
    """Encode a JSON object as a compact framed BLOB:
      0x01 + uint32_le(rawLen) + raw RFC 1951 deflate bytes (when smaller)
      0x00 + raw UTF-8 JSON bytes (otherwise)."""
    raw = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
    comp = zlib.compressobj(level=9, method=zlib.DEFLATED, wbits=-15)
    deflated = comp.compress(raw) + comp.flush()
    if len(deflated) + 5 < len(raw):
        return b"\x01" + struct.pack("<I", len(raw)) + deflated
    return b"\x00" + raw


_GUIDE_PUBLISHER_PREFIX_RE = re.compile(
    r"^(?:Tofugu|Bunpro|IMABI|Maggie Sensei|Tae Kim|Wasabi|JLPT Sensei|Japanese Language Stack Exchange|"
    r"日本語NET|東京外国語大学|国際交流基金「文法を楽しく」|NHK|Wikipedia|Wiktionary)\s*[·・:：\-–—]?\s*",
    re.IGNORECASE,
)


def load_jmdict_entries(jmdict_path: Path) -> tuple[dict[int, list[str]], dict[int, list[str]], dict[int, str]]:
    """Load kana readings, kanji spellings, and English glosses per JMdict entry ID from a JMdict SQLite database."""
    conn = sqlite3.connect(f"file:{jmdict_path}?mode=ro", uri=True)
    try:
        tables = {r[0] for r in conn.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        readings: dict[int, list[str]] = {}
        kanji_map: dict[int, list[str]] = {}
        glosses: dict[int, str] = {}
        if "entries" in tables:
            cols = {r[1] for r in conn.execute("PRAGMA table_info(entries)")}
            if {"id", "kana"}.issubset(cols):
                has_kanji = "kanji" in cols
                has_glosses = "glosses" in cols
                k_col = "kanji" if has_kanji else "''"
                g_col = "glosses" if has_glosses else "''"
                for eid, kanji, kana, gloss in conn.execute(f"SELECT id, {k_col}, kana, {g_col} FROM entries"):
                    eid_int = int(eid)
                    kana_parts = [k.strip() for k in re.split(r"[,/]", kana or "") if k.strip()]
                    if kana_parts:
                        readings[eid_int] = kana_parts[:2]
                    if has_kanji and kanji:
                        kanji_parts = [k.strip() for k in re.split(r"[,/]", kanji) if k.strip()]
                        if kanji_parts:
                            kanji_map[eid_int] = kanji_parts[:4]
                    if has_glosses and isinstance(gloss, str) and gloss.strip():
                        glosses[eid_int] = gloss.strip()
                return readings, kanji_map, glosses
        if "jmdict_terms" in tables:
            for eid, reading in conn.execute(
                "SELECT jmdictID, reading FROM jmdict_terms WHERE reading != '' ORDER BY jmdictID, rowid"
            ):
                lst = readings.setdefault(int(eid), [])
                if reading not in lst and len(lst) < 2:
                    lst.append(reading)
            return readings, kanji_map, glosses
        raise ValueError(f"Unrecognized JMdict SQLite schema in {jmdict_path}: {sorted(tables)}")
    finally:
        conn.close()


def _extract_guide_keywords(data: dict) -> list[str]:
    """Extract informative title phrases from linked external guides (stripped of site boilerplate)."""
    guides = ((data.get("info") or {}).get("en") or {}).get("Guides") or ()
    out: list[str] = []
    for g in guides:
        name = g.get("name")
        if not isinstance(name, str) or not name.strip():
            continue
        cleaned = _GUIDE_PUBLISHER_PREFIX_RE.sub("", name.strip())
        cleaned = cleaned.strip(" \"'“”「」『』()（）·")
        if cleaned:
            out.append(cleaned)
    return out


def _single_jmdict_glosses(mappings: list[dict], jmdict_glosses: dict[int, str] | None) -> tuple[list[str], str | None]:
    """Return full English gloss strings and a compact first-sense preview for single-ID mappings."""
    if not jmdict_glosses:
        return [], None
    collected: list[str] = []
    preview: str | None = None
    for m in mappings:
        if len(m["ids"]) != 1:
            continue
        raw = jmdict_glosses.get(m["ids"][0])
        if not raw:
            continue
        # Keep the first 2 senses for search indexing so obscure 5th senses don't pollute search.
        senses = [s.strip() for s in raw.split("|") if s.strip()]
        if senses:
            collected.append("; ".join(senses[:2]))
            if preview is None:
                preview = _compact_preview(senses[0], max_len=140)
    return collected, preview


def _jmdict_kanji_forms(
    mappings: list[dict],
    jmdict_kanji: dict[int, list[str]] | None,
    jmdict_readings: dict[int, list[str]] | None,
) -> list[str]:
    """Return JMdict kanji spellings (single-ID and primary kanji+kana combo forms)
    so learners searching book kanji like お陰で, 過ぎる, 訳にはいかない, 為に, にも拘らず hit #1."""
    if not jmdict_kanji:
        return []
    out: list[str] = []
    seen: set[str] = set()
    for m in mappings:
        ids = m["ids"]
        if len(ids) == 1:
            for form in jmdict_kanji.get(ids[0], ()):
                if form not in seen:
                    seen.add(form)
                    out.append(form)
            continue
        # For combos, compose primary kanji (falling back to primary kana per component) if at least one component has kanji.
        parts = []
        has_any_kanji = False
        for jid in ids:
            klist = jmdict_kanji.get(jid)
            if klist:
                parts.append(klist[0])
                has_any_kanji = True
            elif jmdict_readings and jmdict_readings.get(jid):
                parts.append(jmdict_readings[jid][0])
            else:
                parts = []
                break
        if parts and has_any_kanji:
            joined = "".join(parts)
            if joined not in seen:
                seen.add(joined)
                out.append(joined)
    return out


def _jmdict_kana_forms(mappings: list[dict], jmdict_readings: dict[int, list[str]] | None) -> list[str]:
    if not jmdict_readings:
        return []
    out: list[str] = []
    seen: set[str] = set()
    for m in mappings:
        ids = m["ids"]
        if len(ids) == 1:
            for reading in jmdict_readings.get(ids[0], ()):
                if reading not in seen:
                    seen.add(reading)
                    out.append(reading)
            continue
        parts = []
        for jid in ids:
            rlist = jmdict_readings.get(jid)
            if not rlist:
                parts = []
                break
            parts.append(rlist[0])
        if parts:
            joined = "".join(parts)
            if joined not in seen:
                seen.add(joined)
                out.append(joined)
    return out


def load_rows_from_grammar_db(db_path: Path) -> list[tuple[str, str, int, dict]]:
    """Read (targetLanguage, headword, variant, data) rows from a compiled grammar SQLite database."""
    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True)
    try:
        rows = []
        for target, headword, variant, raw_data in conn.execute(
            "SELECT targetLanguage, headword, variant, data FROM grammar ORDER BY targetLanguage, headword, variant"
        ):
            rows.append((str(target), str(headword), int(variant), json.loads(raw_data)))
        return rows
    finally:
        conn.close()


def merge_reference_catalog_and_details(
    catalog: dict,
    details: dict | None = None,
    *,
    row_versions: dict[str, int] | None = None,
    omit_comments: bool = False,
) -> tuple[dict, dict | None]:
    """Convert Manabi reference-catalog.json (schemaVersion 2) + optional reference-details.json
    into the unified (lesson_sources, graph) dicts consumed by build_companion_database."""
    if catalog.get("schemaVersion") != 2:
        raise ValueError(f"Unsupported reference-catalog schemaVersion: {catalog.get('schemaVersion')}")
    # The web exporter hashes its canonical JSON before adding the identity.
    # Older standalone fixtures can omit identities only on both sides.
    if "identity" in catalog:
        body = {key: value for key, value in catalog.items() if key != "identity"}
        encoded = json.dumps(body, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
        if catalog["identity"] != hashlib.sha256(encoded).hexdigest():
            raise ValueError("reference-catalog identity does not match catalog content")
    details_by_id: dict[str, dict] = {}
    if details is not None:
        if details.get("schemaVersion") != 2:
            raise ValueError(f"Unsupported reference-details schemaVersion: {details.get('schemaVersion')}")
        if (("identity" in catalog) != ("catalogIdentity" in details)
                or details.get("catalogIdentity") != catalog.get("identity")):
            raise ValueError("reference-details belongs to a different reference-catalog")
        for item in details.get("entries") or ():
            eid = item.get("id")
            if not isinstance(eid, str) or not eid or eid in details_by_id:
                raise ValueError(f"Invalid or duplicate reference detail: {eid}")
            details_by_id[eid] = item

    sources: dict[str, dict] = {}
    for src in catalog.get("sources") or ():
        sid = src.get("id")
        if isinstance(sid, str) and sid:
            sources[sid] = src

    entries: dict[str, dict] = {}
    for item in catalog.get("entries") or ():
        ref_id = item.get("id")
        if not isinstance(ref_id, str) or not ref_id or ref_id in entries:
            raise ValueError(f"Invalid or duplicate catalog reference: {ref_id}")
        merged = dict(item)
        detail = details_by_id.get(ref_id)
        if detail:
            detail_keys = ("level", "formations", "meaningExample", "notes", "related", "sections")
            if not omit_comments:
                detail_keys = (*detail_keys, "comments")
            for k in detail_keys:
                if k in detail and detail[k] is not None:
                    merged[k] = detail[k]
            if detail.get("examples"):
                merged["examples"] = detail["examples"]
        entries[ref_id] = merged

    if unknown := details_by_id.keys() - entries.keys():
        raise ValueError(f"Unknown reference details: {sorted(unknown)[:5]}")

    lessons: dict[str, dict] = {}
    ref_to_rule_bindings: dict[str, list[dict]] = defaultdict(list)
    for rl in catalog.get("ruleLinks") or ():
        rule_id = rl.get("ruleID")
        if not isinstance(rule_id, str) or not rule_id:
            raise ValueError("Missing ruleID in reference-catalog ruleLinks")
        rule_ver = rl.get("ruleVersion")
        if type(rule_ver) is not int or rule_ver < 1:
            raise ValueError(f"Invalid reference-catalog ruleVersion for {rule_id}: {rule_ver!r}")
        if row_versions is not None and row_versions.get(rule_id) != rule_ver:
            raise ValueError(f"Unknown or stale reference-catalog binding for {rule_id}: "
                             f"catalog={rule_ver}, current={row_versions.get(rule_id)}")
        lang = rl.get("readerLanguage") or "en"
        refs = [r for r in (rl.get("references") or ()) if isinstance(r, str) and r]
        if not refs:
            continue
        existing = lessons.get(rule_id)
        if existing is None:
            lessons[rule_id] = {
                "ruleVersion": rule_ver,
                "readerLanguage": lang,
                "references": list(dict.fromkeys(refs)),
            }
        else:
            if existing["ruleVersion"] != rule_ver or existing["readerLanguage"] != lang:
                raise ValueError(f"Conflicting reference-catalog bindings for {rule_id}")
            for r in refs:
                if r not in existing["references"]:
                    existing["references"].append(r)
        for r in refs:
            binding = {"ruleID": rule_id, "ruleVersion": rule_ver}
            if binding not in ref_to_rule_bindings[r]:
                ref_to_rule_bindings[r].append(binding)

    lesson_sources = {
        "schemaVersion": 1,
        "sources": sources,
        "entries": entries,
        "lessons": lessons,
    }

    graph: dict | None = None
    if details_by_id:
        graph_refs = {ref_id: {"bindings": bindings} for ref_id, bindings in ref_to_rule_bindings.items()}
        positions: dict[str, dict] = {}
        for ref_id, detail in sorted(details_by_id.items()):
            related = detail.get("related") or ()
            if not related:
                continue
            source_id = ref_id.split(":")[0]
            for pos, rel in enumerate(related):
                if not isinstance(rel, dict):
                    continue
                target_id = rel.get("target_id")
                target_ref = f"{source_id}:{target_id}" if target_id is not None else None
                resolution = "resolved" if (target_ref and target_ref in ref_to_rule_bindings) else "external"
                pos_key = f"{ref_id}#related#{pos}"
                positions[pos_key] = {
                    "originReferenceID": ref_id,
                    "targetReferenceIDs": [target_ref] if target_ref else [],
                    "kind": "related",
                    "position": pos,
                    "label": rel.get("label"),
                    "resolution": resolution,
                    "sourceID": source_id,
                    "sourceURL": rel.get("source_url"),
                }
        if positions:
            graph = {
                "sources": sources,
                "references": graph_refs,
                "positions": positions,
            }

    return lesson_sources, graph


def merge_source_catalogs_into_lesson_sources(catalogs: list[dict]) -> dict:
    """Convert one or more standalone source catalog JSONs (Takoboto, NINJAL, Wiktionary, JLSE)
    into the unified lesson_sources structure consumed by build_companion_database."""
    sources: dict[str, dict] = {}
    entries: dict[str, dict] = {}
    lessons: dict[str, dict] = {}
    for catalog in catalogs:
        if catalog.get("schemaVersion") != 1:
            raise ValueError("Unsupported source catalog schemaVersion")
        source = catalog.get("source") or {}
        sid = source.get("id")
        if not sid:
            raise ValueError("Source catalog missing source.id")
        if sid in sources:
            raise ValueError(f"Duplicate source catalog: {sid}")
        sources[sid] = source
        for entry in catalog.get("entries") or ():
            ref_id = entry.get("referenceID")
            if not ref_id or entry.get("sourceID", sid) != sid or not ref_id.startswith(sid + ":"):
                raise ValueError(f"Invalid reference for {sid}: {ref_id}")
            # One record can appear under several lessons. A single placement's
            # rule ID must never become part of the shared citation.
            record = {"sourceID": sid, **{k: v for k, v in entry.items() if k not in ("ruleID", "ruleVersion")}}
            if entries.setdefault(ref_id, record) != record:
                raise ValueError(f"Conflicting content for shared reference: {ref_id}")
            bindings = entry.get("bindings", [entry])
            if not isinstance(bindings, list):
                raise ValueError(f"Invalid bindings for {ref_id}")
            for b in bindings:
                rule_id = b.get("ruleID")
                rule_version = b.get("ruleVersion")
                if not rule_id or type(rule_version) is not int:
                    raise ValueError(f"Invalid binding for {ref_id}")
                lesson = lessons.setdefault(rule_id, {
                    "ruleVersion": rule_version,
                    "readerLanguage": "en",
                    "references": [],
                })
                if lesson["ruleVersion"] != rule_version or ref_id in lesson["references"]:
                    raise ValueError(f"Duplicate or inconsistent binding for {rule_id}: {ref_id}")
                lesson["references"].append(ref_id)
    return {"schemaVersion": 1, "sources": sources, "entries": entries, "lessons": lessons}


def _check_bindings(rows, lesson_sources, graph):
    """Check versioned placements before flattening them into the SQLite indexes."""
    versions = {data["ruleID"]: data.get("ruleVersion", 1) for *_, data in rows}

    def check_version(rule_id, version, context):
        if rule_id not in versions or type(version) is not int or version != versions[rule_id]:
            raise ValueError(f"Unknown or stale {context} binding: {rule_id} version {version}")

    approved = {
        data["ruleID"]: {(binding["readerLanguage"], ref_id)
                         for binding in data["referenceBindings"] for ref_id in binding["references"]}
        for *_, data in rows if "referenceBindings" in data
    }
    if lesson_sources is not None:
        if approved and "registrySHA256" in lesson_sources:
            for *_, data in rows:
                rule_id = data["ruleID"]
                expected = data.get("referenceBindings", [])
                if expected != [lesson_sources["lessons"].get(rule_id)]:
                    raise ValueError(f"Missing, stale or reordered lesson sources for {rule_id}")
        entries = lesson_sources.get("entries") or {}
        sources = lesson_sources.get("sources") or {}
        for ref_id, entry in entries.items():
            source = entry.get("sourceID") or ref_id.partition(":")[0]
            if source not in sources or ref_id.partition(":")[0] != source:
                raise ValueError(f"Missing or mismatched source for lesson reference: {ref_id}")
        for rule_id, lesson in (lesson_sources.get("lessons") or {}).items():
            check_version(rule_id, lesson.get("ruleVersion"), "lesson")
            for ref_id in lesson.get("references") or ():
                if ref_id not in entries:
                    raise ValueError(f"Unknown lesson reference for {rule_id}: {ref_id}")
                if rule_id in approved and (lesson.get("readerLanguage", "en"), ref_id) not in approved[rule_id]:
                    raise ValueError(f"Unapproved lesson reference for {rule_id}: {ref_id}")

    if graph is None:
        return
    # Legacy reference-details imports can point outside their partial catalog.
    combined = "schemaVersion" in graph
    if combined:
        if graph["schemaVersion"] != 1 or (graph.get("rules") or {}).keys() != versions.keys():
            raise ValueError("Expected a version 1 relationship graph covering the current rules")
        for rule_id, rule in graph["rules"].items():
            check_version(rule_id, rule.get("ruleVersion"), "graph rule")
    approved_rules = defaultdict(set)
    for rule_id, placements in approved.items():
        for _, ref_id in placements:
            approved_rules[ref_id].add(rule_id)
    refs = graph.get("references") or {}
    for ref_id, ref in refs.items():
        source = ref.get("sourceID")
        if combined and (source not in graph["sources"] or ref_id.partition(":")[0] != source):
            raise ValueError(f"Missing or mismatched graph source for {ref_id}")
        actual = set()
        for binding in ref.get("bindings") or ():
            rule_id = binding.get("ruleID")
            check_version(rule_id, binding.get("ruleVersion"), ref_id)
            if rule_id in actual:
                raise ValueError(f"Duplicate graph binding for {ref_id}: {rule_id}")
            actual.add(rule_id)
        if combined and approved:
            # Historical captures can be unbound. A bound capture must agree
            # with its current Takoboto entry, including reviewed label changes.
            if source == "jgram-wayback":
                if not actual:
                    continue
                key = f"takoboto:{ref.get('sourceEntryID')}"
            else:
                key = ref_id
            if actual != approved_rules.get(key, set()):
                raise ValueError(f"Graph bindings disagree with approved lessons for {ref_id}")
    if combined:
        for key, pos in graph["positions"].items():
            origin = pos.get("originReferenceID")
            if origin not in refs or pos.get("sourceID") != refs[origin]["sourceID"]:
                raise ValueError(f"Invalid graph origin for {key}")
            for ref_id in [*pos["targetReferenceIDs"], *pos.get("candidateReferenceIDs", [])]:
                if ref_id not in refs:
                    raise ValueError(f"Unknown graph reference for {key}: {ref_id}")


def populate_companion_tables(
    conn: sqlite3.Connection,
    *,
    rows=None,
    registry_sha256: str | None = None,
    lesson_sources: dict | None = None,
    lesson_sources_sha256: str | None = None,
    graph: dict | None = None,
    graph_sha256: str | None = None,
    editorial: dict | None = None,
    jmdict_readings: dict[int, list[str]] | None = None,
    jmdict_kanji: dict[int, list[str]] | None = None,
    jmdict_glosses: dict[int, str] | None = None,
) -> dict:
    """Create and populate display, search, JMdict, source, and graph tables in ``conn``."""
    if rows is None:
        rows, _ = public_catalog()
    if registry_sha256 is None:
        reg_path = ROOT / "references/registry.json"
        if reg_path.is_file():
            registry_sha256 = hashlib.sha256(reg_path.read_bytes()).hexdigest()

    if lesson_sources is not None:
        if lesson_sources.get("schemaVersion") != 1:
            raise ValueError("Unsupported lesson-sources schemaVersion")
        if registry_sha256 and lesson_sources.get("registrySHA256") and lesson_sources["registrySHA256"] != registry_sha256:
            raise ValueError("lesson-sources registrySHA256 does not match current reference-registry.json")

    supplements = {}
    if lesson_sources is not None and "sourceExamples" in lesson_sources:
        if not registry_sha256 or lesson_sources.get("registrySHA256") != registry_sha256:
            raise ValueError("Supplemental examples require the current reference registry digest")
        supplements = lesson_sources["sourceExamples"]
        source_examples.validate(rows, supplements)
    _check_bindings(rows, lesson_sources, graph)

    # Compute duplicate / multi-sense clusters (any normalized cleaned-title key shared by 2+ entries)
    by_norm_count: dict[str, int] = defaultdict(int)
    for _, headword, _, _ in rows:
        by_norm_count[normalized_duplicate_key(clean_display_title(headword))] += 1

    # A search rating must resolve to a credited placement, even without private catalogs.
    evidence = jlpt_levels.load_evidence(rows)
    source_summary_by_rule: dict[str, str] = {}
    source_search_chunks_by_rule: dict[str, list[str]] = defaultdict(list)
    if lesson_sources is not None:
        entries_map = lesson_sources.get("entries") or {}
        for rule_id, lesson in (lesson_sources.get("lessons") or {}).items():
            refs = lesson.get("references") or ()
            for ref_id in refs:
                rec = entries_map.get(ref_id) or {}
                for field in ("excerpt", "meaning", "english", "usage"):
                    val = rec.get(field)
                    if isinstance(val, str) and val.strip():
                        source_search_chunks_by_rule[rule_id].append(val.strip())
                        if rule_id not in source_summary_by_rule:
                            preview = _clean_summary_preview(val)
                            if preview:
                                source_summary_by_rule[rule_id] = preview

    editorial_entries_map = (editorial.get("entries") or {}) if editorial is not None else {}

    counts = {
        "displayMetadata": 0,
        "lessonSources": 0,
        "lessonSourceExamples": len(supplements),
        "lessonSourceEntries": 0,
        "lessonSourcePlacements": 0,
        "relationshipEdges": 0,
        "editorialEntries": 0,
    }

    conn.execute("""CREATE TABLE companion_metadata (
        key TEXT PRIMARY KEY,
        value TEXT NOT NULL
    ) STRICT, WITHOUT ROWID""")

    conn.execute("""CREATE TABLE display_metadata (
        ruleID TEXT PRIMARY KEY,
        ruleVersion INTEGER NOT NULL,
        targetLanguage TEXT NOT NULL,
        headword TEXT NOT NULL,
        variant INTEGER NOT NULL CHECK (variant >= 1),
        displayTitle TEXT NOT NULL,
        normalizedKey TEXT NOT NULL,
        duplicateCluster TEXT,
        senseHint TEXT,
        sourceJLPTLevel INTEGER,
        alternativeForms TEXT NOT NULL DEFAULT '[]',
        summaryPreview TEXT,
        exampleSentencePreview TEXT,
        exampleTranslationEN TEXT,
        jmdictMappingCount INTEGER NOT NULL CHECK (jmdictMappingCount >= 0),
        hasSingleJmdict INTEGER NOT NULL CHECK (hasSingleJmdict IN (0, 1)),
        hasComboJmdict INTEGER NOT NULL CHECK (hasComboJmdict IN (0, 1))
    ) STRICT, WITHOUT ROWID""")
    conn.execute("CREATE INDEX display_metadata_jlpt ON display_metadata(sourceJLPTLevel, displayTitle, variant)")
    conn.execute("CREATE INDEX display_metadata_title ON display_metadata(displayTitle)")
    conn.execute(
        "CREATE INDEX display_metadata_cluster ON display_metadata(duplicateCluster, displayTitle, variant) "
        "WHERE duplicateCluster IS NOT NULL"
    )

    conn.execute("""CREATE TABLE companion_blobs (
        key TEXT PRIMARY KEY,
        data BLOB NOT NULL
    ) STRICT""")

    conn.execute("""CREATE TABLE lesson_sources (
        sourceID TEXT PRIMARY KEY,
        name TEXT,
        licenseID TEXT,
        licenseURL TEXT,
        attribution TEXT,
        data TEXT NOT NULL
    ) STRICT, WITHOUT ROWID""")

    conn.execute("""CREATE TABLE lesson_source_examples (
        ruleID TEXT PRIMARY KEY REFERENCES display_metadata(ruleID),
        ruleVersion INTEGER NOT NULL,
        data TEXT NOT NULL CHECK (json_valid(data))
    ) STRICT, WITHOUT ROWID""")

    conn.execute("""CREATE TABLE lesson_source_entries (
        referenceID TEXT PRIMARY KEY,
        sourceID TEXT NOT NULL,
        contentLanguage TEXT,
        title TEXT,
        data BLOB NOT NULL
    ) STRICT""")
    conn.execute("CREATE INDEX lesson_source_entries_source ON lesson_source_entries(sourceID, referenceID)")

    conn.execute("""CREATE TABLE lesson_source_placements (
        ruleID TEXT NOT NULL,
        ruleVersion INTEGER NOT NULL,
        readerLanguage TEXT NOT NULL,
        position INTEGER NOT NULL CHECK (position >= 0),
        referenceID TEXT NOT NULL,
        PRIMARY KEY (ruleID, readerLanguage, position)
    ) STRICT, WITHOUT ROWID""")
    conn.execute("CREATE INDEX lesson_source_placements_ref ON lesson_source_placements(referenceID, ruleID)")

    conn.execute("""CREATE TABLE jlpt_sources (
        sourceID TEXT PRIMARY KEY, data TEXT NOT NULL
    ) STRICT, WITHOUT ROWID""")
    conn.execute("""CREATE TABLE jlpt_citations (
        ruleID TEXT NOT NULL REFERENCES display_metadata(ruleID),
        citationIndex INTEGER NOT NULL CHECK (citationIndex >= 0),
        referenceID TEXT NOT NULL,
        sourceID TEXT NOT NULL REFERENCES jlpt_sources(sourceID),
        sourceJLPTLevel INTEGER NOT NULL CHECK (sourceJLPTLevel BETWEEN 1 AND 5),
        sourceURL TEXT NOT NULL,
        credits TEXT, reviewedAt TEXT, titleSHA256 TEXT, jmdictId INTEGER, guideName TEXT,
        PRIMARY KEY (ruleID, citationIndex)
    ) STRICT, WITHOUT ROWID""")
    conn.execute("""CREATE VIEW grammar_jlpt_levels AS
        SELECT c.ruleID, d.ruleVersion, c.citationIndex, c.referenceID, c.sourceID,
               c.sourceJLPTLevel, c.sourceURL, c.credits, c.reviewedAt, c.titleSHA256, c.jmdictId, c.guideName,
               s.data AS sourceData
        FROM jlpt_citations c JOIN display_metadata d USING (ruleID)
             JOIN jlpt_sources s USING (sourceID)""")

    conn.execute("""CREATE TABLE grammar_jlpt_workbooks (
        ruleID TEXT NOT NULL REFERENCES display_metadata(ruleID),
        edition INTEGER NOT NULL,
        level TEXT NOT NULL,
        mondai INTEGER NOT NULL,
        questionID INTEGER NOT NULL,
        data TEXT NOT NULL,
        PRIMARY KEY (ruleID, edition, level, mondai, questionID)
    ) STRICT, WITHOUT ROWID""")
    conn.execute("""CREATE INDEX jlpt_workbook_matches
        ON grammar_jlpt_workbooks (edition, level, questionID, ruleID)""")
    conn.execute("""CREATE TABLE grammar_jlpt_questions (
        edition INTEGER NOT NULL,
        level TEXT NOT NULL,
        questionID INTEGER NOT NULL,
        mondai INTEGER NOT NULL,
        questionType TEXT NOT NULL,
        data TEXT NOT NULL CHECK (json_valid(data)),
        PRIMARY KEY (edition, level, questionID)
    ) STRICT, WITHOUT ROWID""")

    # Keep graph credits separate. The same publisher can have different modification
    # notices for lesson excerpts and comparisons, even under the same source ID.
    conn.execute("""CREATE TABLE relationship_sources (
        sourceID TEXT PRIMARY KEY,
        data TEXT NOT NULL
    ) STRICT, WITHOUT ROWID""")
    conn.execute("""CREATE TABLE relationship_references (
        referenceID TEXT PRIMARY KEY,
        sourceID TEXT NOT NULL,
        data TEXT NOT NULL
    ) STRICT, WITHOUT ROWID""")

    # Retain unbound senses. A shared category never becomes a relationship edge.
    conn.execute("""CREATE VIEW ninjal_sense_categories AS
        SELECT json_extract(r.data, '$.category') AS category, r.referenceID,
               json_extract(r.data, '$.title') AS title,
               json_extract(b.value, '$.ruleID') AS ruleID,
               json_extract(b.value, '$.ruleVersion') AS ruleVersion,
               r.data AS referenceData, s.data AS sourceData
        FROM relationship_references r JOIN relationship_sources s USING (sourceID)
        LEFT JOIN json_each(r.data, '$.bindings') b ON true
        WHERE r.sourceID = 'ninjal' AND json_type(r.data, '$.category') = 'text'
              AND trim(json_extract(r.data, '$.category')) <> ''""")

    conn.execute("""CREATE TABLE relationship_edges (
        edgeID INTEGER PRIMARY KEY AUTOINCREMENT,
        originRuleID TEXT,
        originReferenceID TEXT NOT NULL,
        targetRuleID TEXT,
        targetReferenceID TEXT,
        kind TEXT NOT NULL,
        position INTEGER NOT NULL CHECK (position >= 0),
        label TEXT,
        resolution TEXT,
        sourceID TEXT NOT NULL,
        data TEXT NOT NULL,
        positionKey TEXT NOT NULL
    ) STRICT""")
    conn.execute("CREATE INDEX relationship_edges_origin ON relationship_edges(originRuleID, kind, position)")
    conn.execute("CREATE INDEX relationship_edges_target ON relationship_edges(targetRuleID, kind, position)")

    conn.execute("""CREATE TABLE editorial_overlay (
        ruleID TEXT PRIMARY KEY,
        ruleVersion INTEGER NOT NULL,
        displayTitle TEXT,
        summaryEN TEXT,
        formation TEXT,
        register TEXT,
        jlptLevel INTEGER,
        frequencyRank INTEGER,
        analysisStatus TEXT,
        data TEXT NOT NULL
    ) STRICT, WITHOUT ROWID""")

    # Populate display_metadata, packed MBGFTS01 search index, and packed MBGJMD01 JMdict matcher
    display_rows = []
    search_docs = []
    jmdict_matcher_records = []
    for target, headword, variant, data in rows:
        rule_id = data["ruleID"]
        rule_version = data.get("ruleVersion", 1)
        ed_rec = editorial_entries_map.get(rule_id) or {}
        cleaned_headword = clean_display_title(headword)
        norm = normalized_duplicate_key(cleaned_headword)
        dup_cluster = norm if by_norm_count[norm] > 1 else None
        sense_hint = extract_sense_hint(rule_id)
        examples = data.get("exampleSentences") or ()
        if rule_id in supplements:
            # Preview the headword itself. Index the published English and all variant translations.
            examples = [supplements[rule_id]["example"], *examples]
        ex_sent, ex_en = extract_example_preview({"exampleSentences": examples})
        mappings = effective_jmdict_mappings(data)
        for m_idx, m in enumerate(mappings):
            jmdict_matcher_records.append({
                "ruleID": rule_id,
                "ruleVersion": rule_version,
                "mappingIndex": m_idx,
                "ids": m["ids"],
                "form": m.get("form"),
            })
        has_single = 1 if any(len(m["ids"]) == 1 for m in mappings) else 0
        has_combo = 1 if any(len(m["ids"]) >= 2 for m in mappings) else 0
        alt_forms = [f for f in (data.get("alternativeForms") or ()) if isinstance(f, str) and f.strip()]
        title = ed_rec.get("displayTitle") or cleaned_headword
        jm_gloss_list, jm_preview = _single_jmdict_glosses(mappings, jmdict_glosses)
        summary_preview = (
            _clean_summary_preview(ed_rec.get("summaryEN"))
            or source_summary_by_rule.get(rule_id)
            or jm_preview
        )
        ratings = evidence.get(rule_id)
        source_jlpt = ratings[0]["sourceJLPTLevel"] if ratings else None
        display_rows.append((
            rule_id, rule_version, target, headword, variant,
            title, norm, dup_cluster, sense_hint,
            source_jlpt,
            json.dumps(alt_forms, ensure_ascii=False, separators=(",", ":")),
            summary_preview, ex_sent, ex_en,
            len(mappings), has_single, has_combo,
        ))
        jmdict_forms = list(dict.fromkeys([
            *(m["form"] for m in mappings if m.get("form")),
            *_jmdict_kanji_forms(mappings, jmdict_kanji, jmdict_readings),
        ]))
        jmdict_kana = _jmdict_kana_forms(mappings, jmdict_readings)
        search_alt_forms = list(dict.fromkeys([*alt_forms, *jmdict_kana]))
        primary_parts = []
        if sense_hint:
            primary_parts.append(sense_hint)
        has_authored_meaning = False
        if isinstance(ed_rec.get("summaryEN"), str) and ed_rec["summaryEN"].strip():
            primary_parts.append(ed_rec["summaryEN"].strip())
            has_authored_meaning = True
        source_chunks = source_search_chunks_by_rule.get(rule_id, ())
        if source_chunks:
            primary_parts.extend(source_chunks)
            has_authored_meaning = True
        if not has_authored_meaning and jm_preview:
            primary_parts.append(jm_preview)

        summary_parts = []
        if isinstance(ed_rec.get("formation"), str) and ed_rec["formation"].strip():
            summary_parts.append(ed_rec["formation"].strip())
        summary_parts.extend(jm_gloss_list)
        summary_parts.extend(_extract_guide_keywords(data))
        example_parts = []
        for ex in examples:
            for tr in (ex.get("translations") or {}).values():
                if isinstance(tr, str):
                    example_parts.append(tr)
        search_docs.append({
            "ruleID": rule_id,
            "displayTitle": title,
            "headword": headword,
            "alternativeForms": search_alt_forms,
            "jmdictForms": jmdict_forms,
            "primaryMeaning": " ; ".join(primary_parts),
            "summaryText": " ; ".join(summary_parts),
            "exampleText": " ".join(example_parts),
            "jlptLevel": source_jlpt,
        })
    conn.executemany(
        """INSERT INTO display_metadata
           (ruleID, ruleVersion, targetLanguage, headword, variant,
            displayTitle, normalizedKey, duplicateCluster, senseHint, sourceJLPTLevel,
            alternativeForms, summaryPreview, exampleSentencePreview, exampleTranslationEN,
            jmdictMappingCount, hasSingleJmdict, hasComboJmdict)
           VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
        display_rows,
    )
    headers = {item["source"]["id"]: item["source"] for records in evidence.values() for item in records}
    conn.executemany("INSERT INTO jlpt_sources VALUES (?, ?)", [
        (key, json.dumps(header, ensure_ascii=False, separators=(",", ":"))) for key, header in headers.items()
    ])
    conn.executemany("INSERT INTO jlpt_citations VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", [
        (rule, index, item["referenceID"], item["source"]["id"], item["sourceJLPTLevel"],
         item["sourceURL"], item["credits"], item["reviewedAt"], item["titleSHA256"], item.get("jmdictId"), item.get("guideName"))
        for rule, records in evidence.items() for index, item in enumerate(records)
    ])
    appearances = list(jlpt_levels.workbook_appearances(rows))
    conn.executemany("INSERT INTO grammar_jlpt_workbooks VALUES (?, ?, ?, ?, ?, ?)", [
        (item["ruleID"], item["edition"], item["level"], item["mondai"], item["questionID"],
         json.dumps(item, ensure_ascii=False, separators=(",", ":"))) for item in appearances
    ])
    counts["workbookAppearances"] = len(appearances)
    questions = list(jlpt_levels.workbook_question_index(appearances))
    conn.executemany("INSERT INTO grammar_jlpt_questions VALUES (?, ?, ?, ?, ?, ?)", [
        (item["edition"], item["level"], item["questionID"], item["mondai"], item["questionType"],
         json.dumps(item, ensure_ascii=False, separators=(",", ":"))) for item in questions
    ])
    counts["workbookQuestions"] = len(questions)
    counts["classifiedRules"] = len(evidence)
    counts["levelCitations"] = sum(map(len, evidence.values()))
    search_blob, search_stats = build_binary_search_index(search_docs, compress=True)
    jmdict_blob, jmdict_stats = build_binary_jmdict_matcher(jmdict_matcher_records, compress=True)
    conn.executemany(
        "INSERT INTO companion_blobs (key, data) VALUES (?, ?)",
        [("searchIndex", search_blob), ("jmdictMatcher", jmdict_blob)],
    )
    counts["displayMetadata"] = len(display_rows)
    counts["searchIndex"] = search_stats
    counts["jmdictMatcher"] = jmdict_stats

    conn.executemany("INSERT INTO lesson_source_examples VALUES (?, ?, ?)", [
        (key, item["ruleVersion"], json.dumps(item["example"], ensure_ascii=False, separators=(",", ":")))
        for key, item in sorted(supplements.items())
    ])

    # Populate lesson_sources if supplied
    if lesson_sources is not None:
        src_rows = []
        for sid, src in sorted((lesson_sources.get("sources") or {}).items()):
            src_rows.append((
                sid, src.get("name"), src.get("licenseID"), src.get("licenseURL"),
                src.get("attribution"), json.dumps(src, ensure_ascii=False, separators=(",", ":")),
            ))
        conn.executemany("INSERT INTO lesson_sources VALUES (?, ?, ?, ?, ?, ?)", src_rows)
        counts["lessonSources"] = len(src_rows)

        ent_rows = []
        for ref_id, rec in sorted((lesson_sources.get("entries") or {}).items()):
            ent_rows.append((
                ref_id, rec.get("sourceID") or ref_id.split(":")[0],
                rec.get("contentLanguage"), rec.get("title") or rec.get("pageTitle"),
                compress_json_blob(rec),
            ))
        conn.executemany("INSERT INTO lesson_source_entries VALUES (?, ?, ?, ?, ?)", ent_rows)
        counts["lessonSourceEntries"] = len(ent_rows)

        place_rows = []
        for rule_id, lesson in sorted((lesson_sources.get("lessons") or {}).items()):
            rv = lesson["ruleVersion"]
            lang = lesson.get("readerLanguage", "en")
            for pos, ref_id in enumerate(lesson.get("references") or ()):
                place_rows.append((rule_id, rv, lang, pos, ref_id))
        conn.executemany("INSERT INTO lesson_source_placements VALUES (?, ?, ?, ?, ?)", place_rows)
        counts["lessonSourcePlacements"] = len(place_rows)

    # Populate relationship_edges (and preserve graph source headers) if supplied
    if graph is not None:
        graph_src_rows = []
        for sid, src in sorted((graph.get("sources") or {}).items()):
            graph_src_rows.append((
                sid, src.get("name"), src.get("licenseID"), src.get("licenseURL"),
                src.get("attribution"), json.dumps(src, ensure_ascii=False, separators=(",", ":")),
            ))
        if graph_src_rows:
            conn.executemany(
                "INSERT INTO relationship_sources VALUES (?, ?)",
                [(row[0], row[-1]) for row in graph_src_rows],
            )
            conn.executemany(
                "INSERT OR IGNORE INTO lesson_sources VALUES (?, ?, ?, ?, ?, ?)",
                graph_src_rows,
            )
            counts["lessonSources"] = conn.execute("SELECT COUNT(*) FROM lesson_sources").fetchone()[0]
        refs = graph.get("references") or {}
        conn.executemany(
            "INSERT INTO relationship_references VALUES (?, ?, ?)",
            ((ref_id, ref.get("sourceID") or ref_id.partition(":")[0],
              json.dumps(ref, ensure_ascii=False, separators=(",", ":")))
             for ref_id, ref in sorted(refs.items())),
        )
        positions = graph.get("positions") or {}
        edge_rows = []
        for pos_key, pos_rec in sorted(positions.items()):
            orig_ref = pos_rec.get("originReferenceID")
            if not orig_ref:
                continue
            orig_bindings = (refs.get(orig_ref) or {}).get("bindings") or []
            orig_rule_ids = [b["ruleID"] for b in orig_bindings if "ruleID" in b] or [None]
            target_refs = pos_rec.get("targetReferenceIDs") or [None]
            kind = pos_rec.get("kind", "related")
            position = int(pos_rec.get("position", 0))
            label = pos_rec.get("label")
            resolution = pos_rec.get("resolution")
            source_id = pos_rec.get("sourceID") or orig_ref.split(":")[0]
            raw_pos = json.dumps(pos_rec, ensure_ascii=False, separators=(",", ":"))
            for orig_rule_id in orig_rule_ids:
                for tref in target_refs:
                    if tref is None:
                        edge_rows.append((
                            orig_rule_id, orig_ref, None, None,
                            kind, position, label, resolution, source_id, raw_pos, pos_key,
                        ))
                    else:
                        t_bindings = (refs.get(tref) or {}).get("bindings") or []
                        t_rule_ids = [b["ruleID"] for b in t_bindings if "ruleID" in b] or [None]
                        for trid in t_rule_ids:
                            edge_rows.append((
                                orig_rule_id, orig_ref, trid, tref,
                                kind, position, label, resolution, source_id, raw_pos, pos_key,
                            ))
        conn.executemany(
            """INSERT INTO relationship_edges
               (originRuleID, originReferenceID, targetRuleID, targetReferenceID,
                kind, position, label, resolution, sourceID, data, positionKey)
               VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)""",
            edge_rows,
        )
        counts["relationshipEdges"] = len(edge_rows)

    # Populate optional editorial overlay (fail-closed on unknown ruleID, stale ruleVersion, or invalid fields)
    if editorial is not None:
        if editorial.get("schemaVersion") not in (None, 1):
            raise ValueError(f"Unsupported editorial overlay schemaVersion: {editorial.get('schemaVersion')!r}")
        row_versions = {data["ruleID"]: int(data.get("ruleVersion", 1)) for _, _, _, data in rows}
        ed_rows = []
        for rule_id, rec in sorted((editorial.get("entries") or {}).items()):
            if rule_id not in row_versions:
                raise ValueError(f"Editorial overlay references unknown ruleID: {rule_id}")
            if "ruleVersion" not in rec or isinstance(rec["ruleVersion"], bool) or not isinstance(rec["ruleVersion"], int):
                raise ValueError(f"Editorial overlay for {rule_id} missing integer ruleVersion")
            if rec["ruleVersion"] != row_versions[rule_id]:
                raise ValueError(
                    f"Stale editorial overlay ruleVersion for {rule_id}: "
                    f"overlay={rec['ruleVersion']}, catalog={row_versions[rule_id]}"
                )
            raw_jlpt = rec.get("jlptLevel")
            parsed_jlpt = parse_jlpt_level(raw_jlpt)
            if raw_jlpt is not None and parsed_jlpt is None:
                raise ValueError(f"Invalid editorial jlptLevel for {rule_id}: {raw_jlpt!r}")
            freq_rank = rec.get("frequencyRank")
            if freq_rank is not None and (isinstance(freq_rank, bool) or not isinstance(freq_rank, int) or freq_rank <= 0):
                raise ValueError(f"Invalid editorial frequencyRank for {rule_id}: {freq_rank!r}")
            ed_rows.append((
                rule_id, rec["ruleVersion"], rec.get("displayTitle"),
                rec.get("summaryEN"), rec.get("formation"), rec.get("register"),
                parsed_jlpt, freq_rank, rec.get("analysisStatus"),
                json.dumps(rec, ensure_ascii=False, separators=(",", ":")),
            ))
        conn.executemany("INSERT INTO editorial_overlay VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)", ed_rows)
        counts["editorialEntries"] = len(ed_rows)

    meta = [
        ("schemaVersion", str(SCHEMA_VERSION)),
        ("rowCount", str(len(rows))),
    ]
    if registry_sha256:
        meta.append(("registrySHA256", registry_sha256))
    if lesson_sources_sha256:
        meta.append(("lessonSourcesSHA256", lesson_sources_sha256))
    if graph_sha256:
        meta.append(("graphSHA256", graph_sha256))
    if jmdict_glosses:
        meta.append(("jmdictLicense", "CC-BY-SA-4.0 (EDRDG JMdict)"))
    conn.executemany("INSERT INTO companion_metadata VALUES (?, ?)", meta)
    return counts


def build_companion_database(
    output_path: Path,
    *,
    rows=None,
    registry_sha256: str | None = None,
    lesson_sources: dict | None = None,
    lesson_sources_sha256: str | None = None,
    graph: dict | None = None,
    graph_sha256: str | None = None,
    editorial: dict | None = None,
    jmdict_readings: dict[int, list[str]] | None = None,
    jmdict_kanji: dict[int, list[str]] | None = None,
    jmdict_glosses: dict[int, str] | None = None,
) -> dict:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".companion-", suffix=".sqlite", dir=str(output_path.parent))
    os.close(fd)
    staged = Path(tmp_name)
    try:
        conn = sqlite3.connect(staged)
        try:
            conn.execute("PRAGMA journal_mode=DELETE;")
            counts = populate_companion_tables(
                conn,
                rows=rows,
                registry_sha256=registry_sha256,
                lesson_sources=lesson_sources,
                lesson_sources_sha256=lesson_sources_sha256,
                graph=graph,
                graph_sha256=graph_sha256,
                editorial=editorial,
                jmdict_readings=jmdict_readings,
                jmdict_kanji=jmdict_kanji,
                jmdict_glosses=jmdict_glosses,
            )
            conn.commit()
            conn.execute("VACUUM;")
            if conn.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
                raise ValueError("Generated companion SQLite failed integrity check")
        finally:
            conn.close()
        os.chmod(staged, 0o644)
        staged.replace(output_path)
    finally:
        if staged.exists():
            staged.unlink()

    counts["outputSHA256"] = hashlib.sha256(output_path.read_bytes()).hexdigest()
    counts["outputBytes"] = output_path.stat().st_size
    return counts


def add_companion_arguments(parser: argparse.ArgumentParser) -> None:
    """Register optional reference-catalog, graph, editorial, and JMdict enrichment flags."""
    parser.add_argument("--lesson-sources", type=Path, help="Optional verified lesson-sources.json")
    parser.add_argument(
        "--reference-catalog",
        type=Path,
        help="Optional schemaVersion 2 reference-catalog.json (e.g. from manabi-grammar-web/src/data)",
    )
    parser.add_argument(
        "--reference-details",
        type=Path,
        help="Optional schemaVersion 2 reference-details.json paired with --reference-catalog",
    )
    parser.add_argument(
        "--omit-comments",
        action="store_true",
        help="Omit unmoderated JGram user forum comments from reference-details to reduce bundle size",
    )
    parser.add_argument(
        "--source-catalog",
        type=Path,
        action="append",
        default=[],
        help="Optional standalone licensed source catalog JSON (repeatable; e.g. Takoboto)",
    )
    parser.add_argument("--graph", type=Path, help="Optional verified combined relationship graph JSON")
    parser.add_argument("--editorial", type=Path, help="Optional Manabi editorial overlay JSON")
    parser.add_argument("--jmdict", type=Path, help="Optional JMdict SQLite to index kana readings and fallback glosses")


def load_companion_inputs(args: argparse.Namespace, row_versions: dict[str, int]) -> dict:
    """Validate and load optional enrichment inputs parsed by ``add_companion_arguments``."""
    source_modes = sum(bool(x) for x in (args.lesson_sources, args.source_catalog, args.reference_catalog))
    if source_modes > 1:
        raise ValueError("Specify at most one of --lesson-sources, --source-catalog, or --reference-catalog")
    if args.reference_details and not args.reference_catalog:
        raise ValueError("--reference-details requires --reference-catalog")

    lesson_sources = lesson_sha = None
    graph = graph_sha = None
    if args.lesson_sources:
        raw = args.lesson_sources.read_bytes()
        lesson_sha = hashlib.sha256(raw).hexdigest()
        lesson_sources = json.loads(raw.decode("utf-8"))
        if not re.fullmatch(r"[0-9a-f]{64}", str(lesson_sources.get("registrySHA256", ""))):
            raise ValueError("--lesson-sources requires a registrySHA256 digest")
    elif args.source_catalog:
        catalogs = [json.loads(p.read_text(encoding="utf-8")) for p in args.source_catalog]
        lesson_sources = merge_source_catalogs_into_lesson_sources(catalogs)
    elif args.reference_catalog:
        raw_cat = args.reference_catalog.read_bytes()
        lesson_sha = hashlib.sha256(raw_cat).hexdigest()
        cat_obj = json.loads(raw_cat.decode("utf-8"))
        det_obj = None
        if args.reference_details:
            raw_det = args.reference_details.read_bytes()
            graph_sha = hashlib.sha256(raw_det).hexdigest()
            det_obj = json.loads(raw_det.decode("utf-8"))
        lesson_sources, graph = merge_reference_catalog_and_details(
            cat_obj,
            det_obj,
            row_versions=row_versions,
            omit_comments=args.omit_comments,
        )

    if args.graph:
        raw = args.graph.read_bytes()
        graph_sha = hashlib.sha256(raw).hexdigest()
        graph = json.loads(raw.decode("utf-8"))
        if graph.get("schemaVersion") != 1:
            raise ValueError("--graph requires a version 1 relationship graph")

    editorial = None
    if args.editorial:
        editorial = json.loads(args.editorial.read_text(encoding="utf-8"))

    jmdict_readings = jmdict_kanji = jmdict_glosses = None
    if args.jmdict:
        jmdict_readings, jmdict_kanji, jmdict_glosses = load_jmdict_entries(args.jmdict)

    return {
        "lesson_sources": lesson_sources,
        "lesson_sources_sha256": lesson_sha,
        "graph": graph,
        "graph_sha256": graph_sha,
        "editorial": editorial,
        "jmdict_readings": jmdict_readings,
        "jmdict_kanji": jmdict_kanji,
        "jmdict_glosses": jmdict_glosses,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, required=True, help="Output standalone SQLite path")
    parser.add_argument(
        "--grammar-db",
        type=Path,
        help="Optional compiled grammar SQLite to source rows/ruleVersions from (defaults to public repo YAML)",
    )
    add_companion_arguments(parser)
    parser.add_argument("--allow-in-repo", action="store_true", help=argparse.SUPPRESS)
    args = parser.parse_args(argv)

    rows = load_rows_from_grammar_db(args.grammar_db) if args.grammar_db else public_catalog()[0]
    row_versions = {data["ruleID"]: int(data.get("ruleVersion", 1)) for _, _, _, data in rows}
    try:
        companion_inputs = load_companion_inputs(args, row_versions)
    except ValueError as err:
        parser.error(str(err))

    result = build_companion_database(args.output, rows=rows, **companion_inputs)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
