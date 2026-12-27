import hashlib
import unittest

import jgram_glosses
from content import ROOT, load_registry
from build_relationship_graph import build_graph, index_graph, usage_reviews
from query_relationship_graph import index_citation_groups, index_ninjal_categories, index_references, lookup, summarize


class RelationshipGraphTests(unittest.TestCase):
    def setUp(self):
        self.rows = [("ja", "甲", n, {"ruleID": key, "ruleVersion": n})
                     for n, key in enumerate(("a", "b", "c"), 1)]
        self.registry = {
            "sources": [{"id": "takoboto", "licenseID": "CC-BY-SA-2.0", "modifications": "test"}],
            "references": [{"sourceID": "takoboto", "id": f"takoboto:{n}", "title": "甲", "sourceURL": str(n)}
                           for n in (1, 2)],
            "bindings": [{"ruleID": key, "ruleVersion": n, "references": [f"takoboto:{n}"]}
                         for n, key in enumerate(("a", "b"), 1)],
        }
        self.links = [{"originReferenceID": "takoboto:1", "targetReferenceID": "takoboto:2",
                       "position": n, "archiveURL": "archive", "attributionURL": "credit"} for n in (2, 5)]

        def entry(ref, *bindings):
            return {"referenceID": ref, "title": "甲", "member": ref, "memberSHA256": "a" * 64, "sense": 1,
                    "category": "", "relationships": [], "usage": "EXCLUDED",
                    "bindings": [{"ruleID": key, "ruleVersion": "abc".index(key) + 1} for key in bindings]}

        self.entries = [entry("A", "a"), entry("B", "b"), entry("C", "b", "c"), entry("D")]
        self.entries[0]["relationships"] = [
            {"label": "乙・丙", "kind": "similar", "position": 0, "resolution": "reviewed-group",
             "reviewedVia": "group", "targetReferenceID": None, "targetReferenceIDs": ["C", "B"],
             "candidateReferenceIDs": ["C", "B"]},
            {"label": "甲", "kind": "contrasting", "position": 0, "resolution": "ambiguous",
             "targetReferenceID": None, "candidateReferenceIDs": ["B", "C"]},
            {"label": "丁", "kind": "similar", "position": 1, "resolution": "unique-label",
             "targetReferenceID": "D", "candidateReferenceIDs": ["D"]},
        ]

    def test_alternatives_preserve_labels_and_require_category_and_reciprocal_evidence(self):
        a, b, c, d = self.entries
        a.update(title="～甲", category="X", alternativeForm="〜乙・丙、〜丁、～戊、〜己")
        b.update(title="～乙・丙", category="X", alternativeForm="〜甲")
        c.update(title="〜乙・丙", category="Y", alternativeForm="")
        d.update(title="～丁", category="Y", alternativeForm="")
        self.assertNotIn("alternativeForm", self.graph()["references"]["A"])
        result = self.graph(include_alternative_forms=True)
        view = lookup(result, "a", "alternative-form")
        key = "A/alternative-form/0"
        self.assertEqual(view["positions"][key]["candidateReferenceIDs"], ["B", "C"])
        self.assertEqual(view["positions"][key]["targetReferenceIDs"], ["B"])
        self.assertEqual(view["positions"][key]["resolution"], "reciprocal-category")
        self.assertEqual(view["positions"]["B/alternative-form/0"]["resolution"], "unique-category")
        self.assertEqual(view["outgoing"]["neighbors"]["b"]["positions"], [key])
        self.assertEqual(view["references"]["A"]["alternativeForm"], a["alternativeForm"])
        self.assertEqual(view["positions"]["A/alternative-form/1"]["targetReferenceIDs"], [])
        self.assertEqual(view["positions"]["A/alternative-form/2"]["resolution"], "unmatched")
        self.assertEqual(len(view["outgoing"]["withoutNeighbor"]), 3)
        b["alternativeForm"] = ""
        self.assertEqual(self.graph(include_alternative_forms=True)["positions"][key]["targetReferenceIDs"], [])
        a["alternativeForm"] = "〜乙、"
        with self.assertRaisesRegex(ValueError, "Empty NINJAL"):
            self.graph(include_alternative_forms=True)

    def graph(self, history=None, **options):
        catalog = {"source": {"id": "ninjal", "licenseID": "CC-BY-4.0", "modifications": "test"}, "entries": self.entries}
        return index_graph(self.rows, self.links, self.registry, catalog, history, **options)

    def test_categories_preserve_senses_and_do_not_assert_new_positions(self):
        for entry, label in zip(self.entries, ("時｜直後", "時｜期間", "時｜直後", "時｜直後")):
            entry["category"] = label
        graph = self.graph()
        before = summarize(graph)
        query = index_ninjal_categories(graph)
        self.assertEqual(query("a")["categories"], [
            {"category": "時｜直後", "referenceIDs": ["A", "C", "D"], "ruleIDs": ["a", "b", "c"]}])
        self.assertEqual(query("a")["references"]["D"]["bindings"], [])
        self.assertEqual(query("a")["sources"]["ninjal"], graph["sources"]["ninjal"])
        self.assertEqual(len(query("b")["categories"]), 2)
        self.assertEqual(summarize(graph), before)
        with self.assertRaisesRegex(ValueError, "Unknown lesson"):
            query("missing")
        graph["references"]["A"]["bindings"][0]["ruleVersion"] += 1
        with self.assertRaisesRegex(ValueError, "binding"):
            index_ninjal_categories(graph)

    def test_gloss_review_pins_the_intended_senses(self):
        review = jgram_glosses.load_review(ROOT, load_registry(ROOT / "references/registry.json"))
        notes = review["notes"]
        self.assertEqual(notes["takoboto:1274"]["mentions"][0]["target"], "ninjal:426871d3bb2b102c.1")
        self.assertEqual(notes["takoboto:1754"]["mentions"][0]["target"], "ninjal:11c7ef226609851f.1")
        self.assertEqual(notes["takoboto:1524"]["mentions"][0]["target"], "takoboto:1593")

    def test_gloss_mentions_are_opt_in_and_keep_the_credited_note_in_both_directions(self):
        with self.assertRaisesRegex(ValueError, "requires --jgram-archive"):
            build_graph(None, include_gloss_mentions=True)
        origin = "takoboto:1"
        note = {"position": 2, "language": "ja", "text": "𠮷乙丙"}
        entry = {"referenceID": origin, "credits": "author", "meaningNotes": [note]}
        pin = {"notePosition": 2, "sha256": hashlib.sha256(note["text"].encode()).hexdigest(),
               "mentions": [{"start": 1, "length": 1, "target": "B"},
                            {"start": 2, "length": 1, "target": "takoboto:2"}]}
        review = {"reviewedAt": "2026-12-25", "notes": {origin: pin}}

        def graph():
            return self.graph(glosses=jgram_glosses.glosses({"entries": [entry]}, review))

        self.assertNotIn("glossCitation", self.graph()["references"][origin])
        result = graph()
        keys = [f"{origin}/gloss-mention/{i}" for i in range(2)]
        incoming = lookup(result, "b", "gloss-mention")
        self.assertEqual(incoming["incoming"]["neighbors"]["a"]["positions"], keys)
        self.assertEqual(lookup(result, "a", "gloss-mention")["outgoing"]["neighbors"]["b"]["positions"], keys)
        self.assertEqual(index_references(result)("B", "gloss-mention")["incoming"], keys[:1])
        self.assertEqual(set(incoming["sources"]), {"takoboto", "ninjal"})
        self.assertIn(jgram_glosses.NOTICE, incoming["sources"]["takoboto"]["modifications"])
        self.assertEqual(incoming["references"][origin]["glossCitation"],
                         {**note, "entryCredits": "author", "sha256": pin["sha256"], "reviewedAt": review["reviewedAt"]})
        self.assertEqual([p["label"] for p in incoming["positions"].values()], ["乙", "丙"])
        for obj, field, value, message in [
            (entry, "credits", " ", "entry credit"), (note, "language", "en", "Invalid JGram gloss"),
            (note, "text", "𠮷乙丁", "Changed JGram gloss"), (pin["mentions"][0], "length", 3, "range"),
            *((pin["mentions"][0], "target", target, "destination") for target in ("missing", "D", origin)),
        ]:
            with self.subTest(field=field, value=value):
                old, obj[field] = obj[field], value
                with self.assertRaisesRegex(ValueError, message):
                    graph()
                obj[field] = old

    def test_reviewed_ni_yoru_nominal_forms_keep_their_corresponding_senses(self):
        reviews = usage_reviews(ROOT)["lists"]
        # The same spelling occurs in three different categories. Both targets
        # must agree with the particular source sense in the pinned edition.
        for key, by, via in [
            ("8416301a783247d4.1", "67169ac72010f797.1", "925ebc0113f65839.1"),  # corresponding cases
            ("3f53cd073eb232d5.1", "57657e82f1537c19.1", "9b6581b4e5d31d7b.1"),  # cause
            ("3f53cd073eb232d5.2", "57657e82f1537c19.2", "9b6581b4e5d31d7b.2"),  # means
        ]:
            self.assertEqual(reviews["ninjal:" + key]["targets"], ["ninjal:" + by, "ninjal:" + via])

    def test_reviewed_usage_links_preserve_the_quote_context_and_holds(self):
        text = "「甲」。「～乙・丙、丁」。"
        self.entries[0]["usageNotes"] = text
        self.entries[1]["title"] = "〜乙"
        self.entries[3]["title"] = "丁"
        pin = {"field": "usageNotes", "quotePosition": 1, "sha256": hashlib.sha256(text.encode()).hexdigest(),
               "targets": ["B", None, "D"]}
        review = {"reviewedAt": "2026-12-12", "lists": {"A": pin}}
        self.assertNotIn("usageCitation", self.graph()["references"]["A"])
        result = lookup(self.graph(usage=review), "a", "usage-link")
        self.assertEqual(result["references"]["A"]["usageCitation"]["reviewedAt"], "2026-12-12")
        pin["reviewedAt"] = "2026-12-25"
        updated = self.graph(usage=review)
        self.assertEqual(updated["references"]["A"]["usageCitation"]["reviewedAt"], "2026-12-25")
        self.assertEqual(result["references"]["A"]["usageCitation"]["text"], text)
        self.assertEqual(result["outgoing"]["neighbors"]["b"]["positions"], ["A/usage-link/0"])
        self.assertEqual(result["outgoing"]["withoutNeighbor"], ["A/usage-link/1", "A/usage-link/2"])
        self.assertEqual([p["label"] for p in result["positions"].values()], ["～乙", "丙", "丁"])
        self.assertEqual(result["positions"]["A/usage-link/1"]["targetReferenceIDs"], [])
        self.assertEqual(result["positions"]["A/usage-link/2"]["targetReferenceIDs"], ["D"])
        for change in [dict(sha256="0"*64), dict(field="title"), dict(quotePosition=-1),
                       dict(quotePosition=0), dict(quotePosition=True), dict(targets=["B"]),
                       dict(targets=["B", None, "C"]), dict(targets=["B", None, "missing"])]:
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "NINJAL usage"):
                self.graph(usage=dict(review, lists={"A": dict(pin, **change)}))

    def test_dictionary_terms_keep_shared_senses_and_unresolved_labels(self):
        for binding in self.registry["bindings"]:
            binding["references"].append("wiktionary:w")
        self.registry["bindings"].append({"ruleID": "c", "ruleVersion": 3, "references": ["wiktionary:x"]})
        records = {"wiktionary:w": {"title": "甲"}, "wiktionary:x": {"title": "乙"}}
        links = [dict(origin="wiktionary:w", kind="synonym", position=i, label=label, sourceLine=8,
                      reviewedAt="2026-12-12", targets=["wiktionary:x"] if i == 0 else [])
                 for i, label in enumerate(["乙", "丙"])]
        graph = self.graph(wiktionary=({"id": "wiktionary"}, records, links))
        summary = summarize(graph, "synonym")
        self.assertEqual(summary["directedPairs"], 2)
        self.assertEqual(summary["unresolvedPositions"], 1)
        self.assertEqual(set(lookup(graph, "c", "synonym")["incoming"]["neighbors"]), {"a", "b"})
        self.assertEqual(lookup(graph, "a", "synonym")["outgoing"]["withoutNeighbor"], ["wiktionary:w/synonym/1"])
        self.assertEqual(index_references(graph)("wiktionary:x")["incoming"], ["wiktionary:w/synonym/0"])
        links[0]["targets"] = ["takoboto:1"]
        with self.assertRaisesRegex(ValueError, "endpoint"):
            self.graph(wiktionary=({"id": "wiktionary"}, records, links))

    def test_separate_credits_and_repeated_directed_positions(self):
        graph = self.graph()
        self.assertEqual(graph["sources"]["takoboto"]["attributionURL"], "credit")
        self.assertEqual(graph["sources"]["ninjal"]["licenseID"], "CC-BY-4.0")
        self.assertNotIn("EXCLUDED", str(graph))
        self.assertEqual(graph["rules"]["a"]["incoming"], [])
        self.assertEqual(graph["rules"]["b"]["outgoing"], [])
        self.assertEqual(graph["rules"]["b"]["incoming"],
                         ["takoboto:1/related/2", "takoboto:1/related/5", "A/similar/0"])

    def test_group_order_and_unbound_targets_survive_without_guessing(self):
        graph = self.graph()
        self.assertEqual(graph["rules"]["c"]["incoming"], ["A/similar/0"])
        self.assertEqual(graph["positions"]["A/similar/0"]["targetReferenceIDs"], ["C", "B"])
        self.assertEqual(graph["positions"]["A/contrasting/0"]["targetReferenceIDs"], [])
        self.assertEqual(graph["positions"]["A/contrasting/0"]["candidateReferenceIDs"], ["B", "C"])
        self.assertEqual(graph["positions"]["A/similar/1"]["targetReferenceIDs"], ["D"])
        self.assertEqual(graph["references"]["D"]["bindings"], [])

    def test_rejects_cross_source_targets_duplicate_positions_and_stale_bindings(self):
        self.entries[0]["relationships"][0]["targetReferenceIDs"].append("takoboto:1")
        with self.assertRaisesRegex(ValueError, "endpoint"):
            self.graph()
        self.entries[0]["relationships"][0]["targetReferenceIDs"].pop()
        self.links.append(self.links[0])
        with self.assertRaisesRegex(ValueError, "position"):
            self.graph()
        self.links.pop()
        self.entries[0]["bindings"][0]["ruleVersion"] += 1
        with self.assertRaisesRegex(ValueError, "binding"):
            self.graph()

    def test_lookup_preserves_publisher_evidence_without_promoting_candidates(self):
        graph = self.graph()
        result = lookup(graph, "a")
        self.assertEqual(result["lesson"]["variant"], 1)
        self.assertEqual(result["outgoing"]["neighbors"]["b"]["positions"],
                         ["takoboto:1/related/2", "takoboto:1/related/5", "A/similar/0"])
        self.assertEqual(result["outgoing"]["neighbors"]["c"]["positions"], ["A/similar/0"])
        self.assertEqual(result["outgoing"]["withoutNeighbor"], ["A/contrasting/0", "A/similar/1"])
        self.assertEqual(result["incoming"], {"neighbors": {}, "withoutNeighbor": []})
        self.assertEqual(result["sources"], graph["sources"])
        contrast = lookup(graph, "a", "contrasting")
        self.assertEqual(set(contrast["sources"]), {"ninjal"})
        self.assertEqual(set(contrast["references"]), {"A", "B", "C"})
        self.assertEqual(list(contrast["positions"]), ["A/contrasting/0"])
        self.assertFalse(contrast["outgoing"]["neighbors"])

    def test_citation_groups_keep_unbound_lists_and_only_confirmed_members(self):
        self.entries[3]["relationships"] = [
            dict(self.entries[0]["relationships"][2], position=i, targetReferenceID=ref,
                 candidateReferenceIDs=[ref] if ref else ["C"])
            for i, ref in enumerate(["A", "B", "B", None, "D"])
        ]
        graph = self.graph()
        query = index_citation_groups(graph)
        result = query("a")
        group, = result["groups"]
        self.assertEqual(group["originReferenceID"], "D")
        self.assertEqual(group["targets"], {"A": ["D/similar/0"], "B": ["D/similar/1", "D/similar/2"]})
        self.assertEqual(group["positions"], [f"D/similar/{i}" for i in range(5)])
        self.assertEqual(set(result["lessons"]), {"a", "b"})
        self.assertEqual(result["sources"]["ninjal"]["licenseID"], "CC-BY-4.0")
        self.assertIn("C", result["references"])
        self.assertEqual(query("a", "contrasting")["groups"], [])
        self.assertEqual(query("c")["groups"][0]["targets"], {"C": ["A/similar/0"], "B": ["A/similar/0"]})
        with self.assertRaisesRegex(ValueError, "Unknown lesson"):
            query("missing")
        graph["rules"]["b"]["ruleVersion"] += 1
        with self.assertRaisesRegex(ValueError, "Stale"):
            query("a")

    def test_citation_groups_do_not_merge_notes_or_count_one_shared_target_twice(self):
        graph = self.graph()
        link = {"originReferenceID": "D", "kind": "note-link", "notePosition": 0,
                "targetReferenceIDs": ["C"]}
        graph["positions"] = {"one": link, "two": dict(link, notePosition=1, targetReferenceIDs=["A"])}
        self.assertFalse(index_citation_groups(graph)("b")["groups"])
        graph["positions"]["two"]["notePosition"] = 0
        group, = index_citation_groups(graph)("b")["groups"]
        self.assertEqual(group["notePosition"], 0)
        self.assertEqual(group["positions"], ["one", "two"])
        link["notePosition"] = None
        with self.assertRaisesRegex(ValueError, "scope"):
            index_citation_groups(graph)

    def test_reference_lookup_includes_unbound_senses_but_not_candidate_backlinks(self):
        graph = self.graph()
        query = index_references(graph)
        self.assertEqual(query("D")["incoming"], ["A/similar/1"])
        self.assertEqual(query("B")["incoming"], ["A/similar/0"])
        self.assertEqual(query("D", "contrasting")["references"], {"D": graph["references"]["D"]})
        self.assertEqual(query("D", "contrasting")["sources"], {"ninjal": graph["sources"]["ninjal"]})
        result = query("A", "contrasting")
        self.assertEqual(result["outgoing"], ["A/contrasting/0"])
        self.assertEqual(set(result["references"]), {"A", "B", "C"})
        with self.assertRaisesRegex(ValueError, "Unknown graph reference"):
            query("absent")

    def test_lookup_keeps_incoming_direction_and_self_positions(self):
        self.entries[1]["bindings"].append({"ruleID": "a", "ruleVersion": 1})
        graph = self.graph()
        result = lookup(graph, "b", "similar")
        self.assertEqual(result["incoming"]["neighbors"]["a"]["positions"], ["A/similar/0"])
        self.assertFalse(result["outgoing"]["neighbors"])
        result = lookup(graph, "a", "similar")
        self.assertNotIn("a", result["outgoing"]["neighbors"])
        self.assertEqual(result["incoming"]["withoutNeighbor"], ["A/similar/0"])
        self.assertEqual(result["outgoing"]["neighbors"]["b"]["variant"], 2)

    def test_summary_counts_repetitions_groups_and_isolated_lessons(self):
        graph = self.graph(self.history())
        # The same pair appears in two current links, a group, a historical
        # declaration and two note links. The group also reaches lesson c.
        self.assertEqual(summarize(graph), {
            "rules": 3, "positions": 9, "unresolvedPositions": 2, "positionsBetweenLessons": 6,
            "directedPairs": 2, "rulesWithOutgoing": 1, "rulesWithIncoming": 2,
            "rulesWithNeighbors": 3, "isolatedRuleIDs": [],
        })
        self.assertEqual(summarize(graph, "related")["isolatedRuleIDs"], ["c"])
        self.assertEqual(summarize(graph, "contrasting")["isolatedRuleIDs"], ["a", "b", "c"])
        self.assertEqual(summarize(graph, "similar")["positionsBetweenLessons"], 1)
        self.assertEqual(summarize(graph, "similar")["unresolvedPositions"], 0)
        with self.assertRaisesRegex(ValueError, "version"):
            summarize({"schemaVersion": 2})

    def test_summary_ignores_links_within_one_lesson(self):
        for entry in self.entries[1:3]:
            entry["bindings"] = [{"ruleID": "a", "ruleVersion": 1}]
        result = summarize(self.graph(), "similar")
        self.assertEqual(result["directedPairs"], 0)
        self.assertEqual(result["positionsBetweenLessons"], 0)
        self.assertEqual(result["isolatedRuleIDs"], ["a", "b", "c"])

    def test_lookup_rejects_unknown_lessons_and_graph_versions(self):
        with self.assertRaisesRegex(ValueError, "Unknown lesson"):
            lookup(self.graph(), "missing")
        with self.assertRaisesRegex(ValueError, "version"):
            lookup({"schemaVersion": 2}, "a")

    def history(self):
        self.registry["sources"][0]["release"] = {"tag": "test"}

        def capture(key, number, rule):
            return {
                "captureKey": key, "sourceEntryID": number, "label": key, "title": "甲",
                "collection": "latest-indexed", "pageEntryPosition": 0, "sourceURL": "original",
                "archiveURL": "replay", "archiveTimestamp": "20210101000000", "credits": "entry",
                "sourceSectionsComplete": True, "omittedSections": [], "omittedNoteLinkCount": 0,
                "damagedTitle": False, "damagedLabel": False, "notes": [{"text": "EXCLUDED"}],
                "currentBinding": {"entryID": number, "ruleID": rule, "ruleVersion": number,
                                   "referenceID": f"takoboto:{number}"},
                "relationships": [], "noteLinks": [],
            }
        a, b = capture("one", 1, "a"), capture("two", 2, "b")
        link = {"targetLabel": "two", "targetCaptureKey": "two", "targetBinding": b["currentBinding"],
                "position": 0, "credits": "contributor"}
        a["noteLinks"] = [dict(link, notePosition=n) for n in (0, 3)]
        a["relationships"] = [dict(link, annotation="EXCLUDED"),
                              dict(link, position=1, targetCaptureKey=None, targetBinding=None, targetLabel="missing")]
        return {"source": {"id": "jgram-wayback", "release": {"tag": "test"}, "modifications": "Selected."},
                "captures": [a, b]}

    def test_preserves_note_local_positions_and_keeps_archived_relations_separate(self):
        graph = self.graph(self.history())
        view = lookup(graph, "a", "note-link")
        self.assertEqual(view["outgoing"]["neighbors"]["b"]["positions"],
                         ["jgram-wayback:one/note-link/0/0", "jgram-wayback:one/note-link/3/0"])
        self.assertEqual(list(view["sources"]), ["jgram-wayback"])
        self.assertEqual(view["references"]["jgram-wayback:one"]["archiveURL"], "replay")
        self.assertEqual(view["positions"]["jgram-wayback:one/note-link/3/0"]["credits"], "contributor")
        self.assertNotIn("EXCLUDED", str(graph))
        self.assertEqual(lookup(graph, "b", "archived-related")["incoming"]["neighbors"]["a"]["positions"],
                         ["jgram-wayback:one/archived-related/0"])
        self.assertEqual(lookup(graph, "a", "archived-related")["outgoing"]["withoutNeighbor"],
                         ["jgram-wayback:one/archived-related/1"])

    def test_annotation_review_is_specific_to_capture_position_and_both_lessons(self):
        with self.assertRaisesRegex(ValueError, "requires --jgram-archive"):
            build_graph(None, include_annotations=True)
        history = self.history()
        link = history["captures"][0]["relationships"][0]
        text = "two　(甲) [contributor]"
        link.update(annotation=text, annotationOmitted=False)
        plain = self.graph(history)
        review = {"positions": {"one/0": [1, 2]}, "reviewedAt": "2026-12-12"}
        graph = self.graph(history, annotations=review)
        self.assertEqual(plain["rules"], graph["rules"])
        self.assertNotIn(text, str(plain))
        for rule in ["a", "b"]:
            view = lookup(graph, rule, "archived-related")
            hit = view["positions"]["jgram-wayback:one/archived-related/0"]
            self.assertEqual(hit["annotation"], text)
            self.assertEqual(hit["annotationReviewedAt"], review["reviewedAt"])
            self.assertEqual(hit["credits"], "contributor")
        self.assertNotIn("EXCLUDED", str(graph))
        self.assertNotIn(text, str(lookup(graph, "a", "note-link")))
        for positions in [{"one/0": [2, 1]}, {"one/7": [1, 2]}, {"two/0": [1, 2]}]:
            with self.assertRaisesRegex(ValueError, "reviewed JGram"):
                self.graph(history, annotations=dict(review, positions=positions))
        for fields in [dict(credits=""), dict(credits="someone else"), dict(annotationOmitted=True),
                       dict(annotation=None), dict(annotation="\ufffd" + text), dict(annotation="<a>" + text)]:
            history["captures"][0]["relationships"][0] = dict(link, **fields)
            with self.assertRaisesRegex(ValueError, "Invalid reviewed"):
                self.graph(history, annotations=review)

    def test_parallel_declaration_keeps_its_original_label_and_current_destination(self):
        history = self.history()
        a, b = history["captures"]
        proof = {"via": "parallel-declaration", "reviewedAt": "2026-12-12", "captureKey": "one",
                 "archiveURL": a["archiveURL"], "sourceURL": a["sourceURL"], "targetLabel": "two",
                 "position": 0, "currentPosition": 5}
        old = dict(a["relationships"][0], targetLabel="乙", targetCaptureKey=None, targetBindingEvidence=proof)
        history["captures"].append(dict(a, captureKey="backup", collection="archivebot-2015-02",
                                        relationships=[old], noteLinks=[]))
        graph = self.graph(history)
        view = lookup(graph, "b", "archived-related")
        key = "jgram-wayback:backup/archived-related/0"
        self.assertEqual(view["positions"][key]["targetReferenceIDs"], ["takoboto:2"])
        self.assertEqual(view["positions"][key]["targetLabel"], "乙")
        self.assertEqual(view["positions"][key]["targetBindingEvidence"], proof)
        for changes in [dict(captureKey="missing"), dict(archiveURL="other"), dict(position=7),
                        dict(targetLabel="other"), dict(currentPosition=4)]:
            old["targetBindingEvidence"] = dict(proof, **changes)
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.graph(history)

    def test_rename_evidence_travels_with_archived_references(self):
        history = self.history()
        proof = {"via": "shared-example", "exampleID": 7, "reviewedAt": "2026-12-12"}
        history["captures"][1]["bindingEvidence"] = proof
        view = lookup(self.graph(history), "a", "archived-related")
        self.assertEqual(view["references"]["jgram-wayback:two"]["bindingEvidence"], proof)
        self.assertNotIn("bindingEvidence", view["references"]["jgram-wayback:one"])

    def test_discussion_links_preserve_comment_positions_and_do_not_replace_notes(self):
        with self.assertRaisesRegex(ValueError, "requires --jgram-archive"):
            build_graph(None, include_comment_links=True)
        h = self.history()
        a, b = h["captures"]
        a.update(commentLinks=[], omittedCommentLinkCount=1, samePageCommentLinkCount=2)
        for n in [0, 1]:
            a["commentLinks"].append(dict(commentPosition=n, position=0, targetLabel="two",
                                          targetCaptureKey="two", targetBinding=b["currentBinding"],
                                          targetPageURL="http://jgram.org/pages/viewOne.php?tagE=two",
                                          credits="writer", body="EXCLUDED"))
        graph = self.graph(h)
        view = lookup(graph, "b", "comment-link")
        keys = [f"jgram-wayback:one/comment-link/{n}/0" for n in (0, 1)]
        self.assertEqual(view["incoming"]["neighbors"]["a"]["positions"], keys)
        self.assertEqual(view["positions"][keys[1]]["credits"], "writer")
        self.assertEqual(view["references"]["jgram-wayback:one"]["samePageCommentLinkCount"], 2)
        self.assertEqual(summarize(graph, "note-link")["positions"], 2)
        self.assertNotIn("EXCLUDED", str(graph))
        for changes in (dict(credits=""), dict(targetLabel="one"), dict(commentPosition=-1),
                        dict(commentPosition=1), dict(targetPageURL="https://example.org")):
            original = a["commentLinks"][0]
            a["commentLinks"][0] = {**original, **changes}
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.graph(h)
            a["commentLinks"][0] = original

    def test_current_binding_without_replay_keeps_both_credits(self):
        history = self.history()
        history["captures"][0]["relationships"][0]["targetCaptureKey"] = None
        history["captures"][1]["damagedTitle"] = True
        graph = self.graph(history)
        self.assertIsNone(graph["references"]["jgram-wayback:two"]["title"])
        view = lookup(graph, "b", "archived-related")
        self.assertEqual(set(view["sources"]), {"takoboto", "jgram-wayback"})
        self.assertEqual(set(view["references"]), {"jgram-wayback:one", "takoboto:2"})
        self.assertEqual(set(view["incoming"]["neighbors"]), {"a"})

    def test_refuses_cross_collection_links_and_stale_history(self):
        history = self.history()
        history["captures"][1]["collection"] = "archivebot-2015-02"
        with self.assertRaisesRegex(ValueError, "destination"):
            self.graph(history)
        history = self.history()
        history["captures"][0]["currentBinding"]["ruleVersion"] += 1
        with self.assertRaisesRegex(ValueError, "lesson binding"):
            self.graph(history)
        history = self.history()
        history["source"]["release"]["tag"] = "other"
        with self.assertRaisesRegex(ValueError, "release"):
            self.graph(history)
