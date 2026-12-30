"""Validate the credited JGram and guide classifications used for lesson search."""
import argparse
from functools import cache
from hashlib import sha256
from io import BytesIO
import json
from pathlib import Path
import re
import subprocess
import unicodedata
from urllib.parse import unquote, urldefrag, urlsplit

from audit_guide_fragments import Page, bunpro_page, field_levels, is_word_guide, snapshot, word_levels
from content import ROOT, load_registry, public_catalog
from pinned_takoboto import takoboto_source


JGRAM_SHA256 = "6e3974446bb27cadab635f661fbef509e5c3d5f2e6f473f36236bdaeb95f053b"
GUIDES_SHA256 = "60bae93c3fcec7e6d231e69ba0ed2b16f197a725433836a0e449adc2d2548fbb"
REPORTED_SHA256 = "3eb790d01fd22d46df2c8b0cf0f1702002a98429922c44eefa417b048c35ebe4"
WORKBOOKS_SHA256 = "3d048dacac866cded4bf82e8535032dc2d7c45e1fb5447e4d8bb44fdd595f9e9"
PUBLISHERS = {
    "enuncia.online": "Enuncia",
    "mazii.net": "Mazii",
    "meshclass.com": "Meshclass",
    "openjlpt.com": "OpenJLPT",
    "www.youtube.com": "絵里子塾 (Eriko Juku)",
    "bunpro.jp": "Bunpro",
    "jisho.org": "Jisho",
    "japanesetest4you.com": "Japanesetest4you",
    "jlptsensei.com": "JLPT Sensei",
    "mainichi-nonbiri.com": "毎日のんびり日本語教師",
    "nihongokyoshi-net.com": "日本語NET",
    "www.edewakaru.com": "絵でわかる日本語",
    "yutakanihongo.com": "日本語教師ゆたかのブログ",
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
            reviewed_pages = set()
            for citation in review["citations"]:
                url = citation["sourceURL"]
                parsed = urlsplit(url)
                host = parsed.hostname
                page_url = urldefrag(url).url
                if (not guides.get(url) or page_url in reviewed_pages
                        or parsed.scheme != "https" or parsed.netloc not in PUBLISHERS
                        or not re.fullmatch("[a-f0-9]{64}", citation["titleSHA256"])
                        or type(citation["sourceJLPTLevel"]) is not int
                        or not 1 <= citation["sourceJLPTLevel"] <= 5):
                    raise ValueError(f"Invalid JLPT guide citation for {rid}: {url}")
                is_word = is_word_guide(url)
                if (is_word != ("jmdictId" in citation)
                        or (host in {"jisho.org", "openjlpt.com"} and not is_word)
                        or (is_word and (not citation["jmdictId"] or citation["jmdictId"] != row.get("jmdictId")))):
                    raise ValueError(f"JLPT word citation disagrees with JMdict mapping for {rid}")
                reviewed_pages.add(page_url)
                guide_name = guides[url]
                records.append(dict(citation, guideName=guide_name, referenceID="guide:" + sha256(url.encode()).hexdigest(),
                                    source={"id": host, "name": PUBLISHERS[host]}, credits=None,
                                    reviewedAt=review.get("reviewedAt", reviews["reviewedAt"])))
        if records:
            result[rid] = records
    if complete and (pending or unbound):
        raise ValueError(f"Unbound JLPT evidence: {sorted(pending | unbound)[:5]}")
    return result


# Both reviewed editions use these grammar sections. Each row gives the first
# problem group and the inclusive question ranges in answer-key order.
_WORKBOOK_LAYOUT = {
    "N1": (5, (26, 35), (36, 40), (41, 45)),
    "N2": (7, (33, 44), (45, 49), (50, 54)),
    "N3": (1, (1, 13), (14, 18), (19, 23)),
    "N4": (1, (1, 15), (16, 20), (21, 25)),
    "N5": (1, (1, 16), (17, 21), (22, 26)),
}
# Printed page minus PDF page, checked against the folios of the pinned booklets.
_PRINT_OFFSETS = {
    2012: {"N1": 9, "N2": 10, "N3": 10, "N4": 14, "N5": 12},
    2018: {"N1": 5, "N2": 7, "N3": -2, "N4": -2, "N5": -2},
}
# Each pair is (last grammar question on page, one-based PDF page).
# For text grammar, link to the choices. The passage is on the preceding page.
_CHOICE_PAGES = {
    2012: {
        "N1": ((32, 1), (35, 2), (38, 3), (40, 4), (45, 6)),
        "N2": ((39, 1), (44, 2), (46, 3), (49, 4), (54, 7)),
        "N3": ((7, 3), (13, 4), (16, 5), (18, 6), (23, 9)),
        "N4": ((6, 3), (13, 4), (15, 5), (17, 6), (20, 7), (25, 9)),
        "N5": ((5, 3), (12, 4), (16, 5), (17, 6), (21, 7), (26, 9)),
    },
    2018: {
        "N1": ((31, 1), (35, 2), (37, 3), (40, 4), (45, 6)),
        "N2": ((38, 1), (44, 2), (47, 3), (49, 4), (54, 6)),
        "N3": ((7, 3), (12, 4), (13, 5), (16, 6), (18, 7), (23, 9)),
        "N4": ((7, 3), (14, 4), (15, 5), (18, 6), (20, 7), (25, 9)),
        "N5": ((6, 3), (13, 4), (16, 5), (17, 6), (21, 7), (26, 9)),
    },
}
_QUESTION_TYPES = ("formSelection", "sentenceComposition", "textGrammar")
_APPEARANCE_FIELDS = {
    "source", "edition", "level", "section", "questionType", "mondai", "questionID", "correctOption",
    "ruleID", "ruleVersion", "questionPDF", "answerKeyPDF",
}


@cache
def workbook_questions():
    """All grammar question coordinates in the reviewed editions, including unlinked ones."""
    return frozenset((edition, level, number)
                     for edition, levels in _PRINT_OFFSETS.items()
                     for level in levels
                     for low, high in _WORKBOOK_LAYOUT[level][1:]
                     for number in range(low, high + 1))


def workbook_page(edition, level, question):
    """Locate a grammar question in the reviewed booklet, excluding vocabulary and reading."""
    if (type(edition) is not int or type(question) is not int or not isinstance(level, str)
            or (edition, level, question) not in workbook_questions()):
        raise ValueError(f"Unknown workbook question: {edition} {level} {question}")
    return next(page for end, page in _CHOICE_PAGES[edition][level] if question <= end)


def workbook_url(edition, level, *, page=None):
    """Omit the question page to select the first page of the official key."""
    suffix = "answer" if page is None else "G"
    return f"https://www.jlpt.jp/samples/sample{edition}/pdf/{level}{suffix}.pdf#page={1 if page is None else page}"


def _workbook_group(level, number):
    first, *ranges = _WORKBOOK_LAYOUT[level]
    group = next(i for i, (low, high) in enumerate(ranges) if low <= number <= high)
    return first + group, _QUESTION_TYPES[group]


def workbook_location(edition, level, number):
    """Locate the choices and, for passage questions, the page with the numbered blanks."""
    page = workbook_page(edition, level, number)
    mondai, question_type = _workbook_group(level, number)

    def location(n):
        return {"url": workbook_url(edition, level, page=n), "pdfPage": n,
                "printedPage": n + _PRINT_OFFSETS[edition][level]}

    result = {"edition": edition, "level": level, "questionID": number, "mondai": mondai,
              "questionType": question_type, "questionPDF": location(page)}
    if question_type == "textGrammar":
        result["passagePDF"] = location(page - 1)
    return result


def workbook_question_index(appearances):
    """Index every question in each represented booklet, including those with no lesson."""
    booklets = {}
    matches = {}
    for item in appearances:
        booklet = item["edition"], item["level"]
        docs = item["source"], item["questionPDF"]["sha256"], item["answerKeyPDF"]
        if booklets.setdefault(booklet, docs) != docs:
            raise ValueError(f"Conflicting JLPT booklet sources for {booklet}")
        matches.setdefault((*booklet, item["questionID"]), []).append(item["ruleID"])
    for edition, level, number in sorted(workbook_questions()):
        if (edition, level) not in booklets:
            continue
        source, digest, key = booklets[edition, level]
        item = workbook_location(edition, level, number)
        item["questionPDF"]["sha256"] = digest
        if "passagePDF" in item:
            item["passagePDF"]["sha256"] = digest
        yield {**item, "source": source, "section": "grammar", "answerKeyPDF": dict(key),
               "ruleIDs": sorted(matches.get((edition, level, number), ()))}


def _valid_question(item):
    if (set(item) != _APPEARANCE_FIELDS or item["section"] != "grammar"
            or item["source"] != "Japanese-Language Proficiency Test Official Practice Workbook"
            or any(type(item[k]) is not int for k in ("edition", "mondai", "questionID", "correctOption", "ruleVersion"))
            or not isinstance(item["level"], str)
            or (item["edition"], item["level"], item["questionID"]) not in workbook_questions()
            or item["correctOption"] not in range(1, 5)):
        return False
    return (item["mondai"], item["questionType"]) == _workbook_group(item["level"], item["questionID"])


def workbook_appearances(rows, *, root=ROOT, complete=False):
    """Keep answer evidence out of publisher ratings, even for a one-level appearance."""
    ledger = _pinned(root / "references/jlpt-workbooks.json", WORKBOOKS_SHA256)
    if ledger.get("schemaVersion") != 1:
        raise ValueError("Unknown JLPT workbook schema")
    versions = {row["ruleID"]: row.get("ruleVersion", 1) for *_, row in rows}
    seen = set()
    answers = {}
    for item in ledger["appearances"]:
        rid = item["ruleID"]
        if not complete and rid not in versions:
            continue
        if not _valid_question(item) or versions.get(rid) != item["ruleVersion"]:
            raise ValueError(f"Stale or invalid JLPT workbook question for {rid}")
        edition, level = item["edition"], item["level"]
        question = (edition, level, item["questionID"])
        key = (rid, question)
        answer = (item["correctOption"], item["questionPDF"], item["answerKeyPDF"])
        if key in seen or answers.setdefault(question, answer) != answer:
            raise ValueError(f"Duplicate or conflicting JLPT workbook question for {rid}")
        seen.add(key)
        page = workbook_page(edition, level, item["questionID"])
        for field in ("questionPDF", "answerKeyPDF"):
            doc = item[field]
            fields = {"url", "sha256", "pdfPage"}
            if field == "questionPDF":
                fields.add("printedPage")
            if (set(doc) != fields or any(type(doc[k]) is not int or doc[k] < 1
                                          for k in fields - {"url", "sha256"})):
                raise ValueError(f"Invalid official JLPT workbook page for {rid}")
            url = workbook_url(edition, level, page=page if field == "questionPDF" else None)
            if doc["url"] != url or not re.fullmatch("[a-f0-9]{64}", doc["sha256"]):
                raise ValueError(f"Invalid official JLPT workbook citation for {rid}")
        pages = item["questionPDF"]
        if (item["answerKeyPDF"]["pdfPage"] != 1
                or pages["pdfPage"] != page
                or pages["printedPage"] != page + _PRINT_OFFSETS[edition][level]):
            raise ValueError(f"Incorrect JLPT workbook page numbering for {rid}")
        yield {**item, "reviewedAt": ledger["reviewedAt"]}


def reported_exams(points, *, root=ROOT):
    """Audit-only observations from posted papers. Never feed them to load_evidence."""
    ledger = _pinned(root / "references/jlpt-reported.json", REPORTED_SHA256)
    versions = {point["ruleID"]: point["ruleVersion"] for point in points}
    if ledger["schemaVersion"] != 1:
        raise ValueError("Unknown reported exam schema")
    by_rule = {}
    seen = set()
    for paper in ledger["papers"]:
        session, level = paper["session"], paper["level"]
        source, comparison = paper["sourceURL"], paper["comparisonURL"]
        prefix = f"https://www.jlptpracticetest.com/{level.lower()}/{session.replace('-', '')}/"
        if (not re.fullmatch(r"20[0-9]{2}-(07|12)", session) or not re.fullmatch("N[1-5]", level)
                or source not in {prefix + "vocabulary", prefix + "grammar"}
                or not re.fullmatch(r"https://trynihongo[.]com/ja/[a-z0-9-]+-q[0-9]+", comparison)):
            raise ValueError("Invalid reported exam sources")
        for item in paper["observations"]:
            rid, number, role = item["ruleID"], item["questionID"], item["role"]
            identity = session, level, number, rid
            fields = {"ruleID", "ruleVersion", "questionID", "comparisonAnchor", "role"}
            if role == "reportedAnswer":
                fields.add("reportedOption")
                if type(item.get("reportedOption")) is not int or item["reportedOption"] not in range(1, 5):
                    raise ValueError("Invalid reported option")
            elif role != "readingPassage":
                raise ValueError("Unknown reported exam role")
            if (set(item) != fields or identity in seen or type(number) is not int or number < 1
                    or not re.fullmatch("question-[1-9][0-9]*", item["comparisonAnchor"])
                    or rid not in versions or versions[rid] != item["ruleVersion"]):
                raise ValueError(f"Stale or invalid reported exam observation for {rid}")
            seen.add(identity)
            observation = dict(session=session, level=level, role=role, questionID=number, sourceURL=source,
                               comparisonURL=comparison + "#" + item["comparisonAnchor"], reviewedAt=ledger["reviewedAt"])
            if role == "reportedAnswer":
                observation["reportedOption"] = item["reportedOption"]
            by_rule.setdefault(rid, []).append(observation)
    for items in by_rule.values():
        items.sort(key=lambda x: (-int(x["session"].replace("-", "")), x["level"], x["questionID"]))
    return by_rule


def _grammar_key(text, level):
    """Read one complete grammar section. N3–N5 restart numbering after vocabulary."""
    first, *ranges = _WORKBOOK_LAYOUT[level]
    lines = [" ".join(line.split()) for line in unicodedata.normalize("NFKC", text).splitlines() if line.strip()]

    def section(start):
        key = {}
        pos = start
        for group, (low, high) in enumerate(ranges, first):
            if pos >= len(lines) or not (header := re.fullmatch(r"問題 *(\d+) (\d+(?: \d+)*)", lines[pos])):
                return None
            if int(header[1]) != group:
                return None
            question = low
            # Some tables wrap a long group over two pairs of rows.
            while question <= high:
                if pos + 1 >= len(lines):
                    return None
                numbers = (header[2] if question == low else lines[pos]).split()
                choices = lines[pos + 1].split()
                end = question + len(numbers)
                if (end > high + 1 or numbers != [str(i) for i in range(question, end)]
                        or len(choices) != len(numbers) or not all(c in {"1", "2", "3", "4"} for c in choices)):
                    return None
                key.update(zip(range(question, end), map(int, choices)))
                question = end
                pos += 2
        return key

    tables = [answer for i, line in enumerate(lines) if line.startswith("問題") and (answer := section(i))]
    if len(tables) != 1:
        raise ValueError(f"Expected one complete {level} grammar answer table, found {len(tables)}")
    return tables[0]


def _read_answer_key(raw, level):
    # Parse the pinned PDF in memory. Neither extracted text nor full keys are exported.
    from pypdf import PdfReader
    from pypdf.errors import PyPdfError

    try:
        text = PdfReader(BytesIO(raw)).pages[0].extract_text()
    except (PyPdfError, IndexError) as exc:
        raise ValueError(f"Cannot read the {level} answer key") from exc
    return _grammar_key(text, level)


def verify_documents(appearances, caches, fetch):
    documents = {}
    key_questions = {}
    for appearance in appearances:
        for field in ("questionPDF", "answerKeyPDF"):
            doc = appearance[field]
            url = urldefrag(doc["url"]).url
            if documents.setdefault(url, doc["sha256"]) != doc["sha256"]:
                raise ValueError(f"Conflicting JLPT PDF pins: {url}")
        key_url = urldefrag(appearance["answerKeyPDF"]["url"]).url
        key_questions.setdefault(key_url, []).append(appearance)
    for url, digest in documents.items():
        raw = snapshot(url, caches, fetch)
        if not raw.startswith(b"%PDF-") or sha256(raw).hexdigest() != digest:
            raise ValueError(f"Changed JLPT workbook PDF: {url}")
        if url in key_questions:
            questions = key_questions[url]
            key = _read_answer_key(raw, questions[0]["level"])
            for item in questions:
                if key.get(item["questionID"]) != item["correctOption"]:
                    raise ValueError(f"Wrong keyed option in {item['edition']} {item['level']} "
                                     f"question {item['questionID']} for {item['ruleID']}: {url}")
    return len(documents)


def verify_title(raw, citation):
    """Check the reviewed title and explicit level, including dictionary entry identities."""
    page = Page(raw)
    title = " ".join(unicodedata.normalize("NFKC", page.title).split())
    matches = re.findall(r"(?<![a-zA-Z0-9])N([1-5])(?![0-9])", title)
    source_url = citation.get("sourceURL", "")
    parsed = urlsplit(source_url)
    page.verify_grammar_entry(source_url)
    if "jmdictId" in citation:
        labels = word_levels(raw, source_url, citation["jmdictId"])
        if parsed.hostname == "bunpro.jp" and labels != matches:
            raise ValueError("Changed Bunpro word rating or title")
        matches = labels
    elif parsed.hostname == "bunpro.jp":
        payload = bunpro_page(raw)
        entry = payload["reviewable"]
        if (entry.get("type_snake") != "grammar_point" or not entry.get("slug")
                or unquote(parsed.path, errors="strict") != "/grammar_points/" + str(entry["slug"])
                or entry.get("level") != f"JLPT{citation['sourceJLPTLevel']}"):
            raise ValueError("Changed Bunpro grammar entry or rating")
        if entry["slug"] == "かというと2":
            # The title does not name どちらかといえば. The publisher accepts it
            # in this specific exercise belonging to the rated grammar point.
            included = payload.get("included")
            questions = included.get("studyQuestions") if isinstance(included, dict) else None
            if not isinstance(questions, list):
                raise ValueError("Missing Bunpro どちらかといえば exercise list")
            items = [q for q in questions if isinstance(q, dict) and q.get("id") == 8288]
            query = items[0] if len(items) == 1 else {}
            if (entry.get("id") != 755 or query.get("sentenceable_id") != entry["id"]
                    or query.get("sentenceable_type") != "GrammarPoint" or query.get("question_type") != "cloze"
                    or not isinstance(query.get("content"), str) or query["content"].count("____") != 1
                    or "どちら____" not in query["content"] or not isinstance(query.get("alternate_grammar"), list)
                    or "かといえば" not in query["alternate_grammar"]):
                raise ValueError("Changed Bunpro どちらかといえば example")
    elif parsed.hostname == "japanesetest4you.com":
        # The lesson heading lists related forms. The examples establish the variant with も.
        if (page.canonicals != [urldefrag(source_url).url] or not parsed.fragment
                or "なくてもすむ" not in unquote(parsed.fragment)
                or sum("なくてもすむ" in block for block in page.blocks) != 3
                or f"learn japanese n{citation['sourceJLPTLevel']} grammar" not in page.text):
            raise ValueError("Changed Japanesetest4you level or なくてもすむ examples")
    elif parsed.hostname == "nihongokyoshi-net.com":
        # One document may have a separate level field for every usage.
        body = unicodedata.normalize("NFKC", page.text)
        fields = re.split(r"\[jl(?:pt|\. pt)\s*レベル\]", body)[1:]
        expected = rf"\s*n{citation['sourceJLPTLevel']}(?![a-z0-9]|\s*[/・、,〜~–-]?\s*n[1-5])"
        if not fields or any(not re.match(expected, s) for s in fields):
            raise ValueError("Missing or conflicting 日本語NET lesson level")
    elif parsed.hostname == "meshclass.com":
        matches = field_levels(page, "タグ")
    elif parsed.hostname == "mazii.net":
        if field_levels(page, "jlpt") != matches:
            raise ValueError("Changed Mazii classification")
    elif parsed.hostname == "enuncia.online":
        if (parsed.fragment != "c" or page.anchors["c"] != 1
                or page.headings.get("c") != "〜てくださいませんか (jlpt n5)"):
            raise ValueError("Changed Enuncia request section")
    elif parsed.hostname == "www.youtube.com":
        marker = '"videoDetails":'
        payload = raw.decode("utf-8")
        if marker not in payload:
            raise ValueError("Missing teacher video details")
        details, _ = json.JSONDecoder().raw_decode(payload.split(marker, 1)[1].lstrip())
        if (not isinstance(details, dict) or details.get("channelId") != "UCjzJwPRImRoUUM1eCKE1Bwg"
                or details.get("videoId") != "o5ooKDfo87k" or parsed.query != "v=o5ooKDfo87k"):
            raise ValueError("Changed teacher video or channel")
    if parsed.fragment:
        page.check_target(source_url)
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
