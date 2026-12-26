#!/usr/bin/env python3
"""Export public Manabi Grammar DB entries as a Yomitan v3 term dictionary ZIP.

Public content only: refuses any private matching fields. Generates a
deterministic Yomitan v3 archive (index.json, tag_bank_1.json, term_bank_*.json)
with structured-content cards linking back to the Manabi Grammar Library.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import urllib.parse
import zipfile
from pathlib import Path
from typing import Any

from audit_coverage import with_source_examples
from content import ROOT as DBROOT, collect_public_rows, web_url

PRIVATE_FIELDS = {
    "pattern",
    "compiledPattern",
    "authoringPattern",
    "analysisStatus",
    "analysisSuppression",
    "testData",
}

JA_CHAR_RE = re.compile(r"[\u3040-\u309f\u30a0-\u30ff\u4e00-\u9fff々〆ヵヶ]")
ASCII_ALNUM_RE = re.compile(r"[A-Za-z0-9]")
SPLIT_HEADWORD_RE = re.compile(r"(?:[,、;；/\u3000]+|(?<![A-Za-z])or(?![A-Za-z]))")
PAREN_GROUP_RE = re.compile(r"[（(]([^()（）]{1,12})[）)]")
NOISE_PREFIX_RE = re.compile(r"^(?:Q|N|V|A|stem\s*\+\s*|名詞\s*\+\s*|動詞\s*\+\s*|て形\s*\+\s*|[〜~～\-‐‑–—・…\s]+)+")
NOISE_SUFFIX_RE = re.compile(r"(?:[〜~～\-‐‑–—・…。！？!?.\s]+|\s+form|\s*\d+)$")
FIXED_ZIP_TIME = (2026, 1, 1, 0, 0, 0)
TERM_BANK_SHARD_SIZE = 10_000


def _clean_single_term(raw: str) -> list[str]:
    text = raw.strip()
    if not text:
        return []
    # Strip trailing gloss/variant markers like "２" or "(否定形)" containing grammar labels
    text = re.sub(r"[（(][^()（）]*(?:否定|肯定|動詞|名詞|形容詞|語幹|形)[^()（）]*[）)]", "", text)
    # Expand optional parentheticals like "(よ)うが" -> ["ようが", "うが"], "途端（に）" -> ["途端に", "途端"]
    variants = [text]
    for _ in range(2):
        expanded: list[str] = []
        for candidate in variants:
            match = PAREN_GROUP_RE.search(candidate)
            if not match:
                expanded.append(candidate)
                continue
            inner = match.group(1).strip()
            prefix = candidate[: match.start()]
            suffix = candidate[match.end() :]
            # If inner contains a reading/kanji separator like "て在る・て有る", treat as standalone alternatives
            if "・" in inner or "、" in inner:
                expanded.append(prefix + suffix)
                for piece in re.split(r"[・、]", inner):
                    if piece.strip():
                        expanded.append(piece.strip())
            else:
                expanded.append(prefix + inner + suffix)
                expanded.append(prefix + suffix)
        variants = expanded

    cleaned: list[str] = []
    for candidate in variants:
        item = candidate.replace("「", "").replace("」", "")
        item = re.sub(r"\s+", "", item)
        # Strip trailing ASCII/romaji slug annotations (e.g. "まえde-ni-mae")
        item = re.sub(r"[A-Za-z][A-Za-z0-9\-]*$", "", item)
        item = NOISE_PREFIX_RE.sub("", item)
        item = NOISE_SUFFIX_RE.sub("", item)
        # Drop internal placeholder tildes (e.g. "ば〜ほど" -> extract segments; never emit 1-char fragments!)
        if any(ch in item for ch in ("〜", "~", "～", "…", "・", "+")):
            for seg in re.split(r"[〜~～…・+]+", item):
                seg = NOISE_PREFIX_RE.sub("", NOISE_SUFFIX_RE.sub("", seg.strip()))
                if (
                    2 <= len(seg) <= 24
                    and JA_CHAR_RE.search(seg)
                    and not ASCII_ALNUM_RE.search(seg)
                    and seg not in cleaned
                ):
                    cleaned.append(seg)
            continue
        if (
            1 <= len(item) <= 24
            and JA_CHAR_RE.search(item)
            and not ASCII_ALNUM_RE.search(item)
            and item not in cleaned
        ):
            cleaned.append(item)
    return cleaned


def _is_standalone_single_char_headword(headword: str, term: str) -> bool:
    """Allow 1-char Yomitan terms only when the headword itself is that standalone particle/suffix."""
    if len(term) != 1:
        return True
    for part in SPLIT_HEADWORD_RE.split(headword):
        stripped = NOISE_PREFIX_RE.sub("", NOISE_SUFFIX_RE.sub("", re.sub(r"\s+", "", part)))
        if stripped == term:
            return True
    return False


def extract_lookup_terms(
    headword: str,
    alternative_forms: list[str] | None = None,
    reference_aliases: list[str] | None = None,
) -> list[str]:
    """Derive deduplicated Yomitan lookup surface terms for a grammar point."""
    raw_candidates: list[str] = []
    for part in SPLIT_HEADWORD_RE.split(headword):
        raw_candidates.append(part)
    for alt in alternative_forms or ():
        if isinstance(alt, str):
            for part in SPLIT_HEADWORD_RE.split(alt):
                raw_candidates.append(part)
    for alias in reference_aliases or ():
        if isinstance(alias, str):
            for part in SPLIT_HEADWORD_RE.split(alias):
                raw_candidates.append(part)

    terms: list[str] = []
    seen: set[str] = set()
    for raw in raw_candidates:
        for term in _clean_single_term(raw):
            if term not in seen and _is_standalone_single_char_headword(headword, term):
                seen.add(term)
                terms.append(term)
    # A discontinuous pattern may have no safe contiguous alias. Keep the full
    # dictionary headword searchable without indexing isolated particles.
    if not terms and re.fullmatch(r"〜?[ぁ-ゖ](?:〜[ぁ-ゖ])+", headword):
        terms.append(headword)
    return terms


def _manabi_page_url(target_language: str, headword: str, variant: int, locale: str = "en") -> str:
    encoded = urllib.parse.quote(headword, safe="")
    return f"https://manabi.io/{locale}/grammar/{target_language}/{encoded}/{variant}"


def _example_credit(example: dict[str, Any]) -> dict[str, Any] | None:
    """Keep each source's notices with its own sentence, including in offline dictionaries."""
    provenance = example.get("provenance") or {}
    license_info = provenance.get("license") or {}
    notes = []
    links = []
    urls = set()

    def add_link(label, url):
        if (isinstance(url, str) and url.startswith("https://") and "\\" not in url
                and web_url(url) and url not in urls):
            urls.add(url)
            if links:
                links.append(" · ")
            links.append({"tag": "a", "href": url, "content": label})

    article = provenance.get("article") or {}
    if article.get("primaryTranslatorID"):
        notes.append(f'{article["title"]} · {article["member"]} · {article["dump"]} · '
                     f'Article translator {article["primaryTranslatorID"]}')
    loc = provenance.get("sentenceDB") or {}
    if loc.get("meetingID"):
        notes.append(f'{loc["split"]} · {loc["meetingID"]} · Turn {provenance["original"]["sentenceID"]}')
    for field in ("original", "translation"):
        citation = provenance.get(field) or {}
        if not citation:
            continue
        language = citation["language"].upper()
        label = f'{language} {citation["sentenceID"]}'
        if citation.get("currentOwner"):
            notes.append(f'{label} · Current owner {citation["currentOwner"]}')
        if citation.get("attribution"):
            notes.append(citation["attribution"])
        add_link("EN / JA transcript" if loc.get("meetingID") else label, citation.get("url"))
        if citation.get("corpusURL"):
            add_link(f'{citation["corpus"]} {citation["corpusID"]}', citation["corpusURL"])
    for field in ("attribution", "modifications"):
        note = provenance.get(field)
        if note and not any(note in existing for existing in notes):
            notes.append(note)
    if example.get("translationOrigin") == "ai":
        notes.append("Manabi supplied the AI translation. Source credits apply to Japanese.")
    add_link("Source", example.get("sourceUrl"))
    add_link("Credits", provenance.get("attributionURL"))
    add_link("Source archive", (provenance.get("archive") or {}).get("url"))
    add_link("Transcription", (provenance.get("transcription") or {}).get("historyURL"))
    add_link("Scan", (provenance.get("scan") or {}).get("recordURL"))
    add_link("History", provenance.get("historyURL") or article.get("historyURL"))
    add_link("Earlier revision", article.get("earlierRevisionURL"))
    add_link("Translation evidence", example.get("translationEvidence"))
    add_link(license_info.get("id", "License"), license_info.get("url"))
    if not notes and not links:
        return None
    if not provenance and len(links) == 1:
        return links[0]
    title = " · ".join(filter(None, [provenance.get("provider"), license_info.get("id")])) or "Sources"
    sections = [{"tag": "summary", "content": title}]
    if links:
        sections.append({"tag": "div", "content": links})
    sections.extend({"tag": "div", "content": note} for note in notes)
    return {"tag": "details", "style": {"fontSize": "85%"}, "content": sections}


