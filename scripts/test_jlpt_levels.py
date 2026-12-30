"""Exercise the source boundary in the public and enriched SQLite builds."""
from contextlib import closing
from hashlib import sha256
import json
import sqlite3
import unittest
from unittest.mock import patch
import zlib

from build_companion_db import populate_companion_tables
from build_source_catalog import level_snapshot
from content import ROOT
import jlpt_levels


class LevelTests(unittest.TestCase):
    def test_public_levels_and_filter_use_only_bound_sources(self):
        archive = "grammar.ja.source.takoboto.1790"
        guide = "grammar.ja.nakerebanaranai.obligation"
        reviews = json.loads((ROOT / "references/guide-levels.json").read_bytes())["lessons"]
        ledger = reviews[guide]
        links = [{"url": x["sourceURL"], "name": "Guide"} for x in ledger["citations"]]
        archive_links = [{"url": x["sourceURL"], "name": "Guide"} for x in reviews[archive]["citations"]]
        registry = json.loads((ROOT / "references/registry.json").read_bytes())
        binding = next(b for b in registry["bindings"] if b["ruleID"] == archive)
        rows = [
            ("ja", "矢先に", 1, dict(ruleID=archive, ruleVersion=binding["ruleVersion"],
                               info={"en": {"Guides": archive_links}}, referenceBindings=[binding])),
            ("ja", "なければならない", 1, dict(ruleID=guide, ruleVersion=ledger["ruleVersion"],
                                     info={"en": {"Guides": links}})),
            ("ja", "乙", 1, dict(ruleID="other", ruleVersion=1,
                                info={"en": {"Guides": [{"url": "https://example.org/jlptn3-grammar-other/"}]}})),
        ]
        imported = {"schemaVersion": 1, "sources": {"misc": {}},
                    "entries": {"misc:1": {"sourceJLPTLevel": 2, "level": 2}},
                    "lessons": {"other": {"ruleVersion": 1, "references": ["misc:1"]}}}
        for bundle in (None, imported):
            with self.subTest(enriched=bool(bundle)), closing(sqlite3.connect(":memory:")) as db:
                populate_companion_tables(db, rows=rows, lesson_sources=bundle,
                                          editorial={"entries": {"other": {"ruleVersion": 1, "jlptLevel": 1}}})
                evidence = db.execute("SELECT sourceID, sourceJLPTLevel, credits FROM grammar_jlpt_levels "
                                      "ORDER BY ruleID DESC, citationIndex").fetchall()
                self.assertEqual(evidence, [("takoboto", 1, "danielredgate"), ("www.edewakaru.com", 1, None),
                                            ("mainichi-nonbiri.com", 2, None), ("nihongokyoshi-net.com", 5, None),
                                            ("bunpro.jp", 4, None)])
                self.assertEqual(dict(db.execute("SELECT ruleID, sourceJLPTLevel FROM display_metadata")),
                                 {archive: 1, guide: 5, "other": None})
                blob = db.execute("SELECT data FROM companion_blobs WHERE key = 'searchIndex'").fetchone()[0]
                self.assertEqual(blob[:8], b"MBGFTS01")
                self.assertEqual(list(zlib.decompress(blob[24:], -15)[20:23]), [1, 5, 0])
        with self.assertRaisesRegex(ValueError, "Unbound"):
            jlpt_levels.load_evidence(rows, complete=True)
        rows[0][3]["ruleVersion"] += 1
        with self.assertRaisesRegex(ValueError, "Stale"):
            jlpt_levels.load_evidence(rows)
        rows[1][3]["ruleVersion"] += 1
        with self.assertRaisesRegex(ValueError, "Stale"):
            jlpt_levels.load_evidence(rows[1:])
        rows[1][3]["ruleVersion"] -= 1
        links.pop()
        with self.assertRaisesRegex(ValueError, "guide citation"):
            jlpt_levels.load_evidence(rows[1:])

    def test_title_level_must_be_explicit_unique_and_unchanged(self):
        def check(title, expected, candidate=None):
            raw = f"<title>{title}</title><p>JLPT N4</p>".encode()
            jlpt_levels.verify_title(raw, dict(sourceJLPTLevel=expected,
                                               titleSHA256=sha256((candidate or title).encode()).hexdigest()))
        check("甲 (JLPT N４)", 4, "甲 (JLPT N4)")
        for title, candidate in [("甲", None), ("甲 N3", None), ("甲 N4", "乙 N4"), ("甲 N4 N4", None)]:
            with self.assertRaises(ValueError):
                check(title, 4, candidate)
        with patch.object(jlpt_levels, "GUIDES_SHA256", "0" * 64), self.assertRaisesRegex(ValueError, "SHA-256"):
            jlpt_levels.load_evidence([])

    def test_multiple_fragments_do_not_multiply_one_page_rating(self):
        rid = "grammar.ja.nakerebanaranai.obligation"
        archive = json.loads((ROOT / "references/jgram-levels.json").read_bytes())
        reviews = json.loads((ROOT / "references/guide-levels.json").read_bytes())
        review = reviews["lessons"][rid]
        first = review["citations"][0]
        second = dict(first, sourceURL=first["sourceURL"].split("#")[0] + "#examples")
        review["citations"] = [first, second]
        links = [{"url": c["sourceURL"], "name": "Guide"} for c in review["citations"]]
        row = dict(ruleID=rid, ruleVersion=review["ruleVersion"], info={"en": {"Guides": links}})
        with (patch.object(jlpt_levels, "_pinned", side_effect=[archive, reviews]),
              self.assertRaisesRegex(ValueError, "guide citation")):
            jlpt_levels.load_evidence([("ja", "なければならない", 1, row)])

    def test_answer_key_selects_complete_grammar_table_and_rejects_ambiguous_rows(self):
        # Synthetic options. Both vocabulary and grammar restart at question 1.
        vocab = "問題 1 1 2 3\n2 2 2\n問題 2 4 5\n1 2\n"
        table = ("問題１ 1 2 3 4 5 6 7 8 9 10\n1 2 3 4 1 2 3 4 1 2\n11 12 13\n3 4 1\n"
                 "問題 2 14 15 16 17 18\n2 3 4 1 2\n問題 3 19 20 21 22 23\n3 4 1 2 3\n")
        key = jlpt_levels._grammar_key(vocab + table, "N3")
        self.assertEqual(key, {i: (i - 1) % 4 + 1 for i in range(1, 24)})
        for broken in (vocab, table * 2, table.replace("11 12 13", "11 11 13"),
                       table.replace("3 4 1\n", "3 4 5\n"), table.replace("問題 3", "問題 4"),
                       table.replace("14 15 16", "14 15")):
            with self.assertRaisesRegex(ValueError, "complete N3"):
                jlpt_levels._grammar_key(broken, "N3")

    def test_official_appearances_require_current_versions_and_both_pdf_pins(self):
        row = {"ruleID": "grammar.ja.saserareru.causative-passive", "ruleVersion": 1}
        rows = [("ja", "させられる", 1, row)]
        items = list(jlpt_levels.workbook_appearances(rows))
        self.assertEqual([(x["edition"], x["level"], x["questionID"]) for x in items],
                         [(2012, "N1", 29), (2012, "N2", 35), (2018, "N1", 45)])
        row["ruleVersion"] += 1
        with self.assertRaisesRegex(ValueError, "Stale"):
            list(jlpt_levels.workbook_appearances(rows))
        for key in ("questionPDF", "answerKeyPDF"):
            items[0][key]["sha256"] = sha256(b"%PDF-a").hexdigest()
        with (patch("jlpt_levels.snapshot", return_value=b"%PDF-a") as fetch,
              patch("jlpt_levels._read_answer_key", return_value={29: 4}) as parse):
            self.assertEqual(jlpt_levels.verify_documents(items[:1] * 2, [], None), 2)
            self.assertEqual(fetch.call_count, 2)
            parse.assert_called_once_with(b"%PDF-a", "N1")
            with self.assertRaisesRegex(ValueError, "Wrong keyed option in 2012 N1 question 29"):
                jlpt_levels.verify_documents([dict(items[0], correctOption=1)], [], None)
            self.assertNotIn("#", fetch.call_args.args[0])
            items[0]["answerKeyPDF"]["sha256"] = "0" * 64
            with self.assertRaisesRegex(ValueError, "workbook PDF"):
                jlpt_levels.verify_documents(items[:1], [], None)

    def test_page_boundaries_for_both_editions_and_all_grammar_questions(self):
        questions = jlpt_levels.workbook_questions()
        pages = {coord: jlpt_levels.workbook_page(*coord) for coord in questions}
        self.assertEqual(len(pages), 232)
        for edition, levels in jlpt_levels._CHOICE_PAGES.items():
            for level, boundaries in levels.items():
                for index, (end, page) in enumerate(boundaries):
                    self.assertEqual(pages[edition, level, end], page)
                    if index + 1 < len(boundaries):
                        self.assertEqual(pages[edition, level, end + 1], boundaries[index + 1][1])
                    else:
                        self.assertNotIn((edition, level, end + 1), questions)
        self.assertEqual(pages[2012, "N2", 50], 7)
        self.assertEqual(pages[2018, "N2", 50], 6)
        self.assertEqual(pages[2018, "N3", 13], 5)
        self.assertEqual(pages[2012, "N3", 13], 4)
        self.assertEqual(pages[2012, "N5", 6], 4)
        self.assertEqual(pages[2018, "N5", 6], 3)
        for coord in ((2012, "N1", 25), (2018, "N2", 55), (2018, "N3", True), (2026, "N5", 1)):
            with self.assertRaises(ValueError):
                jlpt_levels.workbook_page(*coord)

    def test_question_index_uses_only_the_represented_booklets_and_cited_pins(self):
        row = {"ruleID": "grammar.ja.saserareru.causative-passive", "ruleVersion": 1}
        items = list(jlpt_levels.workbook_appearances([("ja", "させられる", 1, row)]))
        n2 = next(x for x in items if x["level"] == "N2")
        questions = list(jlpt_levels.workbook_question_index([n2]))
        self.assertEqual([x["questionID"] for x in questions], list(range(33, 55)))
        self.assertEqual([x["ruleIDs"] for x in questions if x["ruleIDs"]], [[row["ruleID"]]])
        self.assertEqual(questions[2]["questionPDF"], n2["questionPDF"])
        self.assertNotIn("passagePDF", questions[2])
        self.assertNotIn("correctOption", questions[2])
        self.assertEqual(questions[-1]["answerKeyPDF"], n2["answerKeyPDF"])
        self.assertEqual(questions[-1]["passagePDF"]["pdfPage"], 6)
        self.assertEqual(questions[-1]["passagePDF"]["sha256"], n2["questionPDF"]["sha256"])
        self.assertEqual(questions[-1]["ruleIDs"], [])
        for field in ("questionPDF", "answerKeyPDF"):
            changed = {**n2, field: dict(n2[field], sha256="a" * 64)}
            with self.assertRaisesRegex(ValueError, "Conflicting JLPT booklet"):
                list(jlpt_levels.workbook_question_index([n2, changed]))

    def test_workbook_review_rejects_unverified_fields_and_inconsistent_coordinates(self):
        ledger = json.loads((ROOT / "references/jlpt-workbooks.json").read_bytes())
        item = next(x for x in ledger["appearances"] if x["edition"] == 2018 and x["level"] == "N4"
                    and x["questionID"] == 6)
        row = {"ruleID": item["ruleID"], "ruleVersion": item["ruleVersion"]}
        rows = [("ja", "Q~でも", 1, row)]
        self.assertEqual((item["correctOption"], item["questionType"]), (1, "formSelection"))
        for changes in (dict(questionType="textGrammar"), dict(questionID=16), dict(mondai=2),
                        dict(correctOption=True), dict(correctOption=5), dict(answerText="unexpected"),
                        dict(questionPDF=dict(item["questionPDF"], printedPage=0)),
                        dict(questionPDF=dict(item["questionPDF"], printedPage=2)),
                        dict(questionPDF=dict(item["questionPDF"], pdfPage=4, printedPage=2,
                                              url=item["questionPDF"]["url"].replace("page=3", "page=4"))),
                        dict(questionID=8),
                        dict(answerKeyPDF=dict(item["answerKeyPDF"], pdfPage=2,
                                               url=item["answerKeyPDF"]["url"].replace("page=1", "page=2"))),
                        dict(answerKeyPDF=dict(item["answerKeyPDF"], text="unexpected"))):
            amended = dict(ledger, appearances=[dict(item, **changes)])
            with self.subTest(changes=changes), patch.object(jlpt_levels, "_pinned", return_value=amended):
                with self.assertRaises(ValueError):
                    list(jlpt_levels.workbook_appearances(rows))

        other = {"ruleID": "other", "ruleVersion": 1}
        amended = dict(ledger, appearances=[item, dict(item, **other, correctOption=2)])
        with patch.object(jlpt_levels, "_pinned", return_value=amended), self.assertRaisesRegex(ValueError, "conflicting"):
            list(jlpt_levels.workbook_appearances(rows + [("ja", "other", 1, other)]))

    def test_archive_projection_omits_text_and_requires_credit(self):
        entry = {"referenceID": "takoboto:42", "credits": "Editor", "meaning": "private", "sourceJLPTLevel": 3}
        catalog = {"source": {"release": {"assets": {"grammar.sqlite": "a" * 64}}}, "entries": [entry]}
        self.assertEqual(level_snapshot(catalog)["levels"],
                         {"takoboto:42": {"sourceJLPTLevel": 3, "credits": "Editor"}})
        for field, value in [("credits", " "), ("sourceJLPTLevel", True), ("sourceJLPTLevel", 6)]:
            with self.assertRaises(ValueError):
                level_snapshot(dict(catalog, entries=[dict(entry, **{field: value})]))

    def test_jisho_word_badge_must_agree_with_the_exact_jmdict_id(self):
        page = (b'<title>Word</title><div class="concept_light clearfix">'
                b'<span class="concept_light-tag label">JLPT N3</span>'
                b'<a href="https://www.edrdg.org/jmwsgi/edform.py?svc=jmdict&amp;sid=&amp;q=123&amp;a=2">Edit</a></div>')
        citation = dict(jmdictId=123, sourceURL="https://jisho.org/word/test",
                        titleSHA256=sha256(b"Word").hexdigest(), sourceJLPTLevel=3)
        jlpt_levels.verify_title(page, citation)
        for bad in (page + page, page.replace(b"123", b"234"), page.replace(b"N3", b"N4")):
            with self.assertRaises(ValueError):
                jlpt_levels.verify_title(bad, citation)

    def test_nihongonet_level_must_agree_with_every_explicit_field(self):
        citation = dict(sourceURL="https://nihongokyoshi-net.com/lesson/",
                        titleSHA256=sha256(b"JLPT N5").hexdigest(), sourceJLPTLevel=5)

        def verify(body):
            jlpt_levels.verify_title(("<title>JLPT N5</title><nav>N4</nav>" + body).encode(), citation)

        field = "<p>［JLPT レベル］</p><p>Ｎ５</p>"
        verify(field + "<p>[JLPTレベル] N5</p>")
        for body in ("", "<script>[JLPT レベル] N5</script>", "[JLPT レベル] N4",
                     field + "[JLPT レベル] N4", field + "[JLPT レベル] ?", "[JLPT レベル] N50",
                     "[JLPT レベル] N5 / N4", "[JLPT レベル] N5、N4"):
            with self.assertRaisesRegex(ValueError, "lesson level"):
                verify(body)

    def test_same_title_and_level_cannot_substitute_another_bunpro_sense(self):
        title = "から (JLPT N5) | Bunpro"
        url = "https://bunpro.jp/grammar_points/%E3%81%8B%E3%82%89-because"
        citation = dict(sourceURL=url + "#meaning", sourceJLPTLevel=5,
                        titleSHA256=sha256(title.encode()).hexdigest())
        link = '<link href="https://bunpro.jp/grammar_points/から-because" rel="canonical">'

        def doc(tags, **changes):
            entry = dict(type_snake="grammar_point", slug="から-because", level="JLPT5")
            data = {"props": {"pageProps": {"reviewable": {**entry, **changes}, "related": [entry]}}}
            return (f'<head><title>{title}</title>{tags}</head><p id="meaning">text</p>'
                    f'<script id="__NEXT_DATA__">{json.dumps(data)}</script>').encode()

        jlpt_levels.verify_title(doc(link), citation)
        for changes in (dict(level="JLPT4"), dict(slug="から"), dict(type_snake="vocab")):
            with self.assertRaisesRegex(ValueError, "Bunpro grammar entry"):
                jlpt_levels.verify_title(doc(link, **changes), citation)
        with self.assertRaisesRegex(ValueError, "missing anchor"):
            jlpt_levels.verify_title(doc(link).replace(b'meaning', b'other'), citation)
        with self.assertRaisesRegex(ValueError, "missing text"):
            jlpt_levels.verify_title(doc(link), dict(citation, sourceURL=url + "#:~:text=changed"))
        for tags in ("", link + link, link.replace("-because", ""), f"<template>{link}</template>"):
            with self.assertRaisesRegex(ValueError, "Bunpro grammar entry"):
                jlpt_levels.verify_title(doc(tags), citation)

    def test_bunpro_alternate_form_must_complete_the_rated_exercise(self):
        title = "かというと (JLPT N3)"
        url = "https://bunpro.jp/grammar_points/かというと2"
        citation = dict(sourceURL=url, sourceJLPTLevel=3, titleSHA256=sha256(title.encode()).hexdigest())
        entry = dict(type_snake="grammar_point", id=755, slug="かというと2", level="JLPT3")
        question = dict(id=8288, sentenceable_id=755, sentenceable_type="GrammarPoint", question_type="cloze",
                        content="どちら____", alternate_grammar=["かといえば"])

        def page(questions):
            props = {"reviewable": entry, "included": {"studyQuestions": questions}}
            data = json.dumps({"props": {"pageProps": props}})
            return (f'<head><title>{title}</title><link rel="canonical" href="{url}"></head><p>N3</p>'
                    f'<script id="__NEXT_DATA__">{data}</script>').encode()

        jlpt_levels.verify_title(page([question]), citation)
        for qs in (None, [], [question, question], [dict(question, sentenceable_id=756)],
                   [dict(question, id=8289)], [dict(question, content="何____")],
                   [dict(question, question_type="reading")], [dict(question, alternate_grammar="かといえば")],
                   [dict(question, alternate_grammar=["かというと"])], [dict(question, content="どちら____、____")]):
            with self.subTest(qs=qs), self.assertRaisesRegex(ValueError, "Bunpro どちら"):
                jlpt_levels.verify_title(page(qs), citation)

    def test_bunpro_word_requires_the_reviewed_entry_and_matching_title_and_level(self):
        title = "旨 (JLPT N1) | Bunpro"
        citation = dict(jmdictId=1310450, sourceURL="https://bunpro.jp/vocabs/%E6%97%A8",
                        titleSHA256=sha256(title.encode()).hexdigest(), sourceJLPTLevel=1)
        word = dict(type_snake="vocab", jmdict_id=1310450, jlpt_level="N1")

        def page(**changes):
            data = {"props": {"pageProps": {"reviewable": {**word, **changes}, "related": [word]}}}
            return (f'<title>{title}</title><p>旨</p>'
                    f'<script id="__NEXT_DATA__" type="application/json">{json.dumps(data)}</script>').encode()

        jlpt_levels.verify_title(page(), citation)
        for bad in (page(jmdict_id=21), page(jlpt_level="N2"), page(type_snake="grammar_point"),
                    page() + page(), page().split(b"<script")[0], page().replace(b"N1)", b"N2)")):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                jlpt_levels.verify_title(bad, citation)

    def test_reported_answers_and_reading_passages_are_separate_from_official_records(self):
        ledger = json.loads((ROOT / "references/jlpt-reported.json").read_bytes())
        rows = [x for paper in ledger["papers"] for x in paper["observations"]]
        evidence = jlpt_levels.reported_exams(rows)
        reading, = evidence["grammar.ja.source.takoboto.1497"]
        self.assertEqual((reading["session"], reading["level"], reading["role"]),
                         ("2021-07", "N2", "readingPassage"))
        self.assertNotIn("reportedOption", reading)
        self.assertTrue(reading["comparisonURL"].endswith("#question-64"))
        answer, = evidence["grammar.ja.tewanaranai.prohibition"]
        self.assertEqual((answer["session"], answer["level"], answer["questionID"], answer["reportedOption"]),
                         ("2024-12", "N1", 34, 3))
        with self.assertRaisesRegex(ValueError, "Stale"):
            jlpt_levels.reported_exams(rows[:-1])
        for change in ({"role": "readingPassage"}, {"reportedOption": 0}, {"questionText": "unexpected"}):
            with self.subTest(change=change), patch.object(jlpt_levels, "_pinned", return_value=ledger):
                with patch.dict(rows[0], change), self.assertRaises(ValueError):
                    jlpt_levels.reported_exams(rows)

    def test_n2_lesson_must_still_teach_the_variant_with_mo(self):
        lesson = "https://japanesetest4you.com/flashcard/test/"
        citation = dict(sourceURL=lesson + "#:~:text=しなくてもすむ", titleSHA256=sha256(b"N2").hexdigest(),
                        sourceJLPTLevel=2)
        head = f'<head><title>N2</title><link rel="canonical" href="{lesson}"></head>'
        body = "<p>learn japanese N2 grammar</p><p>しなくてもすむ</p><p>なくてもすむ</p><p>なくてもすむ</p>"
        jlpt_levels.verify_title((head + body).encode(), citation)
        with self.assertRaises(ValueError):
            jlpt_levels.verify_title((head.replace("https://", "https://other.") + body).encode(), citation)
        for old, new in [("N2", "N3"), ("しなくても", "なくても"), ("<p>なくても", "<p>なくて")]:
            with self.subTest(change=old), self.assertRaises(ValueError):
                jlpt_levels.verify_title((head + body.replace(old, new, 1)).encode(), citation)

    def test_publisher_fields_must_match_without_borrowing_a_course_level(self):
        examples = [
            ("https://meshclass.com/ja/vocabulary/detail/1", "語彙", "<h3>タグ</h3><div>JLPT N3</div>", {}),
            ("https://mazii.net/ja-JP/search/grammar_details/1/jaen", "【N3文法】", "<h2>JLPT</h2><div>N3</div>", {}),
            ("https://openjlpt.com/en/vocabulary/123", "Word", '<link rel="canonical" '
             'href="https://openjlpt.com/en/vocabulary/123"/><table><tr><th>JLPT level</th><td>N3</td></tr></table>',
             {"jmdictId": 123}),
        ]
        for url, title, field, extra in examples:
            citation = dict(sourceURL=url, titleSHA256=sha256(title.encode()).hexdigest(), sourceJLPTLevel=3, **extra)

            def verify(body):
                jlpt_levels.verify_title(f"<title>{title}</title>{body}<p>Course JLPT N3</p>".encode(), citation)

            verify(field)
            for value in ("", field.replace("N3", "N4"), field * 2, f"<script>{field}</script>"):
                with self.subTest(source=url, field=value), self.assertRaises(ValueError):
                    verify(value)

    def test_request_level_is_bound_to_the_linked_heading(self):
        citation = dict(sourceURL="https://enuncia.online/ja/2025/12/02/blog367-ja-2/#c",
                        titleSHA256=sha256(b"JLPT N5").hexdigest(), sourceJLPTLevel=5)
        page = ('<title>JLPT N5</title><h3 id="b">〜てください (JLPT N5)</h3>'
                '<h3 id="c"><strong>〜てくださいませんか (JLPT N5)</strong></h3>')
        jlpt_levels.verify_title(page.encode(), citation)
        for bad in (page.replace('id="c"', '').replace('id="b"', 'id="c"'),
                    page.replace('id="b"', 'id="c"'), page.replace('h3', 'p'),
                    page.replace('か (JLPT N5)', 'か (JLPT N4)')):
            with self.assertRaisesRegex(ValueError, "Enuncia"):
                jlpt_levels.verify_title(bad.encode(), citation)

    def test_video_rating_is_bound_to_the_reviewed_teacher_and_video(self):
        citation = dict(sourceURL="https://www.youtube.com/watch?v=o5ooKDfo87k",
                        titleSHA256=sha256(b"JLPT N1").hexdigest(), sourceJLPTLevel=1)
        page = (b'<title>JLPT N1</title><p>Video</p><script>{"videoDetails":{"videoId":"o5ooKDfo87k",'
                b'"channelId":"UCjzJwPRImRoUUM1eCKE1Bwg"}}</script>')
        jlpt_levels.verify_title(page, citation)
        for bad in (page.replace(b"UCjz", b"other"), page.replace(b"o5oo", b"other"), page.split(b"<script>")[0]):
            with self.assertRaises(ValueError):
                jlpt_levels.verify_title(bad, citation)
