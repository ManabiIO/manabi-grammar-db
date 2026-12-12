"""Regression tests use an actual credited pair from the checked-in data."""
import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from content import ROOT, load_yaml, validate_example_provenance
import talpco_examples as tp


class TalpcoTests(unittest.TestCase):
    def setUp(self):
        data = load_yaml((ROOT / "grammar-ja/が.yaml").read_text(encoding="utf-8"))
        pair = next(e for e in data["exampleSentences"] if e["provenance"]["provider"] == "TALPCo")
        record = pair["provenance"]
        self.identifier = record["original"]["sentenceID"]
        self.ja = record["original"]["publishedText"]
        self.en = record["translation"]["publishedText"]
        self.example = tp.cited_pair(self.identifier, 1, self.ja, self.en)
        self.root = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()
        self.rows = [("ja", "が", 1, {"ruleID": data["ruleID"], "exampleSentences": [self.example]})]

    def write_snapshot(self, english_id=None):
        files = []
        for language, text, identifier in (("ja", self.ja, self.identifier), ("en", self.en, english_id or self.identifier)):
            path = self.root / (language + ".txt")
            raw = f"{identifier}\t{text}\r\n".encode()
            path.write_bytes(raw)
            files.append({"role": "talpco-" + language, "path": path.name, "sha256": hashlib.sha256(raw).hexdigest()})
        manifest = {"snapshot_id": tp.SNAPSHOT, "files": files, "source": {
            "id": "talpco-ja", "license": tp.LICENSE, "acquisition": {"version": tp.REVISION, "pair_count": 1},
        }}
        raw = json.dumps(manifest).encode()
        (self.root / "manifest.json").write_bytes(raw)
        self.enterContext(patch.object(tp, "MANIFEST_SHA256", hashlib.sha256(raw).hexdigest()))

    def test_row_alignment_and_original_annotation(self):
        self.write_snapshot()
        self.assertIn(" ", self.ja)
        self.assertEqual(self.example["sentence"], self.ja.replace(" ", ""))
        self.assertEqual(tp.verify_talpco(self.rows, self.root), 1)
        self.rows[0][3]["exampleSentences"][0] = tp.cited_pair(self.identifier, 1, self.ja, self.en.upper())
        with self.assertRaisesRegex(ValueError, "pinned snapshot"):
            tp.verify_talpco(self.rows, self.root)

    def test_pins_and_native_ids_are_both_required(self):
        self.write_snapshot(english_id="99999")
        with self.assertRaisesRegex(ValueError, "Misaligned"):
            tp.read_pairs(self.root)
        (self.root / "ja.txt").write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "ja.txt: TALPCo SHA-256"):
            tp.read_pairs(self.root)
        (self.root / "manifest.json").write_bytes(b"changed")
        with self.assertRaisesRegex(ValueError, "manifest.json: TALPCo SHA-256"):
            tp.read_pairs(self.root)

    def test_attribution_evidence_and_derivation_are_checked_offline(self):
        validate_example_provenance(self.rows[0][3], "ja", "fixture")
        for mutate in (
            lambda e: e.update(translationOrigin="human-reviewed"),
            lambda e: e.update(translationEvidence="https://example.org/"),
            lambda e: e.update(sentence=self.ja),
            lambda e: e["provenance"].update(attribution="someone"),
            lambda e: e["provenance"]["license"].update(id="other"),
            lambda e: e["provenance"]["translation"].update(sentenceID="7"),
            lambda e: e["provenance"]["original"].update(publishedTextSHA256="0" * 64),
        ):
            pair = copy.deepcopy(self.example)
            mutate(pair)
            with self.assertRaisesRegex(ValueError, "TALPCo"):
                validate_example_provenance({"exampleSentences": [pair]}, "ja", "fixture")
