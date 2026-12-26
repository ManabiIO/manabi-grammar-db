"""Build the separate, credited Japanese NINJAL usage and comparison catalog."""
import argparse
from collections import defaultdict
import hashlib
import json
from io import BytesIO
from pathlib import Path
import re
import xml.etree.ElementTree as ET
from zipfile import ZipFile

from build_source_catalog import write_catalog
from content import ROOT, collect_rows, load_registry

ARCHIVE = "21db3087c49c9e05eaf50f735d5c704b971df20d206b56a079dee1f50bf3a6a9"
REVIEWS_SHA256 = "0e6110b785a31dc1d6e453e0c35de38856d9039d566e5487714023896f90586c"
DOI = "https://doi.org/10.15084/0002000610"
BASE = "https://repository.ninjal.ac.jp/record/2000610/files/"
RELATIONS = {"SimilarExpressions": "similar", "ContrastingExpression": "contrasting"}


def field(parent, tag):
    nodes = parent.findall(tag)
    if len(nodes) != 1 or len(nodes[0]):
        raise ValueError(f"Expected one plain NINJAL field: {tag}")
    value = re.sub(r"〓([^〔〓]+)〔[^〕]+〕", r"\1", nodes[0].text or "").strip()
    if "〓" in value:
        raise ValueError(f"Unresolved NINJAL reading: {tag}")
    return value


def formation_segments(reference_id, text):
    """Keep literal text and the publisher's strike spans separate for display."""
    # This pinned ようもない record supplies the formation of ようがない.
    # Preserve it in formations for review without suggesting a correction.
    if reference_id == "ninjal:9c77ce8f88e46c3d.1" and text == "Ｖ<s>ます</s/>＋ようがない":
        return None
    segments = []
    # Two records in this release end a strikethrough with </s/>.
    for i, part in enumerate(re.split(r"<s>([^<>]+)</s/?>", text)):
        if "<" in part or ">" in part:
            raise ValueError(f"Unexpected NINJAL formation markup: {reference_id}")
        if part:
            segments.append({"text": part, "strikethrough": bool(i % 2)})
    return segments


def senses(member, body):
    entry = ET.fromstring(body)
    if entry.tag != "Entry" or not entry.findall("Sense"):
        raise ValueError(f"Missing NINJAL entry: {member}")
    digest = hashlib.sha256(body).hexdigest()
    for number, sense in enumerate(entry.findall("Sense"), 1):
        usage = field(sense, "Usage")
        if not usage:
            raise ValueError(f"Empty NINJAL usage: {member}/{number}")
        reference_id = f"ninjal:{digest[:16]}.{number}"
        formations = [field(c, "ConnectionType") for c in sense.findall("Connection")]
        yield {
            "referenceID": reference_id, "member": member,
            "memberSHA256": digest, "sense": number, "contentLanguage": "ja",
            "title": field(entry, "SentencePattern"), "reading": field(entry, "Reading"),
            "generalExplanation": field(entry, "GeneralExplanation"),
            "category": field(sense, "SenceCategory"), "sourceLevel": field(sense, "Level") or None,
            "usage": usage, "usageNotes": field(sense, "UsageNotes"), "style": field(sense, "Style"),
            "commonWords": field(sense, "CommonlyUsedWordsTogether"),
            "orthography": field(sense, "Orthography"), "alternativeForm": field(sense, "AlternativeForm"),
            "formations": formations,
            "formationSegments": [formation_segments(reference_id, text) for text in formations],
            "relationships": [
                {"kind": kind, "position": i, "label": label}
                for tag, kind in RELATIONS.items()
                for i, label in enumerate(field(sense, tag).split("、")) if label
            ],
            "bindings": [],
        }


def resolve_links(entries):
    """Retain all exact label candidates, including those without a unique sense."""
    def normalize(label):
        return label.replace("～", "〜")

    index = defaultdict(list)
    for entry in entries:
        for title in {normalize(entry["title"]), normalize(entry["member"][:-4])}:
            index[title].append(entry)

    def in_category(label, category):
        return [e for e in index[normalize(label)] if category and e["category"] == category]

    for entry in entries:
        for link in entry["relationships"]:
            matches = index[normalize(link["label"])]
            link["candidateReferenceIDs"] = [e["referenceID"] for e in matches]
            link["targetReferenceID"] = None
            link["resolution"] = "ambiguous" if matches else "unmatched"
            if len(matches) == 1:
                link.update(targetReferenceID=matches[0]["referenceID"], resolution="unique-label")
            elif matches:
                # Only narrow a label when both directions uniquely identify
                # each other within the exact category supplied by NINJAL.
                category = entry["category"]
                same = in_category(link["label"], category)
                if len(same) != 1 or same[0] is entry:
                    continue
                for reverse in same[0]["relationships"]:
                    if reverse["kind"] != link["kind"]:
                        continue
                    origins = in_category(reverse["label"], category)
                    if len(origins) == 1 and origins[0] is entry:
                        link.update(targetReferenceID=same[0]["referenceID"], resolution="reciprocal-category")
                        break


