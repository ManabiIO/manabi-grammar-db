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

    def test_malformed_manifest_and_wiktionary_query_chars_are_handled(self):
        from validate_meaning_evidence import registered_url

        self.assertEqual(validate(self.root, manifest_data=[]), ["meaning evidence inventory must be an object"])
        errors = validate(self.root, manifest_data={"schemaVersion": 1, "entries": ["bad-entry"]})
        self.assertTrue(any("record must be an object" in error for error in errors), errors)
        url = registered_url({"sourceID": "wiktionary", "pageTitle": "A&B=C", "revision": 42})
        self.assertEqual(url, "https://en.wiktionary.org/w/index.php?title=A%26B%3DC&oldid=42")

    def test_non_english_and_other_target_language_meanings_are_audited(self):
        (self.grammar / "猫.ja.md").write_text("# 猫\n\n## Meaning\n\n猫は名詞です。\n", encoding="utf-8")
        ko_dir = self.root / "grammar-ko"
        ko_dir.mkdir()
        (ko_dir / "고양이.yaml").write_text("ruleID: grammar.ko.cat\nruleVersion: 1\nexamples: []\n", encoding="utf-8")
        (ko_dir / "고양이.en.md").write_text("# 고양이\n\n## Meaning\n\nUncited Korean claim.\n", encoding="utf-8")
        errors = validate(self.root, manifest_data=self.manifest())
        self.assertTrue(any("grammar-ja/猫.ja.md: missing evidence inventory record" in e for e in errors), errors)
        self.assertTrue(any("grammar-ko/고양이.en.md: missing evidence inventory record" in e for e in errors), errors)

    def test_verified_status_rejects_uncovered_field_and_uncited_prose_blocks(self):
        record = copy.deepcopy(self.record)
        record["status"] = "verified"
        errors = validate(self.root, manifest_data=self.manifest([record]))
        self.assertTrue(any("must not declare uncovered claims" in e for e in errors), errors)

        del record["uncovered"]
        self.write_meaning(
            f"# 猫\n\n## Meaning\n\nUncited first paragraph.\n\n"
            f"- [Source](<{self.source_url}>) — Supports the noun classification.\n"
        )
        record["meaningSHA256"] = self.meaning_hash()
        errors = validate(self.root, manifest_data=self.manifest([record]))
        self.assertTrue(any("uncited prose block" in e for e in errors), errors)

        self.write_meaning(
            f"# 猫\n\n## Meaning\n\n### Usage\n\n"
            f"Cats are nouns ([Source](<{self.source_url}>) — Supports the noun classification.).\n"
        )
        record["meaningSHA256"] = self.meaning_hash()
        self.assertEqual(validate(self.root, manifest_data=self.manifest([record])), [])

    def test_https_is_required_and_tatoeba_cannot_be_sole_grammar_source(self):
        http_url = "http://example.org/grammar"
        self.write_meaning(f"# 猫\n\n## Meaning\n\n[Source](<{http_url}>) — Supports the noun classification.\n")
        record = copy.deepcopy(self.record)
        record["meaningSHA256"] = self.meaning_hash()
        record["sources"][0]["url"] = http_url
        errors = validate(self.root, manifest_data=self.manifest([record]))
        self.assertTrue(any("safe HTTPS URL" in e for e in errors), errors)

        tatoeba_url = "https://tatoeba.org/en/sentences/show/1"
        self.write_meaning(f"# 猫\n\n## Meaning\n\n[Tatoeba](<{tatoeba_url}>) — Example sentence only.\n")
        record = copy.deepcopy(self.record)
        record["meaningSHA256"] = self.meaning_hash()
        record["sources"] = [{
            "id": "tatoeba:ja-sentence-1",
            "kind": "independent",
            "label": "Tatoeba 1",
            "url": tatoeba_url,
            "scope": "Example sentence only.",
        }]
        errors = validate(self.root, manifest_data=self.manifest([record]))
        self.assertTrue(any("non-Tatoeba grammar authority source" in e for e in errors), errors)

    def test_jlse_and_ninjal_bound_references_resolve_canonical_urls(self):
        from validate_meaning_evidence import registered_url, registered_urls

        jlse_ref = {"id": "jlse:77953.2", "sourceID": "jlse", "answerID": 77953, "revisionNumber": 2}
        ninjal_ref = {"id": "ninjal:85ff92138583f7b6.1", "sourceID": "ninjal", "member": "x.xml", "sense": 1}
        self.assertEqual(registered_url(jlse_ref), "https://japanese.stackexchange.com/revisions/77953/2")
        self.assertIn("https://japanese.stackexchange.com/a/77953", registered_urls(jlse_ref))
        self.assertEqual(registered_url(ninjal_ref), "https://doi.org/10.15084/0002000610")

    def test_tracking_params_untrusted_independent_host_and_verified_tatoeba_source_are_rejected(self):
        tracked_url = "https://example.org/grammar?utm_source=spam"
        self.write_meaning(f"# 猫\n\n## Meaning\n\n[Source](<{tracked_url}>) — Supports the noun classification.\n")
        record = copy.deepcopy(self.record)
        record["meaningSHA256"] = self.meaning_hash()
        record["sources"][0]["url"] = tracked_url
        errors = validate(self.root, manifest_data=self.manifest([record]))
        self.assertTrue(any("tracking parameters" in e for e in errors), errors)

        # When references/trusted-sources.json is present, unapproved independent hosts fail.
        (self.root / "references/trusted-sources.json").write_text(json.dumps({
            "schemaVersion": 1,
            "hosts": {
                "www.coelang.tufs.ac.jp": {
                    "name": "TUFS",
                    "tier": "academic_institutional",
                    "humanMade": True,
                    "rationale": "University module.",
                }
            },
        }), encoding="utf-8")
        self.write_meaning(
            f"# 猫\n\n## Meaning\n\n[Source](<{self.source_url}>) — Supports the noun classification.\n"
        )
        record = copy.deepcopy(self.record)
        record["meaningSHA256"] = self.meaning_hash()
        errors = validate(self.root, manifest_data=self.manifest([record]))
        self.assertTrue(any("not an approved grammar source" in e for e in errors), errors)

        # Verified status rejects tatoeba: in sources even alongside a valid authority source.
        tufs_url = "https://www.coelang.tufs.ac.jp/mt/ja/gmod/contents/explanation/095.html"
        tatoeba_url = "https://tatoeba.org/en/sentences/show/1"
        self.write_meaning(
            f"# 猫\n\n## Meaning\n\n- [TUFS](<{tufs_url}>) — Supports the noun classification.\n"
            f"- [Tatoeba](<{tatoeba_url}>) — Attests sentence.\n"
        )
        vrec = {
            "path": "grammar-ja/猫.en.md",
            "ruleID": "grammar.ja.cat",
            "status": "verified",
            "exampleProvenance": "Verified.",
            "meaningSHA256": self.meaning_hash(),
            "sources": [
                {"id": "tufs:095", "kind": "independent", "label": "TUFS", "url": tufs_url, "scope": "Supports the noun classification."},
                {"id": "tatoeba:ja-sentence-1", "kind": "independent", "label": "Tatoeba", "url": tatoeba_url, "scope": "Attests sentence."},
            ],
        }
        errors = validate(self.root, manifest_data=self.manifest([vrec]))
        self.assertTrue(any("keep Tatoeba records in exampleAttributions" in e for e in errors), errors)

    def test_non_english_locales_https_verified_blocks_and_authority_sources(self):
        (self.grammar / "猫.ja.md").write_text("# 猫\n\n## Meaning\n\n猫は名詞です。\n", encoding="utf-8")
        errors = validate(self.root, manifest_data=self.manifest())
        self.assertTrue(any("grammar-ja/猫.ja.md: missing evidence inventory record" in e for e in errors), errors)
        (self.grammar / "猫.ja.md").unlink()

        record = copy.deepcopy(self.record)
        record["status"] = "verified"
        del record["uncovered"]
        self.write_meaning(
            f"# 猫\n\n## Meaning\n\nUncited paragraph.\n\n"
            f"- [Source](<{self.source_url}>) — Supports the noun classification.\n"
        )
        record["meaningSHA256"] = self.meaning_hash()
        errors = validate(self.root, manifest_data=self.manifest([record]))
        self.assertTrue(any("uncited prose block" in e for e in errors), errors)

        http_url = "http://example.org/grammar"
        self.write_meaning(f"# 猫\n\n## Meaning\n\n[Source](<{http_url}>) — Supports the noun classification.\n")
        http_record = copy.deepcopy(self.record)
        http_record["meaningSHA256"] = self.meaning_hash()
        http_record["sources"][0]["url"] = http_url
        errors = validate(self.root, manifest_data=self.manifest([http_record]))
        self.assertTrue(any("safe HTTPS URL" in e for e in errors), errors)

        tracked_url = "https://example.org/grammar?utm_source=spam"
        self.write_meaning(f"# 猫\n\n## Meaning\n\n[Source](<{tracked_url}>) — Supports the noun classification.\n")
        tracked_record = copy.deepcopy(self.record)
        tracked_record["meaningSHA256"] = self.meaning_hash()
        tracked_record["sources"][0]["url"] = tracked_url
        errors = validate(self.root, manifest_data=self.manifest([tracked_record]))
        self.assertTrue(any("tracking parameters" in e for e in errors), errors)

        traversal_url = "https://example.org/docs/../secret"
        self.write_meaning(f"# 猫\n\n## Meaning\n\n[Source](<{traversal_url}>) — Supports the noun classification.\n")
        traversal_record = copy.deepcopy(self.record)
        traversal_record["meaningSHA256"] = self.meaning_hash()
        traversal_record["sources"][0]["url"] = traversal_url
        errors = validate(self.root, manifest_data=self.manifest([traversal_record]))
        self.assertTrue(any("unsafe dot or backslash segments" in e for e in errors), errors)


if __name__ == "__main__":
    unittest.main()
