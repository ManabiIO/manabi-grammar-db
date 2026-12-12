import unittest
from copy import deepcopy

from build_lesson_sources import project


class LessonSourceTests(unittest.TestCase):
    def setUp(self):
        self.rows = [("ja", rule, 1, {"ruleID": rule, "ruleVersion": 3}) for rule in ("a", "b")]
        self.keys = ["wiktionary:x", "ninjal:y"]
        self.registry = {
            "sources": [{"id": s, "licenseID": s} for s in ("ninjal", "wiktionary")],
            "references": [{"id": key, "sourceID": key.split(":")[0], "contentLanguage": lang}
                           for key, lang in zip(self.keys, ("en", "ja"))],
            "bindings": [{**row, "readerLanguage": "en", "references": self.keys} for *_, row in self.rows],
        }
        self.catalogs = [{"schemaVersion": 1, "source": dict(s)} for s in self.registry["sources"]]
        self.catalogs[0]["entries"] = [
            {"referenceID": self.keys[1], "bindings": [r.copy() for *_, r in self.rows],
             "formations": ["raw"], "formationSegments": [[]], "relationships": [{}]},
            {"referenceID": "ninjal:unbound", "bindings": []},
        ]
        self.catalogs[1]["entries"] = [{**r, "referenceID": self.keys[0], "excerpt": "x"} for *_, r in self.rows]

    def test_shared_sources_and_reader_order(self):
        result = project(self.registry, self.rows, self.catalogs)
        self.assertEqual(set(result["entries"]), set(self.keys))
        self.assertEqual(result["lessons"]["b"]["references"], self.keys)
        self.assertEqual(result["entries"]["ninjal:y"], {
            "referenceID": "ninjal:y", "sourceID": "ninjal", "contentLanguage": "ja", "formationSegments": [[]]})

    def test_reject_incomplete_or_conflicting_projection(self):
        for mutate in (
            lambda c: c.pop(),
            lambda c: c.append(c[0]),
            lambda c: c[0]["source"].update(licenseID="changed"),
            lambda c: c[0]["entries"][0]["bindings"].pop(),
            lambda c: c[1]["entries"].append(c[1]["entries"][0]),
            lambda c: c[1]["entries"][0].update(ruleVersion=1),
            lambda c: c[1]["entries"][0].update(excerpt="different"),
            lambda c: c[1]["entries"][0].update(contentLanguage="ja"),
        ):
            catalogs = deepcopy(self.catalogs)
            mutate(catalogs)
            with self.assertRaises(ValueError):
                project(self.registry, self.rows, catalogs)
        with self.assertRaisesRegex(ValueError, "Every current lesson"):
            project(self.registry, self.rows[:-1], self.catalogs)
