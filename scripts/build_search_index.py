"""Build compact Manabitan-style packed binary inverted search indexes (MBGFTS01)."""
from __future__ import annotations

from collections import defaultdict
import re
import struct
import unicodedata
import zlib


MAGIC = b"MBGFTS01"
JMDICT_MATCHER_MAGIC = b"MBGJMD01"
FLAG_DEFLATE = 1
PHRASE_PREFIX = "\x01"

FIELD_EXACT_FORM = 1 << 0
FIELD_TITLE = 1 << 1
FIELD_HEADWORD_OR_ALT = 1 << 2
FIELD_JMDICT_FORM = 1 << 3
FIELD_SUMMARY = 1 << 4
FIELD_EXAMPLE = 1 << 5
FIELD_PRIMARY_MEANING = 1 << 6

_LATIN_TOKEN_RE = re.compile(r"[a-z0-9]+(?:'[a-z0-9]+)*")
_JP_RUN_RE = re.compile(r"[\u3040-\u309f\u30a0-\u30ff\u4e00-\u9fff\u3400-\u4dbf\u3005\u30fc]+")


def fnv1a_64(data: bytes) -> int:
    h = 0xCBF29CE484222325
    for b in data:
        h ^= b
        h = (h * 0x100000001B3) & 0xFFFFFFFFFFFFFFFF
    return h


def fold_search_text(value: str) -> str:
    """Deterministic cross-platform folding matching Swift's GrammarSearchIndex.fold."""
    s = unicodedata.normalize("NFKC", value).lower()
    out = []
    for ch in s:
        code = ord(ch)
        if 0x30A1 <= code <= 0x30F6:
            out.append(chr(code - 0x60))
        elif ch in ("\u2018", "\u2019"):
            out.append("'")
        else:
            out.append(ch)
    return "".join(out)


def extract_tokens(
    text: str,
    *,
    include_jp_unigrams: bool = False,
    include_jp_bigrams: bool = True,
    include_latin_bigrams: bool = False,
) -> set[str]:
    folded = fold_search_text(text)
    tokens: set[str] = set()
    latin_words: list[str] = []
    for m in _LATIN_TOKEN_RE.finditer(folded):
        tok = m.group(0)
        if 2 <= len(tok) <= 64:
            tokens.add(tok)
            if include_latin_bigrams:
                latin_words.append(tok)
    if include_latin_bigrams and len(latin_words) >= 2:
        # Index adjacent English word bigrams under the \x01 namespace within each
        # semicolon/pipe-delimited gloss clause so "have to" matches "have to do"
        # (never "to have a tendency") without contaminating prefix scans like "to*".
        for clause in re.split(r"[;|,.!?\n]+", folded):
            words = [m.group(0) for m in _LATIN_TOKEN_RE.finditer(clause) if 2 <= len(m.group(0)) <= 32]
            for i in range(len(words) - 1):
                phrase = f"{PHRASE_PREFIX}{words[i]} {words[i + 1]}"
                if len(phrase) <= 64:
                    tokens.add(phrase)
    if include_jp_unigrams or include_jp_bigrams:
        for run in _JP_RUN_RE.findall(folded):
            n = len(run)
            if include_jp_unigrams:
                for ch in run:
                    tokens.add(ch)
            if include_jp_bigrams and n >= 2:
                for i in range(n - 1):
                    tokens.add(run[i : i + 2])
                if n <= 12:
                    tokens.add(run)
            elif include_jp_bigrams and n == 1:
                tokens.add(run)
    return tokens


def extract_exact_forms(text: str) -> set[str]:
    folded = fold_search_text(text)
    forms: set[str] = set()
    # Split on "/" or "・" variant separators and strip wave dashes/wrappers.
    # Keep only complete variant forms (never split sub-runs across interior 〜)
    # so searching "ほど" ranks ほど above ば〜ほど.
    for part in re.split(r"[/・、,;]+", folded):
        cleaned = re.sub(r"[〜～~\s()\[\]「」]+", "", part)
        if cleaned and len(cleaned.encode("utf-8")) <= 255:
            forms.add(cleaned)
    return forms


