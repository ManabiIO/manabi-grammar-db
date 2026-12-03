from __future__ import annotations

import copy
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from content import ROOT, entry_identity, load_yaml, parse_markdown_sections
from validate_meaning_evidence import validate


class MeaningEvidenceTests(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory(prefix="meaning-evidence-")
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.grammar = self.root / "grammar-ja"
        self.grammar.mkdir()
        self.path = self.grammar / "猫.en.md"
        self.yaml_path = self.grammar / "猫.yaml"
        self.source_url = "https://example.org/grammar"
        self.yaml_path.write_text(
            "ruleID: grammar.ja.cat\nruleVersion: 1\nexamples: []\n", encoding="utf-8"
        )
        self.write_meaning(
            f"# 猫\n\n## Meaning\n\nCats are nouns. [Source](<{self.source_url}>) — "
            "Supports the noun classification.\n"
        )
        (self.root / "references").mkdir()
        (self.root / "references/registry.json").write_text(
            json.dumps({"schemaVersion": 1, "references": [], "bindings": []}),
            encoding="utf-8",
        )
        self.record = {
            "path": "grammar-ja/猫.en.md",
            "ruleID": "grammar.ja.cat",
            "status": "partial",
            "uncovered": "Other nuance is not reviewed.",
            "exampleProvenance": "No example provenance is recorded.",
            "meaningSHA256": self.meaning_hash(),
            "sources": [
                {
                    "id": "example:grammar",
                    "kind": "independent",
                    "label": "Example source",
                    "url": self.source_url,
                    "scope": "Supports the noun classification.",
                }
            ],
        }

    def write_meaning(self, text: str):
        self.path.write_text(text, encoding="utf-8")

    def meaning_hash(self):
        sections = parse_markdown_sections(self.path.read_text(encoding="utf-8"), "猫", self.path)
        return hashlib.sha256(sections["Meaning"].encode("utf-8")).hexdigest()

    def manifest(self, records=None):
        return {"schemaVersion": 1, "entries": records if records is not None else [self.record]}

    def test_one_valid_cited_meaning_is_sufficient_and_new_entries_are_allowed(self):
        self.assertEqual(validate(self.root, manifest_data=self.manifest()), [])

    def test_editing_a_meaning_requires_evidence_review(self):
        self.write_meaning(self.path.read_text() + "\nA new statement.\n")
        errors = validate(self.root, manifest_data=self.manifest())
        self.assertTrue(any("Meaning changed" in error for error in errors), errors)

    def test_missing_inventory_record_fails(self):
        errors = validate(self.root, manifest_data=self.manifest(records=[]))
        self.assertTrue(any("missing evidence inventory record" in error for error in errors), errors)

    def test_bound_reference_must_belong_to_the_yaml_rule(self):
        registry = {
            "schemaVersion": 1,
            "references": [
                {"id": "takoboto:42", "sourceID": "takoboto", "sourceURL": self.source_url}
            ],
            "bindings": [{"readerLanguage": "en", "ruleID": "grammar.ja.other", "references": ["takoboto:42"]}],
        }
        (self.root / "references/registry.json").write_text(json.dumps(registry), encoding="utf-8")
        record = copy.deepcopy(self.record)
        record["sources"][0].update(id="takoboto:42", kind="bound")
        errors = validate(self.root, manifest_data=self.manifest([record]))
        self.assertTrue(any("not bound to this ruleID" in error for error in errors), errors)

    def test_source_url_must_be_linked_and_match_registered_identity(self):
        registry = {
            "schemaVersion": 1,
            "references": [
                {"id": "takoboto:42", "sourceID": "takoboto", "sourceURL": "https://example.org/expected"}
            ],
            "bindings": [{"readerLanguage": "en", "ruleID": "grammar.ja.cat", "references": ["takoboto:42"]}],
        }
        (self.root / "references/registry.json").write_text(json.dumps(registry), encoding="utf-8")
        record = copy.deepcopy(self.record)
        record["sources"][0].update(id="takoboto:42", kind="bound")
        errors = validate(self.root, manifest_data=self.manifest([record]))
        self.assertTrue(any("disagrees with registry" in error for error in errors), errors)

    def test_markdown_code_link_does_not_satisfy_source_citation(self):
        self.write_meaning(
            "# 猫\n\n## Meaning\n\nCats are nouns.\n\n```markdown\n"
            f"[Source]({self.source_url})\n```\n"
        )
        self.record["meaningSHA256"] = self.meaning_hash()
        errors = validate(self.root, manifest_data=self.manifest())
        self.assertTrue(any("not a Markdown link in Meaning" in error for error in errors), errors)

    def test_inventory_rule_id_must_match_filename_bound_yaml(self):
        self.record["ruleID"] = "grammar.ja.other"
        errors = validate(self.root, manifest_data=self.manifest())
        self.assertTrue(any("does not match its filename-bound YAML" in error for error in errors), errors)

    def test_example_attribution_cannot_satisfy_a_bound_grammar_source(self):
        registry = {
            "schemaVersion": 1,
            "references": [
                {"id": "takoboto:42", "sourceID": "takoboto", "sourceURL": self.source_url}
            ],
            "bindings": [{"readerLanguage": "en", "ruleID": "grammar.ja.cat", "references": ["takoboto:42"]}],
        }
        (self.root / "references/registry.json").write_text(json.dumps(registry), encoding="utf-8")
        self.record["exampleAttributions"] = [{
            "id": "takoboto:42",
            "kind": "attribution",
            "label": "Example attribution only",
            "url": self.source_url,
            "scope": "Supports the noun classification.",
        }]
        errors = validate(self.root, manifest_data=self.manifest())
        self.assertTrue(any("bound reference is missing" in error for error in errors), errors)

    def test_malformed_example_attribution_rows_are_reported(self):
        self.record["exampleAttributions"] = ["not an attribution object"]
        errors = validate(self.root, manifest_data=self.manifest())
        self.assertTrue(any("example attribution records must be objects" in error for error in errors), errors)

    def test_particle_example_provenance_matches_canonical_bilingual_examples(self):
        manifest = json.loads((ROOT / "docs/meaning-evidence.json").read_text(encoding="utf-8"))
        records = {item["path"]: item for item in manifest["entries"]}
        expected = {
            "grammar-ja/が.en.md": (
                "雨が降っている。", "It is raining.",
                ("sentence 5212", "sentence 1862", "sent_24c2410e9f3c23b749e12fb5bcc2cc7b",
                 "tr_6e59df47eccd14775a059c62341e1b54", "direct-link",
                 "Tatoeba contributors, sentence 5212 (current owner: bunbuku)",
                 "Tatoeba contributors, sentence 1862 (current owner: CK)",
                 "https://tatoeba.org/en/sentences/show/5212",
                 "https://tatoeba.org/en/sentences/show/1862",
                 "CC-BY-2.0-FR", "https://creativecommons.org/licenses/by/2.0/fr/",
                 "33b0aa88594044c8f9c7098ec848cd09d015d617de780bfa288380b1dc735aa3",
                 "000000.jsonl line 486",
                 "5bfe7943cf12cf14379aa95a12b44abee71fef24b162daea26c60aa97c1b0e8b"),
            ),
            "grammar-ja/は.en.md": (
                "これはペンです。", "This is a pen.",
                ("sentence 11600418", "sentence 55842", "sent_0332e9fa1b0c3a5262a410c5b94986d8",
                 "tr_cdf7d114f95ce04d3715e5edc8f01acd", "direct-link",
                 "Tatoeba contributors, sentence 11600418 (current owner: KK_kaku_)",
                 "Tatoeba contributors, sentence 55842 (current owner: CK)",
                 "https://tatoeba.org/en/sentences/show/11600418",
                 "https://tatoeba.org/en/sentences/show/55842",
                 "CC-BY-2.0-FR", "https://creativecommons.org/licenses/by/2.0/fr/",
                 "33b0aa88594044c8f9c7098ec848cd09d015d617de780bfa288380b1dc735aa3",
                 "000465.jsonl line 488",
                 "9cecc655e0791fd4c5d746a7caacfa0a37176345a860b20f83f8af470e3c1aca"),
            ),
        }
        for path, (sentence, translation, evidence_markers) in expected.items():
            yaml_path = ROOT / path.replace(".en.md", ".yaml")
            entry = load_yaml(yaml_path.read_text(encoding="utf-8"), str(yaml_path))
            meaning_page = (ROOT / path).read_text(encoding="utf-8")
            canonical = {
                item["sentence"]: item.get("translations", {}).get("en")
                for item in entry.get("exampleSentences", [])
            }
            self.assertEqual(canonical.get(sentence), translation, path)
            provenance = records[path]["exampleProvenance"]
            self.assertIn(sentence, provenance, path)
            self.assertIn(translation, provenance, path)
            self.assertIn("unknown or unassigned", provenance, path)
            self.assertIn("current owner:", meaning_page, path)
            self.assertIn("direct-linked Tatoeba pair", meaning_page, path)
            self.assertIn("independently corroborates the translation", meaning_page, path)
            self.assertIn("CC BY 2.0 FR", meaning_page, path)
            self.assertNotIn("YAML", meaning_page, path)
            self.assertFalse(
                any(source["id"].startswith("tatoeba:") for source in records[path]["sources"]),
                path,
            )
            for marker in evidence_markers:
                self.assertIn(marker, provenance, path)


if __name__ == "__main__":
    unittest.main()