def reviewed_candidates(entries, origin, link, review):
    """Check publisher evidence for one pinned comparison, never infer new links globally."""
    def norm(text):
        return text.replace("～", "〜")

    via = review["via"]
    label = norm(link["label"])
    if via in ("reciprocalSenses", "usageSenses"):
        # One label can intentionally cover several senses of the same headword.
        hits = [e for e in entries if norm(e["title"]) == label]
        if len(hits) < 2 or [e["referenceID"] for e in hits] != link["candidateReferenceIDs"]:
            return []
        if via == "reciprocalSenses":
            if not all(any(back["kind"] == link["kind"] and back["resolution"] == "unique-label"
                           and back["targetReferenceID"] == origin["referenceID"]
                           and norm(back["label"]) == norm(origin["title"])
                           for back in e["relationships"]) for e in hits):
                return []
        elif ("事実でも仮定のことでも" not in origin["usageNotes"]
              or [e["category"] for e in hits] != ["条件｜逆接仮定", "条件｜逆接確定"]):
            return []
        return hits
    if via == "group":
        # Some middle dots instead separate conjugations of a single headword.
        # Split only reviewed positions and require a unique sense for every part.
        result = []
        for part in re.split("[・　]", label):
            hits = [e for e in entries if norm(e["title"]) == part]
            if len(hits) != 1:
                return []
            result.extend(hits)
        return result if len(result) > 1 else []
    if via == "title":
        return [e for e in entries if norm(e["title"]).removeprefix("〜") == label.strip().removeprefix("〜")]
    if via == "reading":
        return [e for e in entries if norm(e["reading"]) == label]
    if via in ("formation", "reciprocalTitle"):
        # The review pins the publisher's full title for this position only.
        hits = [e for e in entries if e["title"] == review["title"]]
        if via == "formation" or "formation" in review:
            hits = [e for e in hits if review["formation"] in e["formations"]]
        if via == "reciprocalTitle":
            hits = [e for e in hits if origin["category"] and e["category"] == origin["category"] and any(
                back["kind"] == link["kind"] and back["resolution"] == "unique-label"
                and norm(back["label"]) == norm(origin["title"])
                and back["targetReferenceID"] == origin["referenceID"] for back in e["relationships"])]
        return hits if len(hits) == 1 else []
    if via == "politeForm":
        # Only publisher-identified plain/polite counterparts, never a general
        # conjugation rule. Keep the distinction between invitation and offer.
        plain = {"〜うか・〜ようか": "〜（よ）うか", "〜うか・ようか": "〜（よ）うか",
                 "〜だろう": "〜だろう"}.get(label)
        if not plain or origin["category"] != review["originCategory"]:
            return []
        hits = [e for e in entries if e["title"] == review["title"]
                and e["category"] == review["targetCategory"]
                and f"「{plain}」の丁寧" in norm(e["usage"])]
        return hits if len(hits) == 1 else []
    if via == "alternativeForm":
        # The source also cites the expanded form at another position.
        if not any(other["kind"] == link["kind"] and other["targetReferenceID"] in review["targets"]
                   for other in origin["relationships"] if other is not link):
            return []
        return [e for e in entries if label in norm(e["alternativeForm"]).split("、")]
    if via == "member" and label == "〜れる（可能）":
        # The filename lists both potential suffixes. Require the reverse
        # comparison to have independently identified this precise sense.
        candidates = [e for e in entries if norm(e["member"]) == "〜れる・〜られる（可能）.xml"]
        if any(e["referenceID"] in review["targets"] and any(
                back["kind"] == link["kind"] and back["targetReferenceID"] == origin["referenceID"]
                for back in e["relationships"]) for e in candidates):
            return candidates
    return []


