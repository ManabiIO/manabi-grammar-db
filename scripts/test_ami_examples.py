"""Exercise the AMI adapter using a published turn from the selected lessons."""
from copy import deepcopy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import ami_examples as ami
from audit_coverage import coverage
from content import ROOT, load_yaml, validate_example_provenance


class AMITests(unittest.TestCase):
    def setUp(self):
        data = load_yaml((ROOT / "grammar-ja/てもいいですか.yaml").read_text())
        self.item = next(e for e in data["exampleSentences"] if e["provenance"]["provider"] == ami.PROVIDER)
        self.prov = self.item["provenance"]
        self.loc = self.prov["sentenceDB"]
        self.turn = self.prov["original"]["sentenceID"]
        self.build = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.shard = self.build / ami.SHARD
        self.shard.parent.mkdir(parents=True)
        self.credit = {"text": self.prov["attribution"], "url": f"{ami.PROJECT}/tree/{ami.REVISION}"}
        self.doc = {
            "source_id": "ami-meeting-ja", "snapshot_id": ami.SNAPSHOT, "native_id": self.loc["meetingID"],
            "revision": {"id": ami.REVISION}, "url": self.item["sourceUrl"], "tags": ["split:" + self.loc["split"]],
            "language": "ja", "authorship": "human", "language_origin": "human_translation",
            "license": ami.LICENSE, "attribution": self.credit,
            "sentences": [{
                "native_id": self.turn, "id": self.loc["occurrenceID"], "text": self.item["sentence"],
                "text_sha256": self.prov["translation"]["publishedTextSHA256"], "generation": {"kind": "human"},
                "review_state": "unreviewed", "tags": ["english:original-source", "translation:from-english"],
                "translations": [{
                    "native_id": self.turn + ":en-original", "id": self.loc["translationID"], "language": "en",
                    "text": self.item["translations"]["en"], "text_sha256": self.prov["original"]["publishedTextSHA256"],
                    "alignment": "human", "source_url": self.item["sourceUrl"], "license": ami.LICENSE,
                    "attribution": self.credit,
                }],
            }],
        }

    def rows(self, *items):
        return [("ja", "てもいいですか", 1, {"ruleID": "grammar.ja.temoiidesuka.permission",
                 "ruleVersion": 1, "info": {}, "exampleSentences": list(items)})]

    def pin(self):
        raw = (json.dumps(self.doc) + "\n").encode()
        self.shard.write_bytes(raw)
        return patch.object(ami, "SPEC", {"documents": 1, "sha256": hashlib.sha256(raw).hexdigest()})

    def test_verification_checks_shard_and_locator(self):
        with self.pin():
            self.loc["line"] = 1
            self.assertEqual(ami.verify(self.rows(self.item), self.build), 1)
            self.loc["meetingID"] = "TS3006a"
            with self.assertRaisesRegex(ValueError, "disagrees"):
                ami.verify(self.rows(self.item), self.build)
            self.shard.write_bytes(b"")
            with self.assertRaisesRegex(ValueError, "SHA-256"):
                ami.read_pairs(self.build)

    def test_rejects_duplicate_turns_and_wrong_alignment(self):
        sentence = self.doc["sentences"][0]
        self.doc["sentences"].append(sentence)
        with self.pin(), self.assertRaisesRegex(ValueError, "duplicate"):
            ami.read_pairs(self.build)
        self.doc["sentences"].pop()
        sentence["translations"][0]["alignment"] = "machine"
        with self.pin(), self.assertRaisesRegex(ValueError, "inconsistent"):
            ami.read_pairs(self.build)

    def test_preserves_original_language_and_credit(self):
        for mutate in (
            lambda e: e.update(translationOrigin="human"),
            lambda e: e.update(sentence=e["translations"]["en"]),
            lambda e: e["provenance"].update(attribution=""),
            lambda e: e["provenance"].update(original=self.prov["translation"], translation=self.prov["original"]),
            lambda e: e["provenance"]["original"].update(publishedTextSHA256="0" * 64),
            lambda e: e["provenance"]["sentenceDB"].update(reviewState="reviewed"),
        ):
            item = deepcopy(self.item)
            mutate(item)
            with self.assertRaisesRegex(ValueError, "AMI"):
                validate_example_provenance({"exampleSentences": [item]}, "ja", "fixture")

    def test_turn_numbers_are_local_to_each_meeting(self):
        other = deepcopy(self.item)
        other["provenance"]["sentenceDB"]["meetingID"] = "TS3006a"
        summary, _ = coverage(self.rows(self.item, self.item, other), [])
        self.assertEqual(summary["distinctSourcePairs"], 2)
        self.assertEqual(summary["coveredPoints"]["humanTranslations"], 0)
        self.assertEqual(summary["coveredPoints"]["humanOriginals"], 1)
        self.assertEqual(summary["byTranslationOrigin"], {"human-original": 3})
