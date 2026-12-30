"""Project reviewed Japanese references from pinned sources, outside compiled rules."""
import argparse
import gzip
import hashlib
import json
import xml.etree.ElementTree as ET
from pathlib import Path
from urllib.parse import parse_qsl, urlsplit

from build_jlse_catalog import SITE, read_answer
from build_ninjal_catalog import build_catalog
from build_source_catalog import write_catalog
from build_wiktionary_catalog import catalog_entry, read_revision
from content import ROOT, load_registry
from talpco_examples import read_pairs


def validate(rows):
    trusted = json.loads((ROOT / "references/trusted-sources.json").read_text(encoding="utf-8"))["hosts"]
    ids, used = set(), set()
    for row in rows:
        key, refs = row["id"], row["references"]
        if (type(key) is not int or key < 1000 or key in ids or not refs or used.intersection(refs)
                or len(set(refs)) != len(refs)):
            raise ValueError(f"Invalid or duplicate reference selection: {key}")
        if row.keys() - {"id", "headword", "guides", "references", "relatedRule", "searchForms", "useMemberTitle",
                         "slice", "includeUsageNotes", "talpco"}:
            raise ValueError(f"Unexpected selection fields: {key}")
        if "includeUsageNotes" in row and (row["includeUsageNotes"] is not True
                                            or not all(ref.startswith("ninjal:") for ref in refs)):
            raise ValueError(f"Invalid NINJAL note selection: {key}")
        if "talpco" in row:
            choices = row["talpco"]
            if not isinstance(choices, list) or not choices:
                raise ValueError(f"Empty TALPCo selection: {key}")
            selected = set()
            for choice in choices:
                if (not isinstance(choice, dict) or choice.keys() != {"sentenceID", "marker"}
                        or not isinstance(choice["sentenceID"], str) or not choice["sentenceID"].isdecimal()
                        or choice["sentenceID"] in selected or not isinstance(choice["marker"], str)
                        or not choice["marker"].strip()):
                    raise ValueError(f"Invalid TALPCo selection: {key}")
                selected.add(choice["sentenceID"])
        ids.add(key)
        used.update(refs)
        if not row["guides"]:
            raise ValueError(f"Missing external guide: {key}")
        for guide in row["guides"]:
            url = urlsplit(guide["url"])
            host = trusted.get(url.hostname, {})
            if (host.get("humanMade") is not True or host.get("tier") not in {
                    "academic_institutional", "reference_lexicon", "human_authored_guide", "community_qa"}):
                raise ValueError(f"Unreviewed guide host: {key}")
            if url.fragment.startswith(":"):
                targets = parse_qsl(url.fragment.removeprefix(":~:"), keep_blank_values=True)
                if (not url.fragment.startswith(":~:text=") or not targets
                        or any(k != "text" or not v.strip() for k, v in targets)):
                    raise ValueError(f"Invalid guide text fragment: {key}")
            if (url.scheme != "https" or not url.hostname or url.username is not None
                    or guide.keys() != {"name", "url"} or url.path in ("", "/") or not guide["name"].strip()):
                raise ValueError(f"Invalid external guide: {key}")


def project(catalog, rows):
    source = catalog["source"]
    entries = {e["referenceID"]: e for e in catalog["entries"]}
    results = []
    for row in rows:
        selected = [entries[key] for key in row["references"]]
        first = selected[0]
        if any(not e["usage"].strip() for e in selected):
            raise ValueError("Missing published usage")
        title = first["title"]
        change = "Selected usage text from the XML and removed reading annotations."
        if row.get("useMemberTitle"):
            if first["referenceID"] != "ninjal:32620d8dde478f21.1":
                raise ValueError("Unreviewed member title")
            title = Path(first["member"]).stem
            change += " Used the XML filename for the headword."
        if row.get("headword"):
            if first["referenceID"] != "ninjal:ddfdad4e5e676d2b.2":
                raise ValueError("Unreviewed alternate headword")
            title = row["headword"]
            change += " Indexed the paired form separately."
        citations = [f"{e['member']} · 用法 {e['sense']}" for e in selected]
        # A sound variant can repeat the complete preceding sense before
        # its own note. Keep the longer source text and cite both members.
        usages = []
        for entry in selected:
            usage = entry["usage"]
            if usages and usage.startswith(usages[-1] + "\n"):
                usages[-1] = usage
            else:
                usages.append(usage)
        if len(usages) != len(selected):
            change += " Omitted a repeated usage paragraph shared by the variants."
        if row.get("includeUsageNotes"):
            # Keep each note next to its sense. Two written variants may
            # share one note as well as the opening usage paragraph.
            notes = [entry["usageNotes"] for entry in selected]
            if not any(note.strip() for note in notes):
                raise ValueError(f"Missing selected usage notes: {row['id']}")
            if len(usages) != len(notes):
                if len(usages) != 1 or len(set(notes)) != 1:
                    raise ValueError("Cannot merge differing notes for variants")
                notes = notes[:1]
            usages = [usage + ("\n" + note if note else "") for usage, note in zip(usages, notes, strict=True)]
            change += " Included the published usage notes."
        credit = dict(source="NINJAL", license="CC BY 4.0", licenseURL=source["licenseURL"],
                      sourceURL=source["sourceURL"], attributionURL=source["attributionURL"],
                      modifications=change, notice="\n".join([source["attribution"], *citations]))
        results.append(dict(grammarID=row["id"], headword=title, references=row["references"],
                            searchForms=list(dict.fromkeys(e["title"] for e in selected
                                                          if e["title"] != title and e != first)),
                            summary="\n\n".join(usages),
                            summaryAttribution=credit, guides=row["guides"],
                            relatedRule=row.get("relatedRule"), entries=[], rules=[]))
    return results


