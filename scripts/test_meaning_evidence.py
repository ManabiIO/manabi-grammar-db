from __future__ import annotations

import copy
import hashlib
import json
import tempfile
import unittest
from pathlib import Path

from content import ROOT, load_yaml, parse_markdown_sections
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

    def test_particle_example_provenance_matches_canonical_bilingual_examples(self):
        manifest = json.loads((ROOT / "docs/meaning-evidence.json").read_text(encoding="utf-8"))
        records = {item["path"]: item for item in manifest["entries"]}
        expected = {
            "grammar-ja/が.en.md": (
                "雨が降っている。", "It is raining.",
                "5212", "1862", "direct",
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
                "11600418", "55842", "direct",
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
            "grammar-ja/そうだ.v2.en.md": (
                "雨が降りそうだ。", "It looks like it will rain.",
                "875439", "519332", "alternative",
                ("sentence 875439", "sentence 519332",
                 "sent_722c9e517c071402572064f10a7691c9",
                 "tr_1e6bcc0f6a4cb547647ee7187f93b035", "alternative",
                 "Tatoeba Japanese sentence 875439 (normalized occurrence sent_722c9e517c071402572064f10a7691c9",
                 "English sentence 519332 (normalized translation tr_1e6bcc0f6a4cb547647ee7187f93b035",
                 "https://tatoeba.org/en/sentences/show/875439",
                 "https://tatoeba.org/en/sentences/show/519332",
                 "CC BY 2.0 FR", "https://creativecommons.org/licenses/by/2.0/fr/",
                 "33b0aa88594044c8f9c7098ec848cd09d015d617de780bfa288380b1dc735aa3",
                 "000304.jsonl line 127",
                 "d8f8b84ec5281dfa43b336f882436f4f4fcce01829ae9d0b4399392186558bdd"),
            ),
        }
        for path, (
            sentence,
            translation,
            japanese_id,
            english_id,
            relation,
            evidence_markers,
        ) in expected.items():
            yaml_path = ROOT / path.replace(".en.md", ".yaml")
            entry = load_yaml(yaml_path.read_text(encoding="utf-8"), str(yaml_path))
            example = next(item for item in entry["exampleSentences"] if item["sentence"] == sentence)
            self.assertEqual(example.get("translations", {}).get("en"), translation, path)
            portable = example["provenance"]
            self.assertEqual(portable["original"]["sentenceID"], japanese_id, path)
            self.assertEqual(portable["original"]["publishedText"], sentence, path)
            self.assertEqual(portable["translation"]["sentenceID"], english_id, path)
            self.assertEqual(portable["translationRelation"], relation, path)
            self.assertEqual(portable["translation"]["publishedText"], {
                "direct": translation,
                "alternative": "It looks like it's going to rain.",
            }[relation], path)
            attribution_by_id = {
                item["id"]: item for item in records[path]["exampleAttributions"]
            }
            for language, sentence_id, source_record in (
                ("ja", japanese_id, portable["original"]),
                ("en", english_id, portable["translation"]),
            ):
                attribution = attribution_by_id[f"tatoeba:{language}-sentence-{sentence_id}"]
                for field in ("url", "currentOwner", "publishedText", "publishedTextSHA256"):
                    self.assertEqual(attribution[field], source_record[field], (path, field))
                self.assertEqual(attribution["exampleSentence"], sentence, path)
            provenance = records[path]["exampleProvenance"]
            self.assertIn(sentence, provenance, path)
            self.assertIn(translation, provenance, path)
            self.assertIn("unknown or unassigned", provenance, path)
            if relation == "alternative":
                self.assertIn("alternative", provenance, path)
                self.assertIn("not a replacement", provenance, path)
                self.assertEqual(
                    attribution_by_id[f"tatoeba:en-sentence-{english_id}"]["editorialText"],
                    translation,
                )
            else:
                self.assertIn("direct-link", provenance, path)
            self.assertFalse(
                any(source["id"].startswith("tatoeba:") for source in records[path]["sources"]),
                path,
            )
            for marker in evidence_markers:
                self.assertIn(marker, provenance, path)

    def test_teiru_reading_reviews_cover_the_exact_unattributed_translation_pairs(self):
        manifest = json.loads((ROOT / "docs/meaning-evidence.json").read_text(encoding="utf-8"))
        record = next(item for item in manifest["entries"] if item["path"] == "grammar-ja/ている.en.md")
        yaml_path = ROOT / "grammar-ja/ている.yaml"
        entry = load_yaml(yaml_path.read_text(encoding="utf-8"), str(yaml_path))
        examples = [
            (item["sentence"], item["translations"]["en"])
            for item in entry["exampleSentences"]
            if "en" in item.get("translations", {}) and "provenance" not in item
        ]
        grammar_source_ids = {
            source["id"] for source in record["sources"] if not source["id"].startswith("tatoeba:")
        }
        reviewed = []
        for group in record["exampleReadingReviews"]:
            self.assertTrue(group["reading"])
            self.assertTrue(group["sourceIDs"])
            self.assertLessEqual(set(group["sourceIDs"]), grammar_source_ids)
            reviewed.extend(group["examples"].items())
        self.assertEqual(len(examples), 18)
        self.assertCountEqual(reviewed, examples)

    def test_tatoeba_evidence_rows_must_match_portable_yaml_provenance(self):
        manifest = json.loads((ROOT / "docs/meaning-evidence.json").read_text(encoding="utf-8"))
        record = next(item for item in manifest["entries"] if item["path"] == "grammar-ja/そうだ.v2.en.md")
        translation = next(
            item for item in record["exampleAttributions"]
            if item["id"] == "tatoeba:en-sentence-519332"
        )

        stale_wording = copy.deepcopy(manifest)
        changed = next(
            item for item in next(
                item for item in stale_wording["entries"]
                if item["path"] == "grammar-ja/そうだ.v2.en.md"
            )["exampleAttributions"]
            if item["id"] == "tatoeba:en-sentence-519332"
        )
        changed["publishedText"] = "It looks like it is going to rain."
        changed["publishedTextSHA256"] = hashlib.sha256(changed["publishedText"].encode()).hexdigest()
        errors = validate(ROOT, manifest_data=stale_wording)
        self.assertTrue(any("publishedText disagrees with YAML provenance" in error for error in errors), errors)
        self.assertEqual(translation["translationRelation"], "alternative")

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
