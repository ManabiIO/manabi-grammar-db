import copy
import hashlib
import unittest
from content import ROOT, YAML_SCHEMA, collect_rows, validate, validate_example_provenance
from schema_contract import check_row_schema
import build_db

class PublicContentPrivacyTests(unittest.TestCase):
    def test_public_rows_and_schemas_are_content_only(self):
        check_row_schema()
        rows = collect_rows()
        self.assertEqual(len(rows), 647)
        for _, _, _, data in rows:
            self.assertTrue(data["info"])
            self.assertFalse({"pattern", "compiledPattern", "authoringPattern", "analysisStatus", "analysisSuppression", "testData"} & data.keys())
        for name in ("compile_rules.py", "source_rules.py", "rule_readiness.py"):
            self.assertFalse((ROOT / "scripts" / name).exists())
        self.assertFalse((ROOT / "source-rules").exists())

    def test_authoring_and_database_boundary_reject_matching_fields(self):
        base = {"ruleID": "grammar.ja.fixture", "ruleVersion": 1, "examples": []}
        validate(base, YAML_SCHEMA, "fixture")
        for field in ("pattern", "compiledPattern", "authoringPattern", "analysisStatus", "analysisSuppression", "testData"):
            data = {**base, field: {}}
            with self.subTest(field=field), self.assertRaises(ValueError): validate(data, YAML_SCHEMA, "fixture")
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "private matching fields"):
                build_db.create_database([("ja", "fixture", 1, data)])

    def test_tatoeba_provenance_binds_ids_text_hashes_and_exact_or_alternative_relation(self):
        def attributed(language, sentence_id, text):
            return {
                "language": language,
                "sentenceID": str(sentence_id),
                "currentOwner": "owner",
                "url": f"https://tatoeba.org/en/sentences/show/{sentence_id}",
                "publishedText": text,
                "publishedTextSHA256": hashlib.sha256(text.encode()).hexdigest(),
            }

        example = {
            "sentence": "これはペンです。",
            "translations": {"en": "This is a pen."},
            "provenance": {
                "provider": "Tatoeba",
                "original": attributed("ja", 11600418, "これはペンです。"),
                "translation": attributed("en", 55842, "This is a pen."),
                "translationRelation": "direct",
                "license": {
                    "id": "CC BY 2.0 FR",
                    "url": "https://creativecommons.org/licenses/by/2.0/fr/",
                },
            },
        }
        validate_example_provenance({"exampleSentences": [example]}, "ja", "fixture")

        changed_original = copy.deepcopy(example)
        changed_original["provenance"]["original"]["publishedText"] = "それはペンです。"
        changed_original["provenance"]["original"]["publishedTextSHA256"] = hashlib.sha256(
            "それはペンです。".encode()
        ).hexdigest()
        with self.assertRaisesRegex(ValueError, "must match example.sentence"):
            validate_example_provenance({"exampleSentences": [changed_original]}, "ja", "fixture")

        changed_url = copy.deepcopy(example)
        changed_url["provenance"]["translation"]["url"] = "https://tatoeba.org/en/sentences/show/999"
        with self.assertRaisesRegex(ValueError, "URL must match"):
            validate_example_provenance({"exampleSentences": [changed_url]}, "ja", "fixture")

        changed_digest = copy.deepcopy(example)
        changed_digest["provenance"]["translation"]["publishedTextSHA256"] = "0" * 64
        with self.assertRaisesRegex(ValueError, "digest does not match"):
            validate_example_provenance({"exampleSentences": [changed_digest]}, "ja", "fixture")

        alternate = copy.deepcopy(example)
        alternate["provenance"]["translation"] = attributed("en", 519332, "It looks like it's going to rain.")
        alternate["provenance"]["original"] = attributed("ja", 875439, "雨が降りそうだ。")
        alternate["sentence"] = "雨が降りそうだ。"
        alternate["translations"]["en"] = "It looks like it will rain."
        alternate["provenance"]["translationRelation"] = "alternative"
        validate_example_provenance({"exampleSentences": [alternate]}, "ja", "fixture")

        swapped = copy.deepcopy(alternate)
        swapped["provenance"]["translationRelation"] = "direct"
        with self.assertRaisesRegex(ValueError, "direct translation wording"):
            validate_example_provenance({"exampleSentences": [swapped]}, "ja", "fixture")
