import copy
import hashlib
import io
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from content import load_registry
from reference_sources import (
    OPENJLPT_PATHS, atomic_write, build_snapshot, read_asset, resolve_sources,
    validate_snapshot_source,
)


def fixture():
    revision = "a" * 40
    blobs = {name: b"[]" for name in OPENJLPT_PATHS if name.endswith(".json")}
    blobs["n5.json"] = json.dumps([{
        "id": "test-entry", "pattern": "試験用", "meaning": "Synthetic fixture text",
        "formation": "Synthetic formation", "notes": "Unselected note",
        "examples": [{"ja": "Never imported", "en": "Never imported"}],
    }]).encode()
    blobs.update({name: b"Synthetic test notice" for name in ("LICENSE", "NOTICE.md", "grammar-README.md")})
    source = {
        "id": "openjlpt", "name": "OpenJLPT", "licenseID": "CC-BY-SA-4.0",
        "licenseURL": "https://creativecommons.org/licenses/by-sa/4.0/",
        "attribution": "Synthetic test credit", "modifications": "Synthetic selection",
        "snapshot": {"revision": revision, "assets": {
            name: {
                "url": f"https://raw.githubusercontent.com/evanclan/OpenJLPT/{revision}/{path}",
                "sha256": hashlib.sha256(blobs[name]).hexdigest(),
            } for name, path in OPENJLPT_PATHS.items()
        }},
    }
    reference = {
        "id": "openjlpt:test-entry", "sourceID": "openjlpt", "targetLanguage": "ja",
        "contentLanguage": "en", "title": "試験用", "aliases": [], "entryID": "test-entry",
        "asset": "n5.json", "reviewedAt": "2026-12-10",
        "sourceURL": f"https://github.com/evanclan/OpenJLPT/blob/{revision}/data/json/grammar/n5.json",
        "selector": {"fields": ["meaning", "formation"]},
    }
    registry = {"schemaVersion": 1, "sources": [source], "references": [reference], "bindings": [
        {"ruleID": "grammar.ja.test", "ruleVersion": 3, "readerLanguage": "en",
         "references": [reference["id"]]},
    ]}
    return registry, blobs