def _build_structured_card(
    target_language: str,
    headword: str,
    variant: int,
    data: dict[str, Any],
    *,
    locale: str = "en",
    enrichment: dict[str, Any] | None = None,
) -> dict[str, Any]:
    blocks: list[Any] = []

    # Title row with canonical displayTitle (or headword) + optional JLPT badge
    display_title = (enrichment or {}).get("displayTitle") or data.get("displayTitle") or headword
    header_items: list[Any] = [
        {"tag": "span", "style": {"fontWeight": "bold"}, "content": str(display_title).strip() or headword},
    ]
    if variant > 1:
        header_items.append(
            {"tag": "span", "style": {"fontSize": "85%", "marginLeft": "0.4em"}, "content": f"(variant {variant})"}
        )
    level_label = (enrichment or {}).get("levelLabel") or data.get("levelLabel")
    if isinstance(level_label, str) and level_label.strip():
        header_items.append(
            {"tag": "span", "style": {"fontSize": "80%", "marginLeft": "0.5em"}, "content": f"[{level_label.strip()}]"}
        )
    blocks.append({"tag": "div", "content": header_items})

    # Meaning / summary from enrichment or authored info sections
    meaning = (enrichment or {}).get("meaning")
    if isinstance(meaning, str) and meaning.strip():
        blocks.append({"tag": "div", "style": {"marginTop": "0.25em"}, "content": meaning.strip()})

    formations = [
        f.strip()
        for f in ((enrichment or {}).get("formations") or ())
        if isinstance(f, str) and f.strip()
    ][:3]
    if formations:
        blocks.append(
            {
                "tag": "div",
                "style": {"marginTop": "0.2em", "fontSize": "90%"},
                "content": [
                    {"tag": "span", "style": {"fontWeight": "bold"}, "content": "Formation: "},
                    " / ".join(formations),
                ],
            }
        )

    info_locale = data.get("info", {}).get(locale, {})
    if isinstance(info_locale, dict):
        for section_name, section_value in info_locale.items():
            if section_name in ("Guides", "Related"):
                continue
            if isinstance(section_value, str) and section_value.strip():
                snippet = " ".join(section_value.strip().split())
                if len(snippet) > 360:
                    snippet = snippet[:357].rstrip() + "..."
                blocks.append(
                    {
                        "tag": "div",
                        "style": {"marginTop": "0.25em"},
                        "content": [
                            {"tag": "span", "style": {"fontWeight": "bold"}, "content": f"{section_name}: "},
                            snippet,
                        ],
                    }
                )

    # Keep all credited placements. Show the first three immediately.
    examples = [
        ex
        for ex in data.get("exampleSentences", ())
        if isinstance(ex, dict) and isinstance(ex.get("sentence"), str) and ex["sentence"].strip()
    ]
    if not examples and enrichment:
        examples = [
            ex
            for ex in enrichment.get("examples", ())
            if isinstance(ex, dict) and isinstance(ex.get("sentence"), str) and ex["sentence"].strip()
        ][:2]
    if examples:
        ex_items: list[Any] = []
        for ex in examples:
            sentence = ex["sentence"].strip()
            translations = ex.get("translations") or {}
            en_tr = translations.get(locale) or translations.get("en")
            line: list[Any] = [{"tag": "div", "content": sentence}]
            if isinstance(en_tr, str) and en_tr.strip():
                line.append({"tag": "div", "style": {"fontSize": "90%"}, "content": en_tr.strip()})
            if variant_info := ex.get("illustratedVariant"):
                for url in variant_info["guideURLs"]:
                    if web_url(url) and url.startswith("https://"):
                        line.append({"tag": "a", "href": url, "content": variant_info["form"]})
            if credit := _example_credit(ex):
                line.append(credit)
            ex_items.append({"tag": "li", "content": line})
        style = {"marginTop": "0.3em", "paddingLeft": "1.2em"}
        blocks.append({"tag": "ul", "style": style, "content": ex_items[:3]})
        if len(ex_items) > 3:
            blocks.append({"tag": "details", "content": [
                {"tag": "summary", "content": f"More examples ({len(ex_items) - 3})"},
                {"tag": "ul", "style": style, "content": ex_items[3:]},
            ]})

    # Preserve focused links and text fragments in their original order.
    guides = info_locale.get("Guides", []) if isinstance(info_locale, dict) else []
    link_items: list[Any] = [
        {
            "tag": "a",
            "href": _manabi_page_url(target_language, headword, variant, locale),
            "content": "Manabi Grammar Library",
        }
    ]
    links = [{"tag": "a", "href": guide["url"], "content": guide["name"]} for guide in guides
             if isinstance(guide, dict) and isinstance(guide.get("name"), str) and web_url(guide.get("url"))]
    for link in links[:3]:
        link_items.extend([" · ", link])
    blocks.append({"tag": "div", "style": {"marginTop": "0.3em", "fontSize": "85%"}, "content": link_items})
    if len(links) > 3:
        blocks.append({"tag": "details", "content": [
            {"tag": "summary", "content": f"More guides ({len(links) - 3})"},
            *({"tag": "div", "content": link} for link in links[3:]),
        ]})

    return {"type": "structured-content", "content": blocks}