def apply_reviews(entries, reviews):
    """Apply only reviewed, source-declared comparisons to existing label candidates."""
    if reviews["sourceID"] != "ninjal" or reviews["archiveSHA256"] != ARCHIVE:
        raise ValueError("Wrong NINJAL comparison release")
    remaining = set(reviews["targets"])
    for entry in entries:
        for link in entry["relationships"]:
            key = f"{entry['referenceID']}/{link['kind']}/{link['position']}"
            if key not in reviews["targets"]:
                continue
            target = reviews["targets"][key]
            if (key not in remaining or link["resolution"] != "ambiguous"
                    or target not in link["candidateReferenceIDs"] or target == entry["referenceID"]):
                raise ValueError(f"Unsupported NINJAL comparison review: {key}")
            remaining.remove(key)
            link.update(targetReferenceID=target, resolution="reviewed-sense", reviewedAt=reviews["reviewedAt"])
    if remaining:
        raise ValueError(f"Stale NINJAL comparison reviews: {sorted(remaining)}")

    # Apply these after exact sense reviews, which can supply independent evidence.
    forms = reviews.get("forms", {})
    remaining = set(forms)
    for entry in entries:
        for link in entry["relationships"]:
            key = f"{entry['referenceID']}/{link['kind']}/{link['position']}"
            if key not in forms:
                continue
            review = forms[key]
            targets = review["targets"]
            senses = review["via"] in ("reciprocalSenses", "usageSenses")
            expected = "ambiguous" if senses else "unmatched"
            group = senses or review["via"] == "group"
            candidates = [e["referenceID"] for e in reviewed_candidates(entries, entry, link, review)]
            supported = targets == candidates if group else len(targets) == 1 and targets[0] in candidates
            if (key not in remaining or link["resolution"] != expected or link["label"] != review["label"]
                    or not candidates or len(set(targets)) != len(targets) or entry["referenceID"] in targets
                    or not supported):
                raise ValueError(f"Unsupported NINJAL form review: {key}")
            remaining.remove(key)
            link.update(candidateReferenceIDs=candidates, reviewedAt=review.get("reviewedAt", reviews["reviewedAt"]),
                        reviewedVia=review["via"])
            if group:
                link.update(resolution="reviewed-group", targetReferenceIDs=targets)
            else:
                link.update(resolution="reviewed-form", targetReferenceID=targets[0])
    if remaining:
        raise ValueError(f"Stale NINJAL form reviews: {sorted(remaining)}")


def bind(entries, registry, rows):
    by_id = {e["referenceID"]: e for e in entries}
    if len(by_id) != len(entries):
        raise ValueError("Duplicate NINJAL sense")
    refs = {r["id"]: r for r in registry["references"] if r["sourceID"] == "ninjal"}
    used = set()
    for language, _, _, data in rows:
        for binding in data.get("referenceBindings", []):
            for key in binding["references"]:
                if key not in refs:
                    continue
                ref, entry = refs[key], by_id.get(key)
                if (not entry or language != "ja" or binding["readerLanguage"] != "en"
                        or any(ref[k] != entry[k] for k in ("title", "member", "memberSHA256", "sense"))):
                    raise ValueError(f"NINJAL sense identity mismatch: {key}")
                entry["bindings"].append({"ruleID": data["ruleID"], "ruleVersion": data["ruleVersion"],
                                          "reviewedAt": ref["reviewedAt"]})
                used.add(key)
    if not used or used != refs.keys():
        raise ValueError("Every selected NINJAL sense must have a current rule binding")


def build_catalog(path, root=ROOT):
    registry = load_registry(root / "references/registry.json")
    source = next((s for s in registry["sources"] if s["id"] == "ninjal"), None)
    if not source or source["licenseID"] != "CC-BY-4.0" or source["archiveSHA256"] != ARCHIVE:
        raise ValueError("Expected the pinned NINJAL release under CC BY 4.0")
    with path.open("rb") as file:
        raw = file.read(2 * 1024 * 1024 + 1)
    if hashlib.sha256(raw).hexdigest() != ARCHIVE:
        raise ValueError("NINJAL ZIP SHA-256 mismatch")
    with ZipFile(BytesIO(raw)) as archive:
        entries = [e for name in archive.namelist() for e in senses(name, archive.read(name))]
    resolve_links(entries)
    reviews = (root / "references/ninjal-comparisons.json").read_bytes()
    if hashlib.sha256(reviews).hexdigest() != REVIEWS_SHA256:
        raise ValueError("NINJAL comparison review SHA-256 mismatch")
    apply_reviews(entries, json.loads(reviews))
    bind(entries, registry, collect_rows(root, registry=registry))
    return {"schemaVersion": 1, "source": {
        **source, "sourceURL": DOI, "attributionURL": BASE + "readme.txt",
        "archiveURL": BASE + "nihongo_bunkei_database20260126.zip",
    }, "entries": entries}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--output", type=Path, required=True, help="new JSON output path")
    args = parser.parse_args()
    try:
        write_catalog(args.output, build_catalog(args.archive))
    except (OSError, ValueError, ET.ParseError) as error:
        parser.error(str(error))


if __name__ == "__main__":
    main()