class SourceSnapshotTests(unittest.TestCase):
    def cache_fixture(self, cache, registry, blobs):
        source = registry["sources"][0]
        for name, blob in blobs.items():
            atomic_write(cache / source["id"] / source["snapshot"]["revision"] / name, blob)

    def test_offline_resolution_keeps_selected_content_and_license_notices(self):
        registry, blobs = fixture()
        with tempfile.TemporaryDirectory() as directory:
            cache = Path(directory).resolve() / "cache"
            self.cache_fixture(cache, registry, blobs)
            with patch("reference_sources.urllib.request.urlopen", side_effect=AssertionError("network")):
                result = resolve_sources(registry, cache, offline=True)
            self.assertEqual(len(result["entries"]), 1)
            entry = result["entries"][0]
            self.assertIn("Synthetic fixture text", entry["excerpt"])
            self.assertNotIn("Unselected note", entry["excerpt"])
            self.assertNotIn("Never imported", entry["excerpt"])
            self.assertEqual(entry["examples"], [])
            self.assertEqual(result["notices"]["openjlpt-LICENSE"], blobs["LICENSE"])
            self.assertEqual(len(result["notices"]), 3)

    def test_offline_missing_notice_and_corrupt_cached_notice_fail_closed(self):
        registry, blobs = fixture()
        source = registry["sources"][0]
        with tempfile.TemporaryDirectory() as directory:
            cache = Path(directory).resolve()
            self.cache_fixture(cache, registry, blobs)
            notice = cache / "openjlpt" / source["snapshot"]["revision"] / "LICENSE"
            notice.unlink()
            with patch("reference_sources.urllib.request.urlopen", side_effect=AssertionError("network")):
                with self.assertRaisesRegex(ValueError, "Missing pinned source cache"):
                    resolve_sources(registry, cache, offline=True)
                notice.write_bytes(b"changed license")
                with self.assertRaisesRegex(ValueError, "checksum or size mismatch"):
                    resolve_sources(registry, cache, offline=True)

    def test_downloaded_asset_is_not_cached_until_verified(self):
        registry, blobs = fixture()
        source = registry["sources"][0]
        with tempfile.TemporaryDirectory() as directory:
            cache = Path(directory).resolve()
            with patch("reference_sources.urllib.request.urlopen", return_value=io.BytesIO(b"wrong bytes")):
                with self.assertRaisesRegex(ValueError, "checksum or size mismatch"):
                    read_asset(cache, source, "n5.json", offline=False)
            self.assertEqual(list(cache.rglob("*")), [])
            with patch("reference_sources.urllib.request.urlopen", return_value=io.BytesIO(blobs["n5.json"])):
                self.assertEqual(read_asset(cache, source, "n5.json", offline=False), blobs["n5.json"])
            with patch("reference_sources.MAX_ASSET_BYTES", 2):
                with self.assertRaisesRegex(ValueError, "checksum or size mismatch"):
                    read_asset(cache, source, "n5.json", offline=True)

    def test_symlink_cache_cannot_redirect_downloads(self):
        registry, _ = fixture()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            cache, elsewhere = root / "cache", root / "elsewhere"
            cache.mkdir()
            elsewhere.mkdir()
            (cache / "openjlpt").symlink_to(elsewhere, target_is_directory=True)
            with patch("reference_sources.urllib.request.urlopen", side_effect=AssertionError("network")):
                with self.assertRaisesRegex(ValueError, "symlink"):
                    read_asset(cache, registry["sources"][0], "LICENSE", offline=False)
            self.assertEqual(list(elsewhere.iterdir()), [])

    def test_registry_rejects_mutable_urls_wrong_licenses_and_unreviewed_selectors(self):
        registry, _ = fixture()
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory).resolve() / "registry.json"
            path.write_text(json.dumps(registry))
            load_registry(path)
            invalid = []
            for mutate in (
                lambda value: value["sources"][0]["snapshot"]["assets"]["n5.json"].update(url="https://example.org/n5.json"),
                lambda value: value["sources"][0].update(licenseID="CC-BY-4.0"),
                lambda value: value["references"][0].update(sourceURL=value["references"][0]["sourceURL"].replace("a" * 40, "b" * 40)),
                lambda value: value["references"][0].update(selector={"fields": ["examples"]}),
                lambda value: value["references"][0].update(entryID="different"),
            ):
                changed = copy.deepcopy(registry)
                mutate(changed)
                invalid.append(changed)
            for changed in invalid:
                with self.subTest(changed=changed):
                    path.write_text(json.dumps(changed))
                    with self.assertRaises(ValueError):
                        load_registry(path)

    def test_pin_requires_every_notice_from_the_original_revision(self):
        registry, _ = fixture()
        source = registry["sources"][0]
        del source["snapshot"]["assets"]["grammar-README.md"]
        with self.assertRaisesRegex(ValueError, "Incomplete pinned source assets"):
            validate_snapshot_source(source)

    def test_portable_snapshot_preserves_rule_identity_and_verifiable_attribution(self):
        registry, blobs = fixture()
        # Existing-source references remain in the canonical registry, but cannot
        # become unresolved foreign keys in this standalone selected-source bundle.
        registry["bindings"][0]["references"].insert(0, "takoboto:123")
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            self.cache_fixture(root / "cache", registry, blobs)
            resolved = resolve_sources(registry, root / "cache", offline=True)
            manifest = build_snapshot(registry, resolved, root / "output")
            catalog_bytes = (root / "output" / manifest["catalog"]).read_bytes()
            self.assertEqual(hashlib.sha256(catalog_bytes).hexdigest(), manifest["sha256"])
            catalog = json.loads(catalog_bytes)
            self.assertEqual(catalog["ruleLinks"], [{
                "ruleID": "grammar.ja.test", "ruleVersion": 3, "readerLanguage": "en",
                "references": ["openjlpt:test-entry"],
            }])
            self.assertNotIn("snapshot", catalog["sources"][0])
            self.assertEqual(catalog["sources"][0]["licenseID"], "CC-BY-SA-4.0")
            self.assertEqual(catalog["sources"][0]["noticeSHA256"], {
                name: registry["sources"][0]["snapshot"]["assets"][name]["sha256"]
                for name in ("LICENSE", "NOTICE.md", "grammar-README.md")
            })
            for name, digest in manifest["notices"].items():
                self.assertEqual(hashlib.sha256((root / "output" / name).read_bytes()).hexdigest(), digest)
            self.assertEqual(manifest, build_snapshot(registry, resolved, root / "output"))

    def test_notice_revision_changes_catalog_identity_and_rejects_mixed_generations(self):
        registry, blobs = fixture()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            self.cache_fixture(root / "cache", registry, blobs)
            resolved = resolve_sources(registry, root / "cache", offline=True)
            output = root / "output"
            original = build_snapshot(registry, resolved, output)
            original_bytes = (output / "manifest.json").read_bytes()
            changed_registry = copy.deepcopy(registry)
            changed = copy.deepcopy(resolved)
            changed["notices"]["openjlpt-NOTICE.md"] = b"Updated publisher credit notice"
            new_digest = hashlib.sha256(changed["notices"]["openjlpt-NOTICE.md"]).hexdigest()
            changed_registry["sources"][0]["snapshot"]["assets"]["NOTICE.md"]["sha256"] = new_digest
            for stale_registry, stale_resolved in [(registry, changed), (changed_registry, resolved)]:
                with self.assertRaisesRegex(ValueError, "notice checksum mismatch"):
                    build_snapshot(stale_registry, stale_resolved, output)
                self.assertEqual((output / "manifest.json").read_bytes(), original_bytes)
            missing = copy.deepcopy(resolved)
            del missing["notices"]["openjlpt-LICENSE"]
            with self.assertRaisesRegex(ValueError, "Missing or unexpected"):
                build_snapshot(registry, missing, output)
            current = build_snapshot(changed_registry, changed, output)
            self.assertNotEqual(current["identity"], original["identity"])
            catalog = json.loads((output / current["catalog"]).read_bytes())
            self.assertEqual(catalog["sources"][0]["noticeSHA256"]["NOTICE.md"], new_digest)
            self.assertEqual(current["notices"][f"notices/{new_digest}-openjlpt-NOTICE.md"], new_digest)

    def test_invalid_resolved_selections_cannot_replace_a_complete_snapshot(self):
        registry, blobs = fixture()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            self.cache_fixture(root / "cache", registry, blobs)
            resolved = resolve_sources(registry, root / "cache", offline=True)
            output = root / "output"
            build_snapshot(registry, resolved, output)
            original = {path.relative_to(output): path.read_bytes()
                        for path in output.rglob("*") if path.is_file()}
            changes = [
                lambda value: value["entries"].clear(),
                lambda value: value["entries"].append(copy.deepcopy(value["entries"][0])),
                lambda value: value["entries"][0].update(id="openjlpt:unregistered"),
                lambda value: value["entries"][0].update(sourceSHA256="b" * 64),
                lambda value: value["entries"][0].update(revision="b" * 40),
                lambda value: value["entries"][0].update(observedAt="2026-12-09"),
                lambda value: value["entries"][0].update(nativeEntryID="different-entry"),
                lambda value: value["entries"][0]["locator"].update(fields=["meaning", "notes"]),
                lambda value: value["entries"][0].update(contentLanguage="ja"),
                lambda value: value["entries"][0].update(aliases=["Unreviewed alias"]),
                lambda value: value["entries"][0].update(sourceURL="https://example.org/other"),
                lambda value: value["entries"][0].update(credits=[]),
                lambda value: value["entries"][0].update(examples=[{"sentence": "Unreviewed example"}]),
                lambda value: value["entries"][0].update(externalEntryID=123),
                lambda value: value["entries"][0].update(externalEntryID=None),
                lambda value: value["entries"][0].update(externalPageID=123),
                lambda value: value["entries"][0].update(sourceWikitextSHA256="b" * 64),
                lambda value: value["entries"][0].update(historyURL="https://example.org/unreviewed-history"),
                lambda value: value["entries"][0].update(body="Unreviewed source prose"),
                lambda value: value["entries"][0].pop("excerpt"),
                lambda value: value["entries"][0].update(excerpt=" \n "),
            ]
            for index, mutate in enumerate(changes):
                with self.subTest(index=index):
                    changed = copy.deepcopy(resolved)
                    mutate(changed)
                    with self.assertRaisesRegex(ValueError, "selected-source|canonical source selection"):
                        build_snapshot(registry, changed, output)
                    self.assertEqual(original, {path.relative_to(output): path.read_bytes()
                                                for path in output.rglob("*") if path.is_file()})

    def test_stale_selection_cannot_acquire_a_new_registry_pin(self):
        registry, blobs = fixture()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            self.cache_fixture(root / "cache", registry, blobs)
            resolved = resolve_sources(registry, root / "cache", offline=True)
            updated_registry = copy.deepcopy(registry)
            updated_registry["sources"][0]["snapshot"]["assets"]["n5.json"]["sha256"] = "b" * 64
            with self.assertRaisesRegex(ValueError, "canonical source selection"):
                build_snapshot(updated_registry, resolved, root / "output")
            self.assertFalse((root / "output").exists())

    def test_interrupted_publication_preserves_previous_manifest_and_notices(self):
        registry, blobs = fixture()
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory).resolve()
            self.cache_fixture(root / "cache", registry, blobs)
            resolved = resolve_sources(registry, root / "cache", offline=True)
            output = root / "output"
            old_manifest = build_snapshot(registry, resolved, output)
            old_bytes = (output / "manifest.json").read_bytes()
            updated_registry = copy.deepcopy(registry)
            updated = copy.deepcopy(resolved)
            updated["notices"]["openjlpt-LICENSE"] = b"Changed notice in a later revision"
            updated_registry["sources"][0]["snapshot"]["assets"]["LICENSE"]["sha256"] = hashlib.sha256(
                updated["notices"]["openjlpt-LICENSE"]
            ).hexdigest()

            def fail_manifest(path, blob):
                if path.name == "manifest.json":
                    raise OSError("interrupted publication")
                atomic_write(path, blob)

            with patch("reference_sources.atomic_write", side_effect=fail_manifest):
                with self.assertRaisesRegex(OSError, "interrupted publication"):
                    build_snapshot(updated_registry, updated, output)
            self.assertEqual((output / "manifest.json").read_bytes(), old_bytes)
            for name, digest in old_manifest["notices"].items():
                self.assertEqual(hashlib.sha256((output / name).read_bytes()).hexdigest(), digest)


if __name__ == "__main__":
    unittest.main()