def project_wiktionary(registry, rows, cache, offline):
    sources = {s["id"]: s for s in registry["sources"]}
    references = {r["id"]: r for r in registry["references"]}
    if registry["bindings"] or set(references) != {key for row in rows for key in row["references"]}:
        raise ValueError("Stale supplemental Wiktionary reference")
    results = []
    for row in rows:
        refs = [references[key] for key in row["references"]]
        source = sources[refs[0]["sourceID"]]
        if source["licenseID"] != "CC-BY-SA-4.0":
            raise ValueError("Unexpected Wiktionary license")
        senses = [catalog_entry(ref, read_revision(ref, cache, offline)) for ref in refs]
        first = senses[0]
        if any(s["sourceURL"] != first["sourceURL"] or not s["excerpt"].strip() for s in senses):
            raise ValueError("Each point must credit a single published revision")
        credit = dict(source=source["name"], credit=source["name"] + " contributors",
                      license="CC BY-SA 4.0", licenseURL=source["licenseURL"],
                      sourceURL=first["sourceURL"], attributionURL=first["historyURL"],
                      notice=source["attribution"], modifications=source["modifications"])
        results.append(dict(grammarID=row["id"], headword=row["headword"],
                            references=row["references"], searchForms=row["searchForms"],
                            summary="\n\n".join(s["excerpt"] for s in senses),
                            summaryAttribution=credit, guides=row["guides"], entries=[], rules=[]))
    return results


JMDICT_SHA256 = "65f686bf82c1345c2f39a13100a861e44f4a843648437e6035bc2b6b73134ce4"


def project_jmdict(path, rows):
    targets = {}
    for row in rows:
        key, = row["references"]
        entry, sense = key.removeprefix("jmdict:").split(".")
        if not key.startswith("jmdict:") or int(sense) < 1 or int(sense) in targets.get(entry, {}):
            raise ValueError("Invalid JMdict selection")
        targets.setdefault(entry, {})[int(sense)] = row
    results = []
    with path.open("rb") as raw:
        if hashlib.file_digest(raw, "sha256").hexdigest() != JMDICT_SHA256:
            raise ValueError("Expected JMdict_e 2026-12-25 archive")
        raw.seek(0)
        with gzip.GzipFile(fileobj=raw) as stream:
            for _, node in ET.iterparse(stream):
                if node.tag != "entry":
                    continue
                entry = node.findtext("ent_seq")
                if entry in targets:
                    senses = node.findall("sense")
                    for position, row in targets.pop(entry).items():
                        if position > len(senses):
                            raise ValueError(f"Missing JMdict sense {entry}.{position}")
                        sense = senses[position - 1]
                        glosses = [g.text for g in sense.findall("gloss")
                                   if g.get("{http://www.w3.org/XML/1998/namespace}lang", "eng") == "eng"]
                        if not glosses or not all(glosses):
                            raise ValueError(f"Missing English glosses for {entry}")
                        credit = dict(
                            source="JMdict / EDRDG", credit="The Electronic Dictionary Research and Development Group",
                            license="CC BY-SA 4.0", licenseURL="https://creativecommons.org/licenses/by-sa/4.0/",
                            sourceURL="https://www.edrdg.org/wiki/index.php/JMdict-EDICT_Dictionary_Project",
                            attributionURL="https://www.edrdg.org/edrdg/licence.html",
                            notice=f"JMdict, Electronic Dictionary Research and Development Group. 2026-12-25, entry {entry}, sense {position}.",
                            modifications="Selected published English glosses and joined them with punctuation.")
                        results.append(dict(grammarID=row["id"], headword=row["headword"],
                                            references=row["references"], summary="; ".join(glosses),
                                            summaryAttribution=credit, guides=row["guides"], entries=[], rules=[]))
                node.clear()
    if targets:
        raise ValueError(f"Missing JMdict entries: {sorted(targets)}")
    return sorted(results, key=lambda record: record["grammarID"])