def build_binary_search_index(documents: list[dict], *, compress: bool = True) -> tuple[bytes, dict]:
    """Encode documents into a compact MBGFTS01 binary inverted index.

    Each document dict expects:
      - ruleID: str
      - displayTitle: str
      - headword: str
      - alternativeForms: list[str]
      - jmdictForms: list[str]
      - summaryText: str
      - exampleText: str
      - jlptLevel: int | None (1..5)
    """
    if len(documents) > 65535:
        raise ValueError("MBGFTS01 supports at most 65535 documents")

    postings: dict[bytes, dict[int, int]] = defaultdict(dict)

    def add_tokens(doc_id: int, tokens: set[str], bit: int) -> None:
        for tok in tokens:
            raw = tok.encode("utf-8")
            if 1 <= len(raw) <= 255:
                postings[raw][doc_id] = postings[raw].get(doc_id, 0) | bit

    doc_jlpt = bytearray()
    doc_title_lens = bytearray()
    doc_rule_id_lens = bytearray()
    doc_rule_id_bytes = bytearray()

    for doc_id, doc in enumerate(documents):
        rule_id_bytes = doc["ruleID"].encode("utf-8")
        if len(rule_id_bytes) > 65535:
            raise ValueError(f"ruleID too long: {doc['ruleID']}")
        lvl = doc.get("jlptLevel")
        doc_jlpt.append(lvl if isinstance(lvl, int) and 1 <= lvl <= 5 else 0)
        title = doc["displayTitle"]
        doc_title_lens.extend(struct.pack("<H", min(65535, len(title))))
        doc_rule_id_lens.extend(struct.pack("<H", len(rule_id_bytes)))
        doc_rule_id_bytes.extend(rule_id_bytes)

        headword = doc.get("headword") or ""
        alts = doc.get("alternativeForms") or ()
        jforms = doc.get("jmdictForms") or ()
        primary_meaning = doc.get("primaryMeaning") or ""
        summary = doc.get("summaryText") or ""
        examples = doc.get("exampleText") or ""

        add_tokens(doc_id, extract_exact_forms(title), FIELD_EXACT_FORM | FIELD_TITLE)
        add_tokens(doc_id, extract_exact_forms(headword), FIELD_EXACT_FORM | FIELD_HEADWORD_OR_ALT)
        for alt in alts:
            add_tokens(doc_id, extract_exact_forms(alt), FIELD_EXACT_FORM | FIELD_HEADWORD_OR_ALT)

        add_tokens(doc_id, extract_tokens(title, include_jp_unigrams=True, include_jp_bigrams=True), FIELD_TITLE)
        add_tokens(
            doc_id,
            extract_tokens(headword + " " + " ".join(alts), include_jp_unigrams=True, include_jp_bigrams=True),
            FIELD_HEADWORD_OR_ALT,
        )
        if jforms:
            joined_jforms = [re.sub(r"\s*[+＋]\s*", "", jf) for jf in jforms]
            for jf in joined_jforms:
                add_tokens(doc_id, extract_exact_forms(jf), FIELD_EXACT_FORM | FIELD_JMDICT_FORM)
            add_tokens(
                doc_id,
                extract_tokens(" ".join([*jforms, *joined_jforms]), include_jp_unigrams=True, include_jp_bigrams=True),
                FIELD_JMDICT_FORM,
            )
        if primary_meaning:
            add_tokens(
                doc_id,
                extract_tokens(primary_meaning, include_jp_unigrams=False, include_jp_bigrams=True, include_latin_bigrams=True),
                FIELD_PRIMARY_MEANING | FIELD_SUMMARY,
            )
        if summary:
            add_tokens(
                doc_id,
                extract_tokens(summary, include_jp_unigrams=False, include_jp_bigrams=True, include_latin_bigrams=True),
                FIELD_SUMMARY,
            )
        if examples:
            add_tokens(doc_id, extract_tokens(examples, include_jp_unigrams=False, include_jp_bigrams=False), FIELD_EXAMPLE)

    sorted_keys = sorted(postings.keys())
    token_key_lens = bytearray()
    token_key_bytes = bytearray()
    token_posting_counts = bytearray()
    posting_bytes = bytearray()
    total_postings = 0

    for key in sorted_keys:
        docs = sorted(postings[key].items())
        token_key_lens.append(len(key))
        token_key_bytes.extend(key)
        token_posting_counts.extend(struct.pack("<H", len(docs)))
        total_postings += len(docs)
        for did, mask in docs:
            posting_bytes.extend(struct.pack("<HB", did, mask))

    payload = (
        struct.pack(
            "<IIIII",
            len(documents),
            len(sorted_keys),
            total_postings,
            len(doc_rule_id_bytes),
            len(token_key_bytes),
        )
        + bytes(doc_jlpt)
        + bytes(doc_title_lens)
        + bytes(doc_rule_id_lens)
        + bytes(doc_rule_id_bytes)
        + bytes(token_key_lens)
        + bytes(token_key_bytes)
        + bytes(token_posting_counts)
        + bytes(posting_bytes)
    )

    checksum = fnv1a_64(payload)
    if compress:
        comp = zlib.compressobj(level=9, method=zlib.DEFLATED, wbits=-15)
        encoded_payload = comp.compress(payload) + comp.flush()
        flags = FLAG_DEFLATE
    else:
        encoded_payload = payload
        flags = 0

    blob = MAGIC + struct.pack("<IIQ", flags, len(payload), checksum) + encoded_payload
    stats = {
        "documentCount": len(documents),
        "tokenCount": len(sorted_keys),
        "postingCount": total_postings,
        "rawBytes": len(payload),
        "encodedBytes": len(blob),
        "compressed": compress,
    }
    return blob, stats


