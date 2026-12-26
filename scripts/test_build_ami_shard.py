"""Verify pinned AMI adapter staging without a live Sentence DB checkout."""
import io
import json
from pathlib import Path
import tarfile
import tempfile
import unittest
from unittest.mock import patch

import build_ami_shard as builder
import ami_examples as ami


class AMISelectionTests(unittest.TestCase):
    def setUp(self):
        self.stage = Path(self.enterContext(tempfile.TemporaryDirectory())).resolve()

    @staticmethod
    def archive(*, symlink=False):
        buf = io.BytesIO()
        with tarfile.open(fileobj=buf, mode="w") as tar:
            for name in ("src/manabi_sentence_db/ami.py", builder.ADAPTER_SELECTION):
                member = tarfile.TarInfo(name)
                member.size = 3
                tar.addfile(member, io.BytesIO(b"old"))
            if symlink:
                link = tarfile.TarInfo("src/alias")
                link.type = tarfile.SYMTYPE
                link.linkname = "manabi_sentence_db"
                tar.addfile(link)
        return buf.getvalue()

    def test_only_stage_the_pinned_grammar_selection(self):
        with patch("subprocess.check_output", return_value=self.archive()) as git:
            builder.stage_adapter(self.stage, self.stage)
        self.assertIn(builder.ADAPTER_REVISION, git.call_args.args[0])
        self.assertEqual((self.stage / "src/manabi_sentence_db/ami.py").read_bytes(), b"old")
        selected = json.loads((self.stage / builder.ADAPTER_SELECTION).read_bytes())
        self.assertEqual(selected["revision"], ami.REVISION)
        self.assertEqual(set(selected["turns"]), {"train", "dev", "test"})
        self.assertEqual(sum(len(m) for m in selected["turns"].values()), ami.SPEC["documents"])
        for meetings in selected["turns"].values():
            for turns in meetings.values():
                self.assertEqual(turns, sorted(set(turns)))

    def test_reject_modified_selection_before_reading_adapter(self):
        with patch.object(builder, "SELECTION") as selection, patch("subprocess.check_output") as git:
            selection.read_bytes.return_value = b"{}"
            with self.assertRaisesRegex(ValueError, "selection"):
                builder.stage_adapter(self.stage, self.stage)
        git.assert_not_called()

    def test_reject_symlinks_and_existing_output(self):
        with patch("subprocess.check_output", return_value=self.archive(symlink=True)):
            with self.assertRaisesRegex(ValueError, "archive"):
                builder.stage_adapter(self.stage, self.stage)
        self.assertEqual(list(self.stage.iterdir()), [])
        with self.assertRaisesRegex(ValueError, "new AMI build"):
            builder.build(self.stage, self.stage, self.stage)
