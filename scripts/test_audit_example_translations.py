import copy
import hashlib
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from local_translation import AI_PREFIX
import realpersonachat as chat
from audit_example_translations import audit_example_translations
from content import parse_markdown_sections


def tatoeba_pair(original, translation, relation, target="ja", locale="en"):
    def record(language, sentence_id, text):
        return {
            "language": language,
            "sentenceID": sentence_id,
            "currentOwner": "contributor",
            "url": f"https://tatoeba.org/en/sentences/show/{sentence_id}",
            "publishedText": text,
            "publishedTextSHA256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
        }

    return {
        "provider": "Tatoeba",
        "original": record(target, "1", original),
        "translation": record(locale, "2", translation),
        "translationRelation": relation,
        "license": {
            "id": "CC BY 2.0 FR",
            "url": "https://creativecommons.org/licenses/by/2.0/fr/",
        },
    }


class ExampleTranslationAuditTests(unittest.TestCase):
    def setUp(self):
        self.repo = Path(self.enterContext(tempfile.TemporaryDirectory()))
        self.git("init", "-q", "--template=")

    def git(self, *args):
        return subprocess.run(
            ["git", "-C", str(self.repo), *args], check=True, capture_output=True, text=True
        ).stdout.strip()

    def commit(self, message):
        self.git("add", ".")
        self.git("-c", "user.name=Audit Test", "-c", "user.email=test@example.com", "commit",
                 "--no-gpg-sign", "--no-verify", "-q", "-m", message)
        return self.git("rev-parse", "HEAD")

    def test_ai_wording_keeps_only_the_japanese_publisher_credit(self):
        item = chat.example("00001:3", "A", "jsonl/ja/realpersonachat-ja/000000.jsonl", 1, "sent_" + "a" * 32)
        item.update(translations={"en": AI_PREFIX + "B"}, translationOrigin="ai")
        path = self.repo / "grammar-ja" / "A.yaml"
        path.parent.mkdir()
        path.write_text(json.dumps({"ruleID": "grammar.ja.audit", "exampleSentences": [item]}))
        self.commit("Local translation")
        row, = audit_example_translations(self.repo)["examples"]
        self.assertEqual(row["translationOrigin"], "ai")
        self.assertIsNone(row["externalProvenance"])
        self.assertEqual(row["originalProvenance"], item["provenance"])

    def test_original_english_keeps_the_full_published_pair(self):
        import ami_examples as ami
        from content import ROOT, load_yaml
        data = load_yaml((ROOT / "grammar-ja/てもいいですか.yaml").read_text())
        item = next(e for e in data["exampleSentences"] if e["provenance"]["provider"] == ami.PROVIDER)
        path = self.repo / "grammar-ja" / "A.yaml"
        path.parent.mkdir()
        path.write_text(json.dumps({"ruleID": data["ruleID"], "exampleSentences": [item]}))
        self.commit("Original English")
        row, = audit_example_translations(self.repo)["examples"]
        self.assertEqual(row["translationOrigin"], "human-original")
        self.assertEqual(row["externalProvenance"], item["provenance"])

    def test_reads_exact_rows_and_line_ranges_from_committed_yaml(self):
        repo = self.repo
        path = repo / "grammar-ja" / "例.v2.yaml"
        path.parent.mkdir()
        direct = json.dumps(tatoeba_pair("最初。", "Same English.", "direct"))
        alternative = json.dumps(
            tatoeba_pair("次の文。\n二行目です。", "Different English.", "alternative")
        )
        original_yaml = """ruleID: grammar.ja.audit
ruleVersion: 1
examples: []
"exampleSentences":
- "sentence": '最初。'
  translations:
    'en': "Same English."
  provenance: DIRECT_PAIR
- sentence: |-
    次の文。
    二行目です。
  translations:
    en: >-
      Same
      English.
  provenance: ALTERNATIVE_PAIR
- sentence: 別の例。
  sourceUrl: https://example.org/wording
  translations: {en: 'Another example.', en-GB: 'Another example in British English.'}
  provenance: REGIONAL_PAIR
- sentence: 日本語。
  translations: {fr: 'Japonais.'}
"""
        regional_pair = json.dumps(tatoeba_pair("別の例。", "Another example.", "direct"))
        original_yaml = (original_yaml.replace("DIRECT_PAIR", direct)
                         .replace("ALTERNATIVE_PAIR", alternative)
                         .replace("REGIONAL_PAIR", regional_pair))
        path.write_text(original_yaml, encoding="utf-8")
        french = repo / "grammar-fr" / "exemple.yaml"
        french.parent.mkdir()
        portuguese_pair = json.dumps(tatoeba_pair("Bonjour.", "Olá.", "direct", "fr", "por"))
        french.write_text(
            "ruleID: grammar.fr.audit\ntargetLanguage: fr\nexampleSentences:\n"
            "- sentence: Bonjour.\n  translations: {en: Hello., por: Olá.}\n"
            f"  provenance: {portuguese_pair}\n",
            encoding="utf-8",
        )
        previous = self.commit("Add example fixture")
        french.write_text("ruleID: grammar.fr.audit\n", encoding="utf-8")
        path.write_text(
            "ruleID: grammar.ja.audit\n"
            "exampleSentences: [{sentence: 新しい。, translations: {en: New.}}]\n",
            encoding="utf-8",
        )
        current = self.commit("Change examples")
        path.write_text("dirty and invalid", encoding="utf-8")
        (path.parent / "untracked.yaml").write_text("untracked and invalid", encoding="utf-8")

        self.assertEqual(audit_example_translations(repo)["revision"], current)
        self.assertEqual(
            [row["english"] for row in audit_example_translations(repo)["examples"]], ["New."]
        )
        report = audit_example_translations(repo, "HEAD~1")
        self.assertEqual(report["revision"], previous)
        other_target, first, second, third, regional = report["examples"]
        self.assertEqual(other_target["targetLanguage"], "fr")
        self.assertEqual(other_target["sentence"], "Bonjour.")
        self.assertEqual(other_target["english"], "Hello.")
        self.assertIsNone(other_target["externalProvenance"])
        self.assertEqual(first["ruleID"], "grammar.ja.audit")
        self.assertEqual(first["targetLanguage"], "ja")
        self.assertEqual((first["sentence"], first["english"]), ("最初。", "Same English."))
        self.assertEqual(
            (second["sentence"], second["english"]),
            ("次の文。\n二行目です。", "Same English."),
        )
        self.assertEqual(first["projectPublication"]["sentenceLines"], [5, 5])
        self.assertEqual(first["projectPublication"]["translationLines"], [7, 7])
        self.assertEqual(second["projectPublication"]["sentenceLines"], [9, 11])
        self.assertEqual(second["projectPublication"]["translationLines"], [13, 15])
        self.assertEqual(
            second["projectPublication"]["url"],
            f"https://github.com/ManabiIO/manabi-grammar-db/blob/{previous}"
            "/grammar-ja/%E4%BE%8B.v2.yaml#L9-L15",
        )
        self.assertEqual(first["externalProvenance"]["translationRelation"], "direct")
        self.assertEqual(
            second["externalProvenance"]["translationRelation"], "alternative"
        )
        self.assertEqual(third["externalProvenance"]["translationRelation"], "direct")
        self.assertEqual(third["exampleSourceUrl"], "https://example.org/wording")
        self.assertEqual(regional["translationLanguage"], "en-GB")
        self.assertEqual(regional["projectPublication"]["translationLines"], [19, 19])
        self.assertIsNone(regional["externalProvenance"])
        self.assertEqual(regional["exampleSourceUrl"], third["exampleSourceUrl"])

        path.write_text(
            original_yaml.replace('en\': "Same English."', 'en\': "Changed English."', 1),
            encoding="utf-8",
        )
        (path.parent / "untracked.yaml").rename(repo / "scratch.txt")
        stale = self.commit("Change direct wording without updating its credit")
        with self.assertRaisesRegex(ValueError, "direct translation wording must match"):
            audit_example_translations(repo, stale)
        path.write_text(original_yaml.replace('"provider": "Tatoeba"', '"provider": "Unknown"', 1),
                        encoding="utf-8")
        malformed = self.commit("Change the provenance provider to an invalid value")
        with self.assertRaisesRegex(ValueError, "provider"):
            audit_example_translations(repo, malformed)

    def test_reading_evidence_is_bound_to_the_selected_revision_and_exact_en_pair(self):
        path = self.repo / "grammar-ja" / "例.v2.yaml"
        path.parent.mkdir()
        original_yaml = (
            "ruleID: grammar.ja.audit\nexampleSentences:\n"
            "- sentence: お茶が冷めている。\n"
            "  translations: {en: The tea is cold., en-GB: The tea is cold.}\n"
            "- sentence: お茶が冷たい。\n"
            "  translations: {en: The tea is cold.}\n"
        )
        path.write_text(original_yaml.split("\n", 1)[1], encoding="utf-8")
        old = self.commit("Record examples before the Meaning ledger")

        meaning_path = path.with_name("例.v2.en.md")
        source_url = "https://example.org/result-state"
        source_id = "source:1"
        scope = "Shows a state following a change."
        markdown = f"# 例\n\n## Meaning\n\nA resulting state. [Source]({source_url}) — {scope}\n"
        meaning_path.write_text(markdown, encoding="utf-8")
        original_registry = {"references": [{"id": source_id, "sourceURL": source_url}], "bindings": [
            {"ruleID": "grammar.ja.audit", "readerLanguage": "en", "references": [source_id]},
        ]}
        registry_path = self.repo / "references" / "registry.json"
        registry_path.parent.mkdir()
        registry_path.write_text(json.dumps(original_registry), encoding="utf-8")
        reading = "The tea is in the resulting state of having cooled."
        original_record = {
            "path": "grammar-ja/例.v2.en.md",
            "ruleID": "grammar.ja.audit",
            "meaningSHA256": hashlib.sha256(parse_markdown_sections(markdown, "例")["Meaning"].encode()).hexdigest(),
            "status": "partial",
            "uncovered": "Other readings are unreviewed.",
            "exampleProvenance": "The wording origin is unassigned.",
            "sources": [{"id": source_id, "url": source_url, "kind": "bound", "scope": scope,
                         "label": "Result state"}],
            "exampleReadingReviews": [{"reading": reading, "sourceIDs": [source_id],
                                       "examples": {"お茶が冷めている。": "The tea is cold."}}],
        }
        ledger_path = self.repo / "docs" / "meaning-evidence.json"
        ledger_path.parent.mkdir()

        def write_ledger(record):
            ledger_path.write_text(json.dumps({"schemaVersion": 1, "entries": [record]}, ensure_ascii=False),
                                   encoding="utf-8")

        write_ledger(original_record)
        path.write_text(original_yaml, encoding="utf-8")
        reviewed = self.commit("Review one general-English translation")
        expected = {
            "reading": reading, "sources": [{"id": source_id, "label": "Result state", "url": source_url}],
        }
        published = audit_example_translations(self.repo, reviewed)
        self.assertEqual([row["readingReview"] for row in published["examples"]], [expected, None, None])
        self.assertIsNone(published["examples"][0]["externalProvenance"])

        for case, error in (
            ("stale English", "match one exact YAML en example"),
            ("stale Japanese", "match one exact YAML en example"),
            ("regional English only", "match one exact YAML en example"),
            ("duplicate example", "duplicates a reviewed YAML example"),
            ("unbound source", "unbound grammar source"),
            ("wrong rule", "inventory ruleID does not match"),
            ("stale Meaning", "Meaning changed"),
            ("wrong registry binding", "not bound to this ruleID"),
        ):
            with self.subTest(case=case):
                record = copy.deepcopy(original_record)
                yaml_text = original_yaml
                meaning_text = markdown
                registry = original_registry
                group = record["exampleReadingReviews"][0]
                if case == "stale English":
                    yaml_text = yaml_text.replace("en: The tea is cold.", "en: The tea cooled.", 1)
                elif case == "stale Japanese":
                    yaml_text = yaml_text.replace("お茶が冷めている。", "お茶が冷めた。", 1)
                elif case == "regional English only":
                    yaml_text = yaml_text.replace("en: The tea is cold., en-GB:", "en-GB:", 1)
                elif case == "duplicate example":
                    record["exampleReadingReviews"].append(group)
                elif case == "unbound source":
                    group["sourceIDs"] = ["source:unrelated"]
                elif case == "wrong rule":
                    record["ruleID"] = "grammar.ja.other"
                elif case == "stale Meaning":
                    meaning_text += "\nChanged explanation.\n"
                else:
                    registry = {**original_registry, "bindings": []}
                write_ledger(record)
                path.write_text(yaml_text, encoding="utf-8")
                meaning_path.write_text(meaning_text, encoding="utf-8")
                registry_path.write_text(json.dumps(registry), encoding="utf-8")
                invalid = self.commit(case)
                with self.assertRaisesRegex(ValueError, error):
                    audit_example_translations(self.repo, invalid)

        for file in (path, meaning_path, registry_path, ledger_path):
            file.write_text("dirty and invalid", encoding="utf-8")
        self.assertEqual(audit_example_translations(self.repo, reviewed), published)
        historical = audit_example_translations(self.repo, old)["examples"]
        self.assertTrue(all(row["readingReview"] is None and row["ruleID"] is None for row in historical))
