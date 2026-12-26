"""Publication failures must leave the previously packaged client usable."""
import importlib.util
import os
from pathlib import Path
import stat
import tempfile
import unittest
from unittest.mock import patch
import zipfile


spec = importlib.util.spec_from_file_location(
    "pack_client", Path(__file__).resolve().parent.parent / "js-client/scripts/pack.py"
)
pack = importlib.util.module_from_spec(spec)
spec.loader.exec_module(pack)


class ClientPackagingTests(unittest.TestCase):
    def setUp(self):
        self.directory = tempfile.TemporaryDirectory(prefix="manabi-client-publication-")
        self.addCleanup(self.directory.cleanup)
        self.root = Path(self.directory.name).resolve()
        self.dist = self.root / "dist"
        self.dist.mkdir()
        for name in pack.REQUIRED_FILES:
            (self.dist / name).write_bytes(f"Synthetic {name}".encode())
        self.home = patch.object(Path, "home", return_value=self.root)
        self.home.start()
        self.addCleanup(self.home.stop)

    def test_replacement_keeps_complete_backup_and_excludes_staging_archives(self):
        output = pack.package_distribution(self.dist)
        original = output.read_bytes()
        (self.dist / "index.js").write_bytes(b"Updated synthetic client")
        self.assertEqual(pack.package_distribution(self.dist), output)
        backups = list((self.root / ".Trash").glob("manabi-client-*.zip"))
        self.assertEqual([path.read_bytes() for path in backups], [original])
        with zipfile.ZipFile(output) as archive:
            self.assertIsNone(archive.testzip())
            self.assertEqual(set(archive.namelist()), pack.REQUIRED_FILES)
            self.assertEqual(archive.read("index.js"), b"Updated synthetic client")
        self.assertEqual(list(output.parent.glob(".manabi-client-*.zip")), [])

    def test_packaging_is_reproducible_and_requires_types(self):
        output = pack.package_distribution(self.dist)
        original = output.read_bytes()
        os.utime(self.dist / "index.js", (1000000000, 1000000000))
        self.assertEqual(pack.package_distribution(self.dist).read_bytes(), original)
        (self.dist / "index.d.ts").rename(self.root / "index.d.ts")
        with self.assertRaisesRegex(ValueError, "Incomplete"):
            pack.package_distribution(self.dist)
        self.assertEqual(output.read_bytes(), original)

    def test_staging_archive_preserves_readable_mode_under_umask(self):
        previous = os.umask(0o027)
        try:
            output = pack.package_distribution(self.dist)
        finally:
            os.umask(previous)
        self.assertEqual(stat.S_IMODE(output.stat().st_mode), 0o640)

    def test_archive_backup_and_replacement_failures_preserve_current_package(self):
        output = pack.package_distribution(self.dist)
        original = output.read_bytes()
        (self.dist / "index.js").write_bytes(b"New synthetic client")

        def failed_copy(source, target):
            target.write_bytes(b"Incomplete backup")
            raise OSError("backup failed")

        failures = [
            patch.object(pack.zipfile.ZipFile, "writestr", side_effect=OSError("archive failed")),
            patch.object(pack.shutil, "copy2", side_effect=failed_copy),
            patch.object(Path, "replace", side_effect=OSError("publication failed")),
        ]
        for failure in failures:
            with failure, self.assertRaises(OSError):
                pack.package_distribution(self.dist)
            self.assertEqual(output.read_bytes(), original)
            self.assertEqual(list(output.parent.glob(".manabi-client-*.zip")), [])
        backups = list((self.root / ".Trash").glob("manabi-client-*.zip"))
        self.assertEqual([path.read_bytes() for path in backups], [original])
        with zipfile.ZipFile(output) as archive:
            self.assertIsNone(archive.testzip())
            self.assertEqual(archive.read("index.js"), b"Synthetic index.js")


if __name__ == "__main__":
    unittest.main()
