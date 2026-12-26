"""Reconstruct selected Storybooks Japan pairs from Sentence DB and both publisher editions."""
import argparse
from functools import cache
import hashlib
from html import unescape
import json
from pathlib import Path
import re
from urllib.request import urlopen

import yaml

from schema_contract import ROOT
from sentence_shards import document_lines, verified_bytes

PROVIDER = "Storybooks Japan"
PROJECT = "https://github.com/global-asp/storybooks-japan"
SITE = "https://global-asp.github.io/storybooks-japan/stories"
PIN = "24c9301e66fd2d879c2c7a32b7b34c2d0fb333e784737a51357a859c8ed382ab"
NOTICE = ("Manabi selected a Japanese Sentence DB occurrence and the corresponding English passage "
          "in the same story block. English layout whitespace was collapsed. No images or audio included.")


@cache
def catalog():
    return json.loads(verified_bytes(ROOT, "references/storybooks-selection.json", PIN))


def sha(text):
    return hashlib.sha256(text.encode()).hexdigest()


def digest(example):
    return sha(json.dumps(example, ensure_ascii=False, sort_keys=True, separators=(",", ":")))


def validate(example, target, context):
    native = example["provenance"]["sentenceDB"]["nativeID"]
    expected = [s["exampleSHA256"] for s in catalog()["selections"].values() if s["nativeID"] == native]
    if target != "ja" or expected != [digest(example)]:
        raise ValueError(f"{context}: Storybooks Japan selection, text or credit mismatch")


def english_page(root, pick, fetch):
    story = pick["story"]
    member = f"paired/{story}.html"
    path = root / member
    if fetch and not path.exists():
        if path.resolve() != path:
            raise ValueError(f"{story}: unexpected cache target")
        url = (f"https://raw.githubusercontent.com/global-asp/storybooks-japan/"
               f"{catalog()['revision']}/stories/en/{story}/index.html")
        with urlopen(url, timeout=30) as response:
            raw = response.read(256 * 1024)
        if hashlib.sha256(raw).hexdigest() != pick["englishPageSHA256"]:
            raise ValueError(f"{story}: English page SHA-256 mismatch")
        path.parent.mkdir(exist_ok=True)
        with path.open("xb") as output:
            output.write(raw)
    return verified_bytes(root, member, pick["englishPageSHA256"]).decode()


def columns(html, block):
    marker = f'<div id="{block}" class="columns">'
    if html.count(marker) != 1:
        raise ValueError(f"{block}: missing or duplicate story block")
    # Only the two text columns of this page, never its title, navigation or neighbouring pages.
    part = html.split(marker)[1].split('<div id="', 1)[0].split('class="btn-group', 1)[0]
    fields = re.findall(r' (def|l1)"><h3>([^<]+)</h3>', part)
    if [key for key, _ in fields] != ["def", "l1"] or part.count("<h3>") != 2:
        raise ValueError(f"{block}: ambiguous story columns")
    return tuple(unescape(text).strip() for _, text in fields)


def credits(pick, doc, ja, en):
    credit = doc["attribution"]["text"]
    author, translator = credit.split(" — ", 1)[1].split(" (Japanese translation)", 1)[0].split(" (text); ")
    for html, language in ((ja, "ja"), (en, "en")):
        colophon = html.partition('id="colophon"')[2]
        if (f'href="{pick["originalWork"]}"' not in colophon or pick["originalWork"] not in credit
                or f'rel="license" href="{doc["license"]["url"]}deed.ja"' not in colophon
                or f'作者:</span> {author}</h5>' not in colophon
                or (language == "ja" and f'翻訳:</span> {translator}</h5>' not in colophon)
                or (language == "en" and "翻訳:</span>" in colophon)):
            raise ValueError(f'{pick["story"]}: {language} work, grant or contributor mismatch')
    return credit


