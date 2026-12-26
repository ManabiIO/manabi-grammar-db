"""Validate the credited JGram and guide classifications used for lesson search."""
import argparse
from hashlib import sha256
import json
from pathlib import Path
import re
import subprocess
import unicodedata
from urllib.parse import urldefrag, urlsplit

from audit_guide_fragments import Page, snapshot
from content import ROOT, load_registry, public_catalog
from pinned_takoboto import takoboto_source


JGRAM_SHA256 = "6e3974446bb27cadab635f661fbef509e5c3d5f2e6f473f36236bdaeb95f053b"
GUIDES_SHA256 = "dd04a406c7a44c088c5ef28386c436a0d2cdc1b482bffa3a3bb8282709789e14"
WORKBOOKS_SHA256 = "f0423fdb9511ac34709af3ccd0ab394e8ca853bca525e76b91f98a401439a852"
PUBLISHERS = {
    "bunpro.jp": "Bunpro",
    "jisho.org": "Jisho",
    "jlptsensei.com": "JLPT Sensei",
    "mainichi-nonbiri.com": "毎日のんびり日本語教師",
    "nihongokyoshi-net.com": "日本語NET",
    "www.edewakaru.com": "絵でわかる日本語",
}


def _pinned(path, digest):
    raw = path.read_bytes()
    if sha256(raw).hexdigest() != digest:
        raise ValueError(f"{path.name}: JLPT snapshot SHA-256 mismatch")
    return json.loads(raw)


def load_evidence(rows, *, root=ROOT, registry=None, complete=False):
    """Bind only current, exact references. A partial export can omit lessons."""
    if registry is None:
        registry = json.loads((root / "references/registry.json").read_bytes())
    archive = _pinned(root / "references/jgram-levels.json", JGRAM_SHA256)
    reviews = _pinned(root / "references/guide-levels.json", GUIDES_SHA256)
    source = takoboto_source(registry)
    if (archive["schemaVersion"] != 1 or reviews["schemaVersion"] != 1
            or archive["archiveSHA256"] != source["release"]["assets"]["grammar.sqlite"]
            or any(archive["source"].get(k) != v for k, v in source.items())):
        raise ValueError("JLPT snapshot disagrees with the registered Takoboto source")
    refs = {r["id"]: r for r in registry["references"] if r["sourceID"] == "takoboto"}
    approved = {(b["ruleID"], b["ruleVersion"], b["readerLanguage"], key)
                for b in registry["bindings"] for key in b["references"] if key in refs}
    pending = set(reviews["lessons"])
    unbound = set(archive["levels"])
    result = {}
    for lang, _, _, row in rows:
        rid = row["ruleID"]
        version = row.get("ruleVersion", 1)
        records = []
        for binding in row.get("referenceBindings", ()):
            for key in binding["references"]:
                if key not in archive["levels"]:
                    continue
                if (lang != refs[key]["targetLanguage"] or binding.get("ruleVersion") != version
                        or (rid, version, binding["readerLanguage"], key) not in approved
                        or key not in unbound or records):
                    raise ValueError(f"Stale or ambiguous JLPT source binding for {rid}/{key}")
                unbound.remove(key)
                records.append(dict(archive["levels"][key], referenceID=key, source=archive["source"],
                                    sourceURL=refs[key]["sourceURL"], reviewedAt=None, titleSHA256=None))
        review = reviews["lessons"].get(rid)
        if review:
            pending.remove(rid)
            if review["ruleVersion"] != version or not review["citations"]:
                raise ValueError(f"Stale JLPT guide review for {rid}")
            guides = {g["url"]: g.get("name") for section in row.get("info", {}).values()
                      for g in section.get("Guides", [])}
            for citation in review["citations"]:
                url = citation["sourceURL"]
                parsed = urlsplit(url)
                host = parsed.hostname
                if (not guides.get(url) or parsed.scheme != "https" or parsed.netloc not in PUBLISHERS
                        or not re.fullmatch("[a-f0-9]{64}", citation["titleSHA256"])
                        or type(citation["sourceJLPTLevel"]) is not int
                        or not 1 <= citation["sourceJLPTLevel"] <= 5):
                    raise ValueError(f"Invalid JLPT guide citation for {rid}: {url}")
                is_word = host == "jisho.org" or (host == "bunpro.jp" and parsed.path.startswith("/vocabs/"))
                if (is_word != ("jmdictId" in citation)
                        or (host == "jisho.org" and not parsed.path.startswith("/word/"))
                        or (is_word and (not citation["jmdictId"] or citation["jmdictId"] != row.get("jmdictId")))):
                    raise ValueError(f"JLPT word citation disagrees with JMdict mapping for {rid}")
                guide_name = guides.pop(url)
                records.append(dict(citation, guideName=guide_name, referenceID="guide:" + sha256(url.encode()).hexdigest(),
                                    source={"id": host, "name": PUBLISHERS[host]}, credits=None,
                                    reviewedAt=review.get("reviewedAt", reviews["reviewedAt"])))
        if records:
            result[rid] = records
    if complete and (pending or unbound):
        raise ValueError(f"Unbound JLPT evidence: {sorted(pending | unbound)[:5]}")
    return result