def build_binary_jmdict_matcher(
    mappings: list[dict],
    *,
    compress: bool = True,
) -> tuple[bytes, dict]:
    """Encode JMdict single/combo mappings into a compact binary blob (MBGJMD01).

    Each input mapping dict has keys:
      ruleID: str, ruleVersion: int, mappingIndex: int, ids: list[int], form: str | None

    Header (24 bytes):
      magic: 8B ("MBGJMD01")
      flags: uint32 (bit 0 = raw RFC 1951 deflate)
      raw_len: uint32
      checksum: uint64 (FNV-1a 64-bit over uncompressed payload)

    Uncompressed payload:
      mappingCount: uint32
      uniqueRuleCount: uint32
      uniqueFormCount: uint32
      ruleTable: uniqueRuleCount × (ruleVersion: uint16, idLen: uint16, utf8 bytes)
      formTable: uniqueFormCount × (formLen: uint16, utf8 bytes)
      records: mappingCount × (ruleIdx: uint16, mappingIndex: uint8, idCount: uint8,
                               formIdxPlusOne: uint16, ids: idCount × uint32)
    """
    ordered = sorted(
        (m for m in mappings if m.get("ids")),
        key=lambda m: (m["ruleID"], int(m["mappingIndex"])),
    )
    rule_to_idx: dict[tuple[str, int], int] = {}
    rule_table = bytearray()
    form_to_idx: dict[str, int] = {}
    form_table = bytearray()
    record_bytes = bytearray()

    for m in ordered:
        rule_id = str(m["ruleID"])
        rule_version = int(m["ruleVersion"])
        mapping_index = int(m["mappingIndex"])
        ids = [int(x) for x in m["ids"]]
        if not (1 <= len(ids) <= 6):
            raise ValueError(f"MBGJMD01 mapping id count must be 1..6 for {rule_id}: got {len(ids)}")
        if not (0 <= mapping_index <= 255):
            raise ValueError(f"MBGJMD01 mappingIndex out of uint8 range for {rule_id}: {mapping_index}")

        rule_key = (rule_id, rule_version)
        rule_idx = rule_to_idx.get(rule_key)
        if rule_idx is None:
            rule_idx = len(rule_to_idx)
            if rule_idx > 65535:
                raise ValueError("MBGJMD01 supports at most 65535 unique rules")
            rule_to_idx[rule_key] = rule_idx
            rid_bytes = rule_id.encode("utf-8")
            if len(rid_bytes) > 65535 or not (0 <= rule_version <= 65535):
                raise ValueError(f"MBGJMD01 rule metadata overflow for {rule_id}")
            rule_table.extend(struct.pack("<HH", rule_version, len(rid_bytes)))
            rule_table.extend(rid_bytes)

        form = m.get("form")
        if isinstance(form, str) and form:
            form_idx = form_to_idx.get(form)
            if form_idx is None:
                form_idx = len(form_to_idx) + 1
                if form_idx > 65535:
                    raise ValueError("MBGJMD01 supports at most 65535 unique forms")
                form_to_idx[form] = form_idx
                fbytes = form.encode("utf-8")
                if len(fbytes) > 65535:
                    raise ValueError(f"MBGJMD01 form byte length overflow for {rule_id}")
                form_table.extend(struct.pack("<H", len(fbytes)))
                form_table.extend(fbytes)
        else:
            form_idx = 0

        record_bytes.extend(struct.pack("<HBBH", rule_idx, mapping_index, len(ids), form_idx))
        for jid in ids:
            if not (1 <= jid <= 0x7FFFFFFF):
                raise ValueError(f"MBGJMD01 JMdict ID out of range for {rule_id}: {jid}")
            record_bytes.extend(struct.pack("<I", jid))

    payload = (
        struct.pack("<III", len(ordered), len(rule_to_idx), len(form_to_idx))
        + bytes(rule_table)
        + bytes(form_table)
        + bytes(record_bytes)
    )
    checksum = fnv1a_64(payload)
    if compress:
        comp = zlib.compressobj(level=9, method=zlib.DEFLATED, wbits=-15)
        encoded_payload = comp.compress(payload) + comp.flush()
        flags = FLAG_DEFLATE
    else:
        encoded_payload = payload
        flags = 0
    blob = JMDICT_MATCHER_MAGIC + struct.pack("<IIQ", flags, len(payload), checksum) + encoded_payload
    stats = {
        "mappingCount": len(ordered),
        "uniqueRuleCount": len(rule_to_idx),
        "uniqueFormCount": len(form_to_idx),
        "rawBytes": len(payload),
        "encodedBytes": len(blob),
        "compressed": compress,
    }
    return blob, stats