def _load_registry_aliases(db_root: Path) -> dict[str, list[str]]:
    reg_path = db_root / "references" / "registry.json"
    if not reg_path.exists():
        return {}
    registry = json.loads(reg_path.read_text(encoding="utf-8"))
    by_id: dict[str, list[str]] = {}
    for ref in registry.get("references", ()):
        if isinstance(ref, dict) and isinstance(ref.get("id"), str):
            aliases = [a for a in ref.get("aliases", ()) if isinstance(a, str)]
            by_id[ref["id"]] = aliases
    return by_id


def build_yomitan_entries(
    rows: list[tuple[str, str, int, dict[str, Any]]],
    *,
    registry_aliases: dict[str, list[str]] | None = None,
    enrichment_by_rule: dict[str, dict[str, Any]] | None = None,
    locale: str = "en",
) -> list[list[Any]]:
    """Convert public grammar rows into Yomitan v3 term bank entries."""
    entries: list[list[Any]] = []
    aliases_map = registry_aliases or {}
    enrich_map = enrichment_by_rule or {}

    for seq, (target, headword, variant, data) in enumerate(
        sorted(rows, key=lambda r: (r[0], r[1], r[2])), start=1
    ):
        if PRIVATE_FIELDS & data.keys():
            raise ValueError(f"Refusing to export private matching fields for {headword}")
        if target != "ja":
            continue

        ref_aliases: list[str] = []
        for binding in data.get("referenceBindings", ()):
            if isinstance(binding, dict):
                for ref_id in binding.get("references", ()):
                    ref_aliases.extend(aliases_map.get(ref_id, ()))

        terms = extract_lookup_terms(
            headword,
            data.get("alternativeForms"),
            ref_aliases,
        )
        if not terms:
            continue

        rule_id = data.get("ruleID", "")
        enrichment = enrich_map.get(rule_id)
        card = _build_structured_card(
            target, headword, variant, data, locale=locale, enrichment=enrichment
        )
        level_label = (enrichment or {}).get("levelLabel") or data.get("levelLabel") or ""
        tags = ["grammar"]
        if isinstance(level_label, str):
            jlpt = re.search(r"N[1-5]", level_label)
            if jlpt:
                tags.append(jlpt.group(0))
        tag_str = " ".join(tags)

        # Prefer longer, more specific grammar expressions slightly higher in lookup score.
        # Yomitan v3 matches expression directly when reading is empty.
        for term in terms:
            score = min(100, len(term) * 5)
            entries.append([
                term,       # expression
                "",         # reading
                tag_str,    # definition tags
                "",         # deinflection rules (grammar expressions match directly)
                score,      # popularity / ordering score
                [card],     # definitions (structured-content)
                seq,        # sequence number
                "grammar",  # term tags
            ])

    entries.sort(key=lambda item: (item[0], item[6]))
    return entries