def project_answers(registry, rows, cache, offline):
    source, = registry["sources"]
    refs = {ref["id"]: ref for ref in registry["references"]}
    if (source["id"] != "jlse" or source["licenseID"] != "CC-BY-SA-4.0"
            or registry["bindings"] or refs.keys() != {key for row in rows for key in row["references"]}):
        raise ValueError("Invalid supplemental answer registry")
    results = []
    for row in rows:
        key, = row["references"]
        ref = refs[key]
        passage = read_answer(ref, cache, offline)
        if "slice" in row:
            start, end = row["slice"]
            if not 0 <= start < end <= len(passage):
                raise ValueError(f"Invalid answer selection: {key}")
            passage = passage[start:end]
        answer = ref["answerID"]
        credit = dict(source=source["name"], credit=ref["author"], license="CC BY-SA 4.0",
                      licenseURL=source["licenseURL"], sourceURL=f"{SITE}/a/{answer}",
                      attributionURL=f"{SITE}/users/{ref['authorID']}",
                      evidenceURL=f"{SITE}/revisions/{answer}/{ref['revisionNumber']}",
                      notice=source["attribution"],
                      modifications="Selected a passage from a pinned revision and rendered HTML as plain text.")
        results.append(dict(grammarID=row["id"], headword=row["headword"], references=[key],
                            summary=passage, summaryAttribution=credit, guides=row["guides"],
                            entries=[], rules=[]))
    return results


def talpco_example(choice, pairs):
    key, marker = choice["sentenceID"], choice["marker"]
    pair = pairs.get(key)
    if not pair:
        raise ValueError(f"Unknown TALPCo sentence: {key}")
    ja = pair["sentence"]
    if marker not in ja or ja.find(marker) != ja.rfind(marker):
        raise ValueError(f"Missing or ambiguous TALPCo marker for {key}")
    start = len(ja.partition(marker)[0].encode("utf-8"))
    p = pair["provenance"]
    credit = dict(source=p["provider"], license="CC BY 4.0", licenseURL=p["license"]["url"],
                  sourceURL=p["original"]["url"], translationURL=p["translation"]["url"],
                  evidenceURL=pair["translationEvidence"], notice=p["attribution"],
                  modifications=p["modifications"] + " Manabi added grammar highlighting.")
    return dict(japanese=ja, english=pair["translations"]["en"], translationOrigin=pair["translationOrigin"],
                spans=[[start, start + len(marker.encode("utf-8"))]], attribution=credit)


def build(archive, cache, offline, jmdict, answer_cache, talpco_snapshot=None):
    rows = json.loads((ROOT / "references/supplement.json").read_text(encoding="utf-8"))
    validate(rows)
    registry = load_registry(ROOT / "references/supplement-wiktionary.json")
    ninjal = [row for row in rows if row["references"][0].startswith("ninjal:")]
    jm = [row for row in rows if row["references"][0].startswith("jmdict:")]
    answers = [row for row in rows if row["references"][0].startswith("jlse:")]
    answer_registry = load_registry(ROOT / "references/supplement-jlse.json")
    wiki = [row for row in rows if row not in ninjal + jm + answers]
    records = project(build_catalog(archive), ninjal)
    records.extend(project_wiktionary(registry, wiki, cache.resolve(), offline))
    records.extend(project_jmdict(jmdict, jm))
    records.extend(project_answers(answer_registry, answers, answer_cache.resolve(), offline))
    if talpco_snapshot is not None:
        pairs = read_pairs(talpco_snapshot)
        choices = {row["id"]: row["talpco"] for row in rows if "talpco" in row}
        for record in records:
            if record["grammarID"] in choices:
                record["referenceExamples"] = [talpco_example(c, pairs) for c in choices[record["grammarID"]]]
    return sorted(records, key=lambda record: record["grammarID"])


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("archive", type=Path)
    parser.add_argument("--output", type=Path, required=True)
    parser.add_argument("--cache", type=Path, required=True)
    parser.add_argument("--answer-cache", type=Path, required=True)
    parser.add_argument("--jmdict", type=Path, required=True)
    parser.add_argument("--talpco-snapshot", type=Path, help="Include reviewed pairs from pinned Sentence DB TALPCo")
    parser.add_argument("--offline", action="store_true")
    args = parser.parse_args()
    write_catalog(args.output, build(args.archive, args.cache, args.offline, args.jmdict, args.answer_cache,
                                     args.talpco_snapshot))


if __name__ == "__main__":
    main()
