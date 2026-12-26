"""Build two separately credited examples for lessons with no Sentence DB selection."""
import hashlib
import json

from build_source_catalog import source_header
from content import ROOT
import genji_example
from local_translation import AI_PREFIX
from pinned_takoboto import open_pinned_takoboto, takoboto_source


GENJI = "grammar.ja.source.takoboto.1345"
JGRAM = "grammar.ja.source.takoboto.1598"
REVIEW = ROOT / "references/source-examples.json"


def digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def example_digest(item):
    return digest(json.dumps(item, sort_keys=True, separators=(",", ":"), ensure_ascii=False))


def jgram_example(db, source):
    """Keep the original translation and its unspecified method under the archive license."""
    rows = db.execute(
        """SELECT e.source_url, x.japanese, x.credits_raw, t.body_text, t.language, t.position
           FROM entries e JOIN examples x ON x.entry_id = e.id
           JOIN translations t ON t.entry_id = x.entry_id AND t.example_id = x.source_id
           WHERE e.id = 1598 AND x.source_id = 6159 AND x.position = 0"""
    ).fetchall()
    if len(rows) != 1:
        raise ValueError("Expected one JGram 6159 pair")
    page, japanese, credit, english, language, position = rows[0]
    if (page != "https://takoboto.jp/bunpo/1598/" or credit != "julz" or language != "en" or position != 0
            or digest(japanese) != "b0d3d2aad92a50a0a1a1247c15ba3f4dd1f9cfda4c273832bb2c608dce05e363"
            or digest(english) != "20abebf4c46402887beb72a23eaaa066acfabf41ffb3e8efdfd8299fdc5988e9"):
        raise ValueError("JGram 6159 wording or credit changed")
    url = page + "#editable_Phrase_6159"
    release = source["release"]

    def citation(lang, text):
        return {"language": lang, "sentenceID": "6159", "url": url,
                "publishedText": text, "publishedTextSHA256": digest(text)}

    return {
        "sentence": japanese, "sourceUrl": url,
        "translations": {"en": english}, "translationOrigin": "source-unknown",
        "provenance": {
            "provider": source["name"], "original": citation("ja", japanese),
            "translation": citation("en", english), "credits": credit,
            "license": {"id": source["licenseID"], "url": source["licenseURL"]},
            "attribution": f"{credit}, JGram example 6159. " + source["attribution"],
            "attributionURL": source["attributionURL"],
            "modifications": "Selected the published Japanese and English plain text. The archive removed HTML.",
            "archive": {"entryID": 1598, "exampleID": 6159, "examplePosition": 0,
                        "translationPosition": position, "release": release["tag"],
                        "repository": release["repository"], "commit": release["commit"],
                        "sha256": release["assets"]["grammar.sqlite"]},
        },
    }


def genji_translation(item):
    item["translations"] = {"en": AI_PREFIX + "Even as I say this, I feel that I myself am unlikely to live on."}
    item["translationOrigin"] = "ai"
    item["provenance"]["modifications"] += (
        " The public domain mark applies to the printed Japanese. Manabi added the AI English translation.")
    return item


def validate(rows, placements):
    """Recheck the complete record, rule version and example link at import time."""
    pins = json.loads(REVIEW.read_bytes())
    if not isinstance(placements, dict) or placements.keys() != pins.keys() or set(pins) != {GENJI, JGRAM}:
        raise ValueError("Incomplete or unexpected supplemental source examples")
    by_id = {data["ruleID"]: data for *_, data in rows}
    for key, pin in pins.items():
        row, placement = by_id.get(key), placements[key]
        if (not row or row.get("exampleSentences") or row["ruleVersion"] != pin["ruleVersion"]
                or not isinstance(placement, dict) or set(placement) != {"ruleVersion", "example"}
                or type(placement["ruleVersion"]) is not int or placement["ruleVersion"] != row["ruleVersion"]
                or example_digest(placement["example"]) != pin["sha256"]):
            raise ValueError(f"Stale or changed supplemental source example for {key}")
        guides = row["info"]["en"]["Guides"]
        if not any(g.get("exampleLink") and g["url"] == placement["example"]["sourceUrl"] for g in guides):
            raise ValueError(f"Missing supplemental source example guide for {key}")
    if {k for k, row in by_id.items() if not row.get("exampleSentences")} != pins.keys():
        raise ValueError("Review the lessons lacking Sentence DB examples")


def build(rows, registry, takoboto, cache, offline):
    genji = genji_translation(genji_example.select(cache, offline))
    source = takoboto_source(registry)
    with open_pinned_takoboto(takoboto, source["release"]["assets"]["grammar.sqlite"]) as db:
        pair = jgram_example(db, source_header(db, source))
    placements = {GENJI: {"ruleVersion": 3, "example": genji}, JGRAM: {"ruleVersion": 10, "example": pair}}
    validate(rows, placements)
    return placements
