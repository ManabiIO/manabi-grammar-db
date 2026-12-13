import hashlib
import json
import unittest

from content import ROOT, load_registry
from wiktionary_relationships import REVIEW_SHA256, extract, parse_terms, sense_digest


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
