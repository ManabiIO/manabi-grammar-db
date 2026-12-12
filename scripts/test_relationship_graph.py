import unittest

from build_relationship_graph import index_graph


class RelationshipGraphTests(unittest.TestCase):
    def setUp(self):
        self.rows = [("ja", "甲", n, {"ruleID": key, "ruleVersion": n})
                     for n, key in enumerate(("a", "b", "c"), 1)]
        self.registry = {
            "sources": [{"id": "takoboto", "licenseID": "CC-BY-SA-2.0"}],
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

    def graph(self):
        catalog = {"source": {"id": "ninjal", "licenseID": "CC-BY-4.0"}, "entries": self.entries}
        return index_graph(self.rows, self.links, self.registry, catalog)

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
