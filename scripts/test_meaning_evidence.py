from __future__ import annotations

import copy
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from content import parse_markdown_sections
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

    def test_source_scope_tracks_its_citation_across_formatted_notes(self):
        other_url = "https://example.org/usage"
        self.record["sources"].append({
            "id": "example:usage",
            "kind": "independent",
            "label": "Usage source",
            "url": other_url,
            "scope": "Shows an informal use.",
        })
        for first_url, second_url, expected_ids in (
            (self.source_url, other_url, []),
            (other_url, self.source_url, ["example:grammar", "example:usage"]),
        ):
            with self.subTest(first_url=first_url):
                self.write_meaning(
                    "# 猫\n\n## Meaning\n\n"
                    "- [**Source**][classification] — Supports the *noun*\n"
                    "  classification.\n"
                    f"- [Usage](<{second_url}>) — Shows an informal use.\n\n"
                    f"[classification]: <{first_url}>\n"
                )
                self.record["meaningSHA256"] = self.meaning_hash()
                self.assertEqual(validate(self.root, manifest_data=self.manifest()), [
                    f"grammar-ja/猫.en.md: source scope is not readable beside its citation: {identifier}"
                    for identifier in expected_ids
                ])

    def test_scope_cannot_be_borrowed_from_an_unlinked_paragraph(self):
        self.write_meaning(
            "# 猫\n\n## Meaning\n\nSupports the noun classification.\n\n"
            f"[Source](<{self.source_url}>) — An example sentence.\n"
        )
        self.record["meaningSHA256"] = self.meaning_hash()
        self.assertEqual(validate(self.root, manifest_data=self.manifest()), [
            "grammar-ja/猫.en.md: source scope is not readable beside its citation: example:grammar",
        ])

    def test_source_and_attribution_have_separate_scopes_in_the_same_note(self):
        example_url = "https://example.org/sentence"
        self.record["exampleAttributions"] = [{
            "id": "example:sentence",
            "kind": "attribution",
            "label": "Example attribution",
            "url": example_url,
            "scope": "Credits the example sentence.",
        }]
        for first_url, second_url, expected_errors in (
            (self.source_url, example_url, []),
            (example_url, self.source_url, [
                "source scope is not readable beside its citation: example:grammar",
                "attribution scope is not readable beside its citation: example:sentence",
            ]),
        ):
            with self.subTest(first_url=first_url):
                self.write_meaning(
                    "# 猫\n\n## Meaning\n\n"
                    f"- [Source](<{first_url}>) — Supports the noun classification. "
                    f"[Example](<{second_url}>) — Credits the example sentence.\n"
                )
                self.record["meaningSHA256"] = self.meaning_hash()
                self.assertEqual(validate(self.root, manifest_data=self.manifest()), [
                    f"grammar-ja/猫.en.md: {error}" for error in expected_errors
                ])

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

    def test_empty_inventory_accepts_links_without_local_prose(self):
        self.write_meaning("# 猫\n\n## Guides\n- [Guide](https://example.org/cat)\n")
        manifest = {"schemaVersion": 1, "entries": []}
        self.assertEqual(validate(self.root, manifest_data=manifest), [])
        self.assertTrue(any("stale evidence" in error for error in validate(
            self.root, manifest_data=self.manifest()
        )))


if __name__ == "__main__":
    unittest.main()