def load_enrichment_file(path: Path) -> tuple[dict[str, dict[str, Any]], list[str]]:
    """Load optional public enrichment JSON ({byRuleID, attributions})."""
    payload = json.loads(path.read_text(encoding="utf-8"))
    raw_map = payload.get("byRuleID", payload) if isinstance(payload, dict) else {}
    if not isinstance(raw_map, dict):
        raise ValueError(f"Invalid enrichment payload in {path}")
    by_rule: dict[str, dict[str, Any]] = {}
    for rule_id, item in raw_map.items():
        if not isinstance(rule_id, str) or not isinstance(item, dict):
            continue
        if PRIVATE_FIELDS & item.keys():
            raise ValueError(f"Refusing private fields in enrichment for {rule_id}")
        by_rule[rule_id] = item
    attributions = [
        a.strip()
        for a in (payload.get("attributions") or ())
        if isinstance(a, str) and a.strip()
    ]
    return by_rule, attributions


def export_yomitan_zip(
    output_path: Path,
    *,
    db_root: Path = DBROOT,
    revision: str = "2026.12",
    locale: str = "en",
    enrichment_by_rule: dict[str, dict[str, Any]] | None = None,
    extra_attributions: list[str] | None = None,
    lesson_sources: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Build a deterministic Yomitan v3 ZIP dictionary from public grammar rows."""
    rows = collect_public_rows(db_root)
    if lesson_sources is not None:
        digest = hashlib.sha256((db_root / "references/registry.json").read_bytes()).hexdigest()
        rows = with_source_examples(rows, lesson_sources, digest)
    registry_aliases = _load_registry_aliases(db_root)
    entries = build_yomitan_entries(
        rows,
        registry_aliases=registry_aliases,
        enrichment_by_rule=enrichment_by_rule,
        locale=locale,
    )

    if len({entry[6] for entry in entries}) != sum(target == "ja" for target, *_ in rows):
        raise ValueError("Yomitan export omitted a Japanese lesson without a lookup term")

    attribution_parts = [
        "Manabi Grammar Database (https://github.com/ManabiIO/manabi-grammar-db).",
        "Expand each example’s source credit for contributor notices, original links, licenses and changes.",
    ]
    for extra in extra_attributions or ():
        if extra and extra not in attribution_parts:
            attribution_parts.append(extra)

    index_json = {
        "title": "Manabi Japanese Grammar",
        "format": 3,
        "revision": revision,
        "sequenced": True,
        "author": "Manabi",
        "url": "https://manabi.io/grammar",
        "description": (
            "Japanese grammar reference exported from manabi-grammar-db with short meanings, "
            "JLPT level tags, curated study guides, bilingual example sentences, and links to Manabi Grammar Library."
        ),
        "attribution": " ".join(attribution_parts),
        "sourceLanguage": "ja",
        "targetLanguage": locale,
    }
    tag_bank = [
        ["grammar", "partOfSpeech", 0, "Japanese grammar point", 0],
        ["N5", "category", 1, "JLPT N5 grammar", 0],
        ["N4", "category", 2, "JLPT N4 grammar", 0],
        ["N3", "category", 3, "JLPT N3 grammar", 0],
        ["N2", "category", 4, "JLPT N2 grammar", 0],
        ["N1", "category", 5, "JLPT N1 grammar", 0],
    ]

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output_path, "w", compression=zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        def _write_json(arcname: str, payload: Any) -> None:
            info = zipfile.ZipInfo(arcname, date_time=FIXED_ZIP_TIME)
            info.compress_type = zipfile.ZIP_DEFLATED
            info.external_attr = 0o644 << 16
            encoded = json.dumps(payload, ensure_ascii=False, separators=(",", ":")).encode("utf-8")
            zf.writestr(info, encoded)

        _write_json("index.json", index_json)
        _write_json("tag_bank_1.json", tag_bank)
        bank_count = 0
        for offset in range(0, max(1, len(entries)), TERM_BANK_SHARD_SIZE):
            bank_count += 1
            shard = entries[offset : offset + TERM_BANK_SHARD_SIZE]
            _write_json(f"term_bank_{bank_count}.json", shard)

    return {
        "output": str(output_path),
        "publicRows": len(rows),
        "termEntries": len(entries),
        "uniqueTerms": len({e[0] for e in entries}),
        "termBanks": bank_count,
        "zipBytes": output_path.stat().st_size,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Export public Manabi Grammar DB as a Yomitan v3 ZIP")
    parser.add_argument(
        "--output",
        type=Path,
        default=DBROOT / "dist" / "manabi-grammar-yomitan-ja-en.zip",
        help="Destination .zip path",
    )
    parser.add_argument("--revision", default="2026.12", help="Yomitan dictionary revision string")
    parser.add_argument("--locale", default="en", help="Explanation/translation locale (default: en)")
    parser.add_argument(
        "--enrichment",
        type=Path,
        default=None,
        help="Optional public enrichment JSON ({byRuleID, attributions}) with meanings/JLPT/formations",
    )
    parser.add_argument("--lesson-sources", type=Path,
                        help="verified lesson bundle with publisher examples (imports only the examples)")
    args = parser.parse_args(argv)
    enrichment_by_rule = None
    extra_attributions = None
    if args.enrichment is not None:
        enrichment_by_rule, extra_attributions = load_enrichment_file(args.enrichment)
    summary = export_yomitan_zip(
        args.output,
        revision=args.revision,
        locale=args.locale,
        enrichment_by_rule=enrichment_by_rule,
        extra_attributions=extra_attributions,
        lesson_sources=json.loads(args.lesson_sources.read_bytes()) if args.lesson_sources else None,
    )
    if enrichment_by_rule is not None:
        summary["enrichedRules"] = len(enrichment_by_rule)
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