def workbook_appearances(rows, *, root=ROOT, complete=False):
    """Keep answer evidence out of publisher ratings, even for a one-level appearance."""
    ledger = _pinned(root / "references/jlpt-workbooks.json", WORKBOOKS_SHA256)
    versions = {row["ruleID"]: row.get("ruleVersion", 1) for *_, row in rows}
    seen = set()
    for item in ledger["appearances"]:
        rid = item["ruleID"]
        if not complete and rid not in versions:
            continue
        edition, level = item["edition"], item["level"]
        key = (rid, edition, level, item["mondai"], item["questionID"])
        if (key in seen or versions.get(rid) != item["ruleVersion"] or item["section"] != "grammar"
                or not re.fullmatch("N[1-5]", level) or item["correctOption"] not in range(1, 5)):
            raise ValueError(f"Stale or invalid JLPT workbook question for {rid}")
        seen.add(key)
        for field, suffix in (("questionPDF", "G"), ("answerKeyPDF", "answer")):
            doc = item[field]
            url = f"https://www.jlpt.jp/samples/sample{edition}/pdf/{level}{suffix}.pdf#page={doc['pdfPage']}"
            if (doc["url"] != url or doc["pdfPage"] < 1 or not re.fullmatch("[a-f0-9]{64}", doc["sha256"])):
                raise ValueError(f"Invalid official JLPT workbook citation for {rid}")
        yield {**item, "reviewedAt": ledger["reviewedAt"]}


def verify_documents(appearances, caches, fetch):
    documents = {}
    for appearance in appearances:
        for field in ("questionPDF", "answerKeyPDF"):
            doc = appearance[field]
            url = urldefrag(doc["url"]).url
            if documents.setdefault(url, doc["sha256"]) != doc["sha256"]:
                raise ValueError(f"Conflicting JLPT PDF pins: {url}")
    for url, digest in documents.items():
        raw = snapshot(url, caches, fetch)
        if not raw.startswith(b"%PDF-") or sha256(raw).hexdigest() != digest:
            raise ValueError(f"Changed JLPT workbook PDF: {url}")
    return len(documents)


def verify_title(raw, citation):
    """Check the reviewed title and explicit level, including dictionary entry identities."""
    page = Page(raw)
    title = " ".join(unicodedata.normalize("NFKC", page.title).split())
    matches = re.findall(r"(?<![a-zA-Z0-9])N([1-5])(?![0-9])", title)
    if "jmdictId" in citation and urlsplit(citation["sourceURL"]).hostname == "bunpro.jp":
        # Match the entry itself. Related terms on the same page can have other IDs and levels.
        payloads = re.findall(rb'<script\b[^>]*\bid="__NEXT_DATA__"[^>]*>(.*?)</script>', raw, re.S)
        if len(payloads) != 1:
            raise ValueError("Missing or ambiguous Bunpro entry data")
        try:
            word = json.loads(payloads[0])["props"]["pageProps"]["reviewable"]
            if (word["type_snake"] != "vocab" or word["jmdict_id"] != citation["jmdictId"]
                    or word["jlpt_level"] != f'N{citation["sourceJLPTLevel"]}'):
                raise ValueError("Changed Bunpro entry or classification")
        except (KeyError, TypeError, json.JSONDecodeError) as exc:
            raise ValueError("Invalid Bunpro entry data") from exc
    elif "jmdictId" in citation:
        # Only a unique badge on a direct word page, with the exact JMdict editor link.
        text = raw.decode("utf-8")
        matches = re.findall(r'<span class="concept_light-tag label">JLPT N([1-5])</span>', text)
        ids = re.findall(r'edform[.]py[?]svc=jmdict&amp;sid=&amp;q=([0-9]+)&amp;', text)
        if ids != [str(citation["jmdictId"])] or text.count('class="concept_light clearfix"') != 1:
            raise ValueError("Changed Jisho entry or JMdict identity")
    if (not page.text or sha256(title.encode()).hexdigest() != citation["titleSHA256"]
            or matches != [str(citation["sourceJLPTLevel"])]):
        raise ValueError("Changed page title or JLPT classification")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("caches", type=Path, nargs="*", help="private guide snapshot directories")
    parser.add_argument("--fetch-missing", type=Path, help="save missing pages to a new private directory")
    args = parser.parse_args()
    rows, _ = public_catalog()
    evidence = load_evidence(rows, registry=load_registry(ROOT / "references/registry.json"), complete=True)
    checked = 0
    errors = []
    for rid, records in evidence.items():
        for item in records:
            if not item["titleSHA256"]:
                continue
            url = urldefrag(item["sourceURL"]).url
            try:
                verify_title(snapshot(url, args.caches, args.fetch_missing), item)
                checked += 1
            except (ValueError, OSError, subprocess.CalledProcessError) as exc:
                errors.append(f"{rid}: {url}: {exc}")
    try:
        appearances = list(workbook_appearances(rows, complete=True))
        documents = verify_documents(appearances, args.caches, args.fetch_missing)
    except (OSError, ValueError, subprocess.CalledProcessError) as exc:
        errors.append(str(exc))
    if errors:
        parser.error("\n".join(errors))
    print(f"Verified {len(appearances)} workbook citations against {documents} question and answer PDFs.")
    print(f"Verified {checked} guide ratings. {len(evidence)} of {len(rows)} lessons have a credited level.")


if __name__ == "__main__":
    main()
