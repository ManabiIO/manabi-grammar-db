import hashlib
import json
import subprocess
import tempfile
import unittest
from pathlib import Path

from audit_example_translations import audit_example_translations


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
    def test_reads_exact_rows_and_line_ranges_from_committed_yaml(self):
        with tempfile.TemporaryDirectory() as directory:
            self.check_snapshot(Path(directory))

    def check_snapshot(self, repo):
        def git(*args):
            return subprocess.run(
                ["git", "-C", str(repo), *args], check=True, capture_output=True, text=True
            ).stdout.strip()

        def commit(message):
            git("add", ".")
            git("-c", "user.name=Audit Test", "-c", "user.email=test@example.com", "commit",
                "--no-verify", "-q", "-m", message)
            return git("rev-parse", "HEAD")

        git("init", "-q", "--template=")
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
        previous = commit("Add example fixture")
        french.write_text("ruleID: grammar.fr.audit\n", encoding="utf-8")
        path.write_text(
            "ruleID: grammar.ja.audit\n"
            "exampleSentences: [{sentence: 新しい。, translations: {en: New.}}]\n",
            encoding="utf-8",
        )
        current = commit("Change examples")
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
        stale = commit("Change direct wording without updating its credit")
        with self.assertRaisesRegex(ValueError, "direct translation wording must match"):
            audit_example_translations(repo, stale)
        path.write_text(original_yaml.replace('"provider": "Tatoeba"', '"provider": "Unknown"', 1),
                        encoding="utf-8")
        malformed = commit("Change the provenance provider to an invalid value")
        with self.assertRaisesRegex(ValueError, "provider"):
            audit_example_translations(repo, malformed)