def cited_pair(root, pick, doc, shard, fetch):
    story, block, source = pick["story"], pick["block"], pick["source"]
    revision = catalog()["revision"]
    build = catalog()["builds"][source]
    version = "4.0" if source == "storybooks-japan-by4-ja" else "3.0"
    grant = {"id": f"CC-BY-{version}", "url": f"https://creativecommons.org/licenses/by/{version}/"}
    evidence = f"{PROJECT}/blob/{revision}/stories/ja/{story}/index.html"
    if (doc["source_id"] != source or doc["snapshot_id"] != build["snapshotID"] or doc["native_id"] != story
            or doc["language"] != "ja" or doc["license"] != grant or doc["url"] != f"{SITE}/ja/{story}/"
            or doc["attribution"]["url"] != doc["url"] or doc["revision"] != {"id": revision, "url": evidence}):
        raise ValueError(f"{story}: unexpected Storybooks Japan edition")
    item, = [s for s in doc["sentences"] if s["native_id"] == pick["nativeID"]]
    ja = verified_bytes(root, f"{source}/storybook-{story}.html", pick["japanesePageSHA256"]).decode()
    en = english_page(root, pick, fetch)
    credit = credits(pick, doc, ja, en)
    english, japanese = columns(en, block)
    english = " ".join(english.split())
    start, end = pick["englishRange"]
    unit = item.get("source_unit", item)
    sentence = item["text"]
    if (item["review_state"] != "unreviewed" or item["content_flags"] or item["translations"]
            or item["native_id"].split(":")[:3] != [story, "page", str(int(block[4:]) - 1)]
            or columns(ja, block) != (japanese, japanese) or unit["text"] != japanese
            or japanese[unit.get("start", 0):unit.get("end")] != sentence
            or sha(sentence) != item["text_sha256"] or sha(sentence) != pick["japaneseSHA256"]
            or not 0 <= start < end <= len(english) or sha(english[start:end]) != pick["englishSHA256"]):
        raise ValueError(f"{story}/{block}: occurrence or aligned passage mismatch")

    def citation(language, key, text):
        return {"language": language, "sentenceID": key, "url": f"{SITE}/{language}/{story}/#{block}",
                "publishedText": text, "publishedTextSHA256": sha(text)}

    original = citation("en", f"{story}:{block}:{start}:{end}", english[start:end])
    translation = citation("ja", pick["nativeID"], sentence)
    return {
        "sentence": sentence, "translations": {"en": original["publishedText"]},
        "translationOrigin": "human-original", "translationEvidence": evidence, "sourceUrl": translation["url"],
        "provenance": {
            "provider": PROVIDER, "original": original, "translation": translation,
            "translationRelation": "english-original", "license": grant,
            "attribution": credit, "modifications": NOTICE,
            "edition": {key: pick[key] for key in ("originalWork", "block", "englishRange",
                                                   "japanesePageSHA256", "englishPageSHA256")},
            "sentenceDB": {
                "sourceID": source, "snapshotID": doc["snapshot_id"], "shard": shard, "line": pick["line"],
                "occurrenceID": item["id"], "nativeID": item["native_id"], "reviewState": item["review_state"],
            },
        },
    }


def read_pairs(root, fetch=False):
    root = Path(root).resolve(strict=True)
    pairs = {}
    for source, build in catalog()["builds"].items():
        shard = f"jsonl/ja/{source}/000000.jsonl"
        lines = document_lines(root, f"{source}-build/{shard}", build)
        for rule, pick in catalog()["selections"].items():
            if pick["source"] == source:
                doc = json.loads(lines[pick["line"] - 1])
                pairs[rule] = cited_pair(root, pick, doc, shard, fetch)
    if pairs.keys() != catalog()["selections"].keys():
        raise ValueError("Unknown Storybooks Japan source")
    return pairs


def verify(rows, root):
    selected = [(data["ruleID"], item) for *_, data in rows for item in data.get("exampleSentences", ())
                if item.get("provenance", {}).get("provider") == PROVIDER]
    rules = {data["ruleID"] for *_, data in rows}
    expected = rules.intersection(catalog()["selections"])
    if not selected and not expected:
        return 0
    if len(selected) != len(expected) or set(dict(selected)) != expected:
        raise ValueError("Missing, duplicate or misplaced Storybooks Japan selection")
    pairs = read_pairs(root)
    for rule, item in selected:
        if item != pairs[rule]:
            raise ValueError(f"{rule}: Storybooks Japan pair disagrees with the pinned editions")
    return len(selected)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("root", type=Path, help="parent of the Japanese snapshots, builds and paired/ English cache")
    parser.add_argument("--fetch-english", action="store_true", help="download only missing pinned English pages")
    args = parser.parse_args()
    try:
        selected = read_pairs(args.root, args.fetch_english)
        for rule, item in selected.items():
            validate(item, "ja", rule)
    except (KeyError, ValueError, OSError) as error:
        parser.error(str(error))
    print(yaml.safe_dump(selected, allow_unicode=True, sort_keys=False, width=1000), end="")
