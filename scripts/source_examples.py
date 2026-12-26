"""Build credited publisher examples for missing or variant-only corpus coverage."""
import hashlib
import json

from build_source_catalog import source_header
from content import ROOT
import genji_example
import headword_examples as headwords
from local_translation import AI_PREFIX
from pinned_takoboto import open_pinned_takoboto, takoboto_source


GENJI = "grammar.ja.source.takoboto.1345"
JGRAM = "grammar.ja.source.takoboto.1598"
REVIEW = ROOT / "references/source-examples.json"
GAP_FILLS = {GENJI, JGRAM}
# Entry ID -> (example ID, position in the archive, contributor line).
JGRAM_PAIRS = {
    1167: (3003, 3, "dc, bamboo4"),
    1226: (5472, 0, "ogtob"),
    1267: (897, 1, "Amatuka"),
    1598: (6159, 0, "julz"),
    1792: (8734, 0, "masakitenchi"),
}
JGRAM_BUNDLE = {GENJI, *(f"grammar.ja.source.takoboto.{entry}" for entry in JGRAM_PAIRS)}
REVIEWED = JGRAM_BUNDLE | {headwords.NINJAL, headwords.AOZORA}


def digest(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def example_digest(item):
    return digest(json.dumps(item, sort_keys=True, separators=(",", ":"), ensure_ascii=False))


def jgram_example(db, source, entry):
    """Keep the original translation and its unspecified method under the archive license."""
    example_id, example_position, contributor = JGRAM_PAIRS[entry]
    rows = db.execute(
        """SELECT e.source_url, x.japanese, x.credits_raw, t.body_text, t.language, t.position
           FROM entries e JOIN examples x ON x.entry_id = e.id
           JOIN translations t ON t.entry_id = x.entry_id AND t.example_id = x.source_id
           WHERE e.id = ? AND x.source_id = ? AND x.position = ? AND t.language = 'en'""",
        (entry, example_id, example_position),
    ).fetchall()
    if len(rows) != 1:
        raise ValueError(f"Expected one JGram {example_id} pair")
    page, japanese, credit, english, language, position = rows[0]
    if (page != f"https://takoboto.jp/bunpo/{entry}/" or credit != contributor or position != 0
            or not japanese.strip() or not english.strip() or english.startswith(AI_PREFIX)):
        raise ValueError(f"JGram {example_id} wording or credit changed")
    url = page + f"#editable_Phrase_{example_id}"
    release = source["release"]

    def citation(lang, text):
        return {"language": lang, "sentenceID": str(example_id), "url": url,
                "publishedText": text, "publishedTextSHA256": digest(text)}

    return {
        "sentence": japanese, "sourceUrl": url,
        "translations": {"en": english}, "translationOrigin": "source-unknown",
        "provenance": {
            "provider": source["name"], "original": citation("ja", japanese),
            "translation": citation(language, english), "credits": credit,
            "license": {"id": source["licenseID"], "url": source["licenseURL"]},
            "attribution": f"{credit}, JGram example {example_id}. " + source["attribution"],
            "attributionURL": source["attributionURL"],
            "modifications": "Selected the published Japanese and English plain text. The archive removed HTML.",
            "archive": {"entryID": entry, "exampleID": example_id, "examplePosition": example_position,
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
    # Preserve complete earlier bundles. Reject partial expansions.
    if (not isinstance(placements, dict) or set(pins) != REVIEWED
            or set(placements) not in (GAP_FILLS, JGRAM_BUNDLE, REVIEWED)):
        raise ValueError("Incomplete or unexpected supplemental source examples")
    by_id = {data["ruleID"]: data for *_, data in rows}
    for key, placement in placements.items():
        row, pin = by_id.get(key), pins[key]
        if (not row or row["ruleVersion"] != pin["ruleVersion"]
                or not isinstance(placement, dict) or set(placement) != {"ruleVersion", "example"}
                or type(placement["ruleVersion"]) is not int or placement["ruleVersion"] != row["ruleVersion"]
                or example_digest(placement["example"]) != pin["sha256"]):
            raise ValueError(f"Stale or changed supplemental source example for {key}")
        examples = row.get("exampleSentences", ())
        if key not in GAP_FILLS and (not examples or any(
                not e.get("illustratedVariant") or e["sentence"] == placement["example"]["sentence"]
                for e in examples)):
            raise ValueError(f"Review changed variant coverage for {key}")
        if key == headwords.NINJAL:
            # NINJAL publishes a ZIP. Link the precise reviewed sense rather than a generic guide.
            if not any(headwords.REFERENCE in binding["references"] and binding["ruleVersion"] == row["ruleVersion"]
                       and binding["readerLanguage"] == "en" for binding in row.get("referenceBindings", ())):
                raise ValueError(f"Missing NINJAL example sense for {key}")
            continue
        guides = row["info"]["en"]["Guides"]
        # Entry 1167's focused grammar guide itself opens at the cited phrase.
        if not any(g["url"] == placement["example"]["sourceUrl"]
                   and (g.get("exampleLink") or key == "grammar.ja.source.takoboto.1167") for g in guides):
            raise ValueError(f"Missing supplemental source example guide for {key}")
    if {k for k, row in by_id.items() if not row.get("exampleSentences")} != GAP_FILLS:
        raise ValueError("Review the lessons lacking Sentence DB examples")


def build(rows, registry, takoboto, cache, offline, archive, ninjal_source):
    genji = genji_translation(genji_example.select(cache, offline))
    source = takoboto_source(registry)
    pins = json.loads(REVIEW.read_bytes())
    placements = {GENJI: {"ruleVersion": pins[GENJI]["ruleVersion"], "example": genji}}
    with open_pinned_takoboto(takoboto, source["release"]["assets"]["grammar.sqlite"]) as db:
        header = source_header(db, source)
        for entry in JGRAM_PAIRS:
            key = f"grammar.ja.source.takoboto.{entry}"
            placements[key] = {"ruleVersion": pins[key]["ruleVersion"], "example": jgram_example(db, header, entry)}
    for key, item in (
        (headwords.NINJAL, headwords.ninjal_example(archive, ninjal_source)),
        (headwords.AOZORA, headwords.aozora_example(cache, offline)),
    ):
        placements[key] = {"ruleVersion": pins[key]["ruleVersion"], "example": item}
    validate(rows, placements)
    return placements
