import hashlib
import json
import unittest

from build_relationship_graph import build_graph
from content import ROOT, load_registry
from wiktionary_relationships import (
    REVIEW_SHA256, SEE_ALSO_SHA256, extract, parse_terms, see_also_links, sense_digest, usage_mentions, usage_review,
)


class DictionaryRelationships(unittest.TestCase):
    def test_review_pins_every_endpoint_and_keeps_broader_senses_unresolved(self):
        raw = (ROOT / "references/wiktionary-relationships.json").read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), REVIEW_SHA256)
        review = json.loads(raw)
        groups = review["groups"]
        used = set(groups) | {target for group in groups.values() for target in group["targets"] if target}
        self.assertEqual(used, set(review["senses"]))
        registry = load_registry(ROOT / "references/registry.json")
        refs = {r["id"]: r for r in registry["references"] if r["sourceID"] == review["sourceID"]}
        for key, pin in review["senses"].items():
            self.assertEqual(sense_digest(refs[key]), pin, key)
        self.assertEqual(groups["wiktionary:ja-ha-topic"]["targets"], [None])
        self.assertEqual(groups["wiktionary:ja-niyotte-agent"]["targets"], [None])
        self.assertEqual(groups["wiktionary:ja-keredomo-contrast"]["targets"], ["wiktionary:ja-ga-but"])
        self.assertEqual(groups["wiktionary:ja-ga-but"]["targets"], ["wiktionary:ja-keredomo-contrast"])

    def test_see_also_review_preserves_order_and_rejects_unconfirmed_links(self):
        with self.assertRaisesRegex(ValueError, "requires --wiktionary-cache"):
            build_graph(None, include_wiktionary_see_also=True)
        raw = (ROOT / "references/wiktionary-see-also.json").read_bytes()
        self.assertEqual(hashlib.sha256(raw).hexdigest(), SEE_ALSO_SHA256)
        review = json.loads(raw)
        registry = load_registry(ROOT / "references/registry.json")
        refs = {ref["id"]: ref for ref in registry["references"]}
        for key, pin in review["senses"].items():
            self.assertEqual(sense_digest(refs[key]), pin, key)

        a, b = "wiktionary:ja-kai-question", "wiktionary:ja-dai-question"
        template = "==Japanese==\n===Etymology 1===\n====Particle====\n# A\n"
        texts = {
            a: template + "=====See also=====\n* {{ja-r|だい}}\n* {{ja-r|わい}}\n",
            b: template + "====See also====\n* {{ja-r|かい}}\n",
        }
        pair = {**review, "senses": {a: review["senses"][a], b: review["senses"][b]},
                "sections": {a: {"headingLine": 5, "terms": [
                    {"label": "だい", "line": 6, "target": b}, {"label": "わい", "line": 7, "target": None},
                ]}, b: {"headingLine": 5, "terms": [{"label": "かい", "line": 6, "target": a}]}}}
        self.assertEqual([link["targets"] for link in see_also_links(refs, texts, pair)], [[b], [], [a]])
        with self.assertRaisesRegex(ValueError, "heading"):
            see_also_links(refs, {**texts, a: texts[a].replace("See also", "Usage notes")}, pair)
        shifted = {**pair, "sections": {**pair["sections"], a: {**pair["sections"][a], "headingLine": 6}}}
        with self.assertRaisesRegex(ValueError, "heading"):
            see_also_links(refs, {**texts, a: texts[a].replace("=====\n*", "=====\n\n*", 1)}, shifted)
        with self.assertRaisesRegex(ValueError, "scope"):
            see_also_links(refs, {**texts, b: template + "====Noun====\n====See also====\n* {{ja-r|かい}}\n"},
                           {**pair, "sections": {**pair["sections"], b: {**pair["sections"][b], "headingLine": 6}}})
        with self.assertRaisesRegex(ValueError, "Changed"):
            see_also_links(refs, {**texts, a: texts[a].replace("わい", "ない")}, pair)
        pair["sections"][b]["terms"][0]["target"] = None
        with self.assertRaisesRegex(ValueError, "reciprocal"):
            see_also_links(refs, texts, pair)

    def test_usage_requires_a_pinned_cache_and_reviewed_senses(self):
        with self.assertRaisesRegex(ValueError, "requires --wiktionary-cache"):
            build_graph(None, include_wiktionary_usage=True)
        registry = load_registry(ROOT / "references/registry.json")
        review = usage_review(ROOT, registry)
        origin = "wiktionary:ja-kiri-only"
        target = review["notes"][origin]["mentions"][0]["target"]
        self.assertEqual(target, "wiktionary:ja-dake-limit")
        refs = {r["id"]: r for r in registry["references"]}
        refs[target]["selector"]["definitionPath"] = [99]
        with self.assertRaisesRegex(ValueError, "Changed Wiktionary usage sense"):
            usage_review(ROOT, registry)
        refs[origin]["selector"].pop("usageLines")
        with self.assertRaisesRegex(ValueError, "Unselected"):
            usage_review(ROOT, registry)

    def test_usage_keeps_each_span_in_order_and_rejects_stale_context(self):
        text = "A 𠮷 乙 and 丙."
        body = "==Japanese==\n===Particle===\n# A\n====Usage notes====\n* " + text
        refs = {"a": {"selector": {"sectionPath": ["Japanese", "Particle"], "usageLines": [5]}},
                "b": {"pageTitle": "乙"}, "c": {"pageTitle": "丙"}}
        spans = [{"start": text.index("乙"), "target": "b"}, {"start": text.index("丙"), "target": "c"}]
        pin = {"line": 5, "sha256": hashlib.sha256(text.encode()).hexdigest(), "mentions": spans}

        def extract_note(**changes):
            review = {"reviewedAt": "2026-12-25", "notes": {"a": {**pin, **changes}}}
            return list(usage_mentions(refs, {"a": body}, review))

        (origin, note, links), = extract_note()
        self.assertEqual(origin, "a")
        self.assertEqual(note["text"], text)
        self.assertEqual([(p["label"], p["mentionStart"], p["sourceLine"], p["targets"]) for p in links],
                         [("乙", 4, 5, ["b"]), ("丙", 10, 5, ["c"])])
        for change in [dict(sha256="a"*64), dict(line=4), dict(mentions=spans[::-1]),
                       dict(mentions=[spans[0], spans[0]]), dict(mentions=[dict(start=5, target="b")]),
                       dict(mentions=[dict(start=True, target="c")]), dict(mentions=[dict(start=4, target="a")])]:
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "Wiktionary usage"):
                extract_note(**change)

    def test_term_order_readings_and_qualifiers(self):
        self.assertEqual(parse_terms("#: {{syn|ja|甲<tr:a>|乙|tr2=b|pos2=formal|q1=dialectal}}", 1, "synonym"),
                         [{"label": "甲", "romanization": "a", "qualifier": "dialectal"},
                          {"label": "乙", "romanization": "b", "register": "formal"}])
        self.assertEqual(parse_terms("##: {{synonyms|ja|{{ja-r|甲|こう}}|{{ja-r|へ|rom=e}}}}", 2, "synonym"),
                         [{"label": "甲", "reading": "こう"}, {"label": "へ", "romanization": "e"}])
        self.assertEqual(parse_terms("#: {{antonyms|ja|乙|t1=[[one]], [[two]]}}", 1, "antonym"),
                         [{"label": "乙", "gloss": "one, two"}])

    def test_rejects_unsupported_or_wrongly_scoped_fields(self):
        for part in ["甲|tr2=a", "甲<tr:a>|tr=b", "甲|q1={{other}}", "甲|q1=one|q1=two",
                     "甲|q1=<div>", "甲|unknown=b", "[[甲]]", "甲|"]:
            with self.subTest(part=part), self.assertRaises(ValueError):
                parse_terms("#: {{syn|ja|" + part + "}}", 1, "synonym")
        for line in ("##: {{syn|ja|甲}}", "#: {{syn|en|甲}}", "#: {{ant|ja|甲}}", "#* {{syn|ja|甲}}"):
            with self.subTest(line=line), self.assertRaises(ValueError):
                parse_terms(line, 1, "synonym")

    def test_only_the_exact_sense_and_complete_list_are_accepted(self):
        text = "==Japanese==\n===Particle===\n# one\n#: {{syn|ja|甲|乙}}\n# two\n#: {{syn|ja|丙}}"
        selector = {"sectionPath": ["Japanese", "Particle"], "definitionPath": [1]}
        ref = dict(id="w", selector=selector, revision=1, pageID=2, pageTitle="丁", wikitextSHA256="0" * 64)
        data = [[label, None, None, None, None, None] for label in ["甲", "乙"]]
        digest = hashlib.sha256(json.dumps(data, ensure_ascii=False, separators=(",", ":")).encode()).hexdigest()
        group = dict(line=4, kind="synonym", targets=[None, "y"], termsSHA256=digest)
        self.assertEqual(extract(ref, text, group), [{"label": "甲"}, {"label": "乙"}])
        other = dict(ref, selector={**selector, "definitionPath": [2]})
        self.assertNotEqual(sense_digest(ref), sense_digest(other))
        for r, t, g in [(other, text, group), (ref, text, dict(group, line=6)),
                        (ref, text, dict(group, targets=["y"])), (ref, text.replace("甲|乙", "乙|甲"), group),
                        (ref, text.replace("甲|乙", "甲|乙|q2=rare"), group)]:
            with self.assertRaises(ValueError):
                extract(r, t, g)
