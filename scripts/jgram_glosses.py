"""Project reviewed mentions from the Japanese meaning notes in pinned JGram entries."""
import hashlib
import json
import re

from build_jgram_history import damaged


REVIEW_SHA256 = "6aaf9edc5f08fdbc6cec4ef37dc4dc7c59887e137f5625d1c7cef193d9044735"
NOTICE = (" Included selected whole Japanese meaning notes and entry credits. Manabi linked "
          "reviewed spans to source senses. Mentions do not assert equivalence.")


def load_review(root, registry):
    raw = (root / "references/jgram-gloss-mentions.json").read_bytes()
    if hashlib.sha256(raw).hexdigest() != REVIEW_SHA256:
        raise ValueError("JGram gloss review SHA-256 mismatch")
    review = json.loads(raw)
    source = next(s for s in registry["sources"] if s["id"] == "takoboto")
    if (review["schemaVersion"] != 1 or review["sourceID"] != source["id"]
            or source["licenseID"] != "CC-BY-SA-2.0"
            or review["archiveSHA256"] != source["release"]["assets"]["grammar.sqlite"]):
        raise ValueError("JGram gloss review release mismatch")
    refs = {ref["id"]: ref["sourceID"] for ref in registry["references"]}
    for origin, pin in review["notes"].items():
        if (refs.get(origin) != "takoboto" or not pin["mentions"]
                or not re.fullmatch("[a-f0-9]{64}", pin["sha256"])
                or type(pin["notePosition"]) is not int or pin["notePosition"] < 0):
            raise ValueError(f"Invalid JGram gloss origin: {origin}")
        end = 0
        for term in pin["mentions"]:
            start, length, target = term["start"], term["length"], term["target"]
            if (type(start) is not int or type(length) is not int or start < end or length < 1
                    or target == origin or refs.get(target) not in ("takoboto", "ninjal")):
                raise ValueError(f"Invalid JGram gloss mention: {origin}")
            end = start + length
    return review


def glosses(catalog, review):
    """Keep one complete note per origin. Spans count Unicode code points."""
    by_id = {entry["referenceID"]: entry for entry in catalog["entries"]}
    for origin, pin in review["notes"].items():
        entry = by_id.get(origin)
        if not entry:
            raise ValueError(f"Missing JGram gloss origin: {origin}")
        notes = [n for n in entry["meaningNotes"] if n["position"] == pin["notePosition"]]
        credits = entry["credits"]
        if (len(notes) != 1 or notes[0]["language"] != "ja"
                or not credits or not credits.strip() or damaged(credits)):
            raise ValueError(f"Invalid JGram gloss or entry credit: {origin}")
        text = notes[0]["text"]
        if (not text or damaged(text) or "<" in text
                or hashlib.sha256(text.encode()).hexdigest() != pin["sha256"]):
            raise ValueError(f"Changed JGram gloss: {origin}")
        terms = []
        for term in pin["mentions"]:
            start, length = term["start"], term["length"]
            label = text[start:start + length]
            if len(label) != length or not label.strip():
                raise ValueError(f"Invalid JGram gloss range: {origin}")
            terms.append((start, label, term["target"]))
        citation = {**notes[0], "entryCredits": credits, "sha256": pin["sha256"],
                    "reviewedAt": review["reviewedAt"]}
        yield origin, citation, terms
