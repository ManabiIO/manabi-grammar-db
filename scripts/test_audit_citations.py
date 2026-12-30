from __future__ import annotations

import copy
import hashlib
import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from audit_citations import _answer_guide_errors, _audit_claim_ledgers, audit_citations, load_trusted_sources
from audit_guide_fragments import targets
from content import ROOT


class AuditCitationsTests(unittest.TestCase):
    def test_imported_answers_require_the_credited_guide_in_each_reader_locale(self):
        refs = {"jlse:1.1": {"sourceID": "jlse", "answerID": 1, "author": "Lee"}}
        link = {"url": "https://japanese.stackexchange.com/a/1",
                "name": "Japanese Language Stack Exchange · Lee · からして"}
        row = {"ruleID": "lesson", "referenceBindings": [{"readerLanguage": "en", "references": list(refs)}],
               "info": {"en": {"Guides": [link]}, "ja": {"Guides": [link]}}}
        self.assertFalse(list(_answer_guide_errors(row, refs)))
        for links in ([], [dict(link, name="Japanese Language Stack Exchange · Lee2 · Lee")],
                      [dict(link, url=link["url"] + "2")]):
            row["info"]["en"]["Guides"] = links
            self.assertIn("missing answer guide credit", next(_answer_guide_errors(row, refs)))

    def test_exact_url_approval_does_not_cover_another_video_or_an_extra_parameter(self):
        from audit_citations import check_trusted_url

        hosts = load_trusted_sources(ROOT / "references/trusted-sources.json")
        url = "https://www.youtube.com/watch?v=o5ooKDfo87k"
        self.assertIsNone(check_trusted_url(url, hosts)[0])
        for other in (url + "&list=123", url.replace("o5oo", "other"), "https://www.youtube.com/"):
            self.assertIn("allowedURLs", check_trusted_url(other, hosts)[0])

    def _make_minimal_repo(self) -> Path:
        root = Path(self.enterContext(tempfile.TemporaryDirectory(prefix="audit-citations-")))
        (root / "grammar-ja").mkdir()
        (root / "references").mkdir()
        (root / "docs").mkdir()
        (root / "docs/meaning-evidence.json").write_text(
            json.dumps({"schemaVersion": 1, "entries": []}), encoding="utf-8"
        )
        sha_a = "9a99c418147a88d42f2e45b2ae2a6a2677f66476d26e8babd3597934e8be1190"
        sha_b = "21db3087c49c9e05eaf50f735d5c704b971df20d206b56a079dee1f50bf3a6a9"
        (root / "references/registry.json").write_text(json.dumps({
            "schemaVersion": 1,
            "sources": [
                {
                    "id": "takoboto",
                    "name": "JGram via Takoboto",
                    "licenseID": "CC-BY-SA-2.0",
                    "licenseURL": "https://creativecommons.org/licenses/by-sa/2.0/",
                    "attribution": "JGram contributors and Takoboto.",
                    "modifications": "Selected fields.",
                    "release": {
                        "tag": "v0.6.0",
                        "commit": "b0e874fc6a8fb0e662d158da39ad639de684f215",
                        "repository": "https://github.com/aehlke/takoboto-grammar-db",
                        "assets": {
                            "grammar.sqlite": sha_a,
                            "release-manifest.json": sha_a,
                            "ATTRIBUTION.md": sha_a,
                            "LICENSE": sha_a,
                            "LICENSE-DATA.md": sha_a,
                            "PERMISSION.md": sha_a,
                        },
                    },
                },
                {
                    "id": "ninjal",
                    "name": "NINJAL",
                    "licenseID": "CC-BY-4.0",
                    "licenseURL": "https://creativecommons.org/licenses/by/4.0/",
                    "attribution": "NINJAL Research Department.",
                    "modifications": "Selected XML fields.",
                    "archiveSHA256": sha_b,
                },
            ],
            "references": [
                {
                    "id": "takoboto:1",
                    "sourceID": "takoboto",
                    "entryID": 1,
                    "title": "猫",
                    "aliases": [],
                    "targetLanguage": "ja",
                    "contentLanguage": "en",
                    "sourceURL": "https://takoboto.jp/bunpo/1/",
                },
                {
                    "id": f"ninjal:{sha_b[:16]}.1",
                    "sourceID": "ninjal",
                    "member": "猫.xml",
                    "memberSHA256": sha_b,
                    "sense": 1,
                    "title": "猫",
                    "targetLanguage": "ja",
                    "contentLanguage": "ja",
                    "reviewedAt": "2026-12-12",
                },
            ],
            "bindings": [
                {
                    "ruleID": "grammar.ja.cat",
                    "ruleVersion": 1,
                    "readerLanguage": "en",
                    "references": ["takoboto:1", f"ninjal:{sha_b[:16]}.1"],
                }
            ],
        }), encoding="utf-8")
        (root / "references/guide-pdfs.json").write_text(json.dumps({}), encoding="utf-8")
        (root / "references/trusted-sources.json").write_text(json.dumps({
            "schemaVersion": 1,
            "hosts": {
                "creativecommons.org": {
                    "name": "Creative Commons",
                    "tier": "corpus_provenance",
                    "humanMade": True,
                    "rationale": "Canonical license specifications.",
                },
                "github.com": {
                    "name": "GitHub",
                    "tier": "corpus_provenance",
                    "humanMade": True,
                    "allowedPathPrefixes": [
                        "/ManabiIO/manabi-grammar-db/blob/main/docs/",
                        "/aehlke/takoboto-grammar-db",
                    ],
                    "rationale": "Pinned corpus repositories and Manabi docs.",
                },
                "takoboto.jp": {
                    "name": "Takoboto",
                    "tier": "reference_lexicon",
                    "humanMade": True,
                    "rationale": "Pinned JGram archive.",
                },
                "en.wikibooks.org": {
                    "name": "English Wikibooks",
                    "tier": "reference_lexicon",
                    "humanMade": True,
                    "requireRevisionParam": "oldid",
                    "rationale": "Revision-pinned community textbook.",
                },
                "www.tofugu.com": {
                    "name": "Tofugu",
                    "tier": "human_authored_guide",
                    "humanMade": True,
                    "rationale": "Editorial team Japanese grammar guide.",
                },
                "www.aozora.gr.jp": {
                    "name": "Aozora Bunko",
                    "tier": "primary_attestation",
                    "humanMade": True,
                    "exampleLinkOnly": True,
                    "rationale": "Public-domain literary texts for Example attestations.",
                },
                "www2.ninjal.ac.jp": {
                    "name": "NINJAL",
                    "tier": "academic_institutional",
                    "humanMade": True,
                    "rationale": "National linguistics institute.",
                },
            },
        }), encoding="utf-8")
        (root / "grammar-ja/猫.yaml").write_text(
            "ruleID: grammar.ja.cat\nruleVersion: 1\njmdictId: 1467640\nexamples: []\n",
            encoding="utf-8",
        )
        (root / "grammar-ja/猫.en.md").write_text(
            "# 猫\n\n## Guides\n- [Tofugu: Cat](https://www.tofugu.com/japanese-grammar/cat/)\n",
            encoding="utf-8",
        )
        return root

    def test_live_repository_passes_full_citation_audit(self):
        errors, report = audit_citations(ROOT)
        self.assertEqual(errors, [])
        self.assertTrue(report["ok"])
        self.assertEqual(report["registry"]["unboundPoints"], 0)
        self.assertEqual(report["registry"]["unusedReferences"], 0)
        self.assertEqual(report["jmdict"]["unmappedPoints"], 0)
        self.assertEqual(report["externalLinks"]["pinnedPDFs"], report["externalLinks"]["usedPDFs"])

    def test_minimal_repo_passes_and_rejects_untrusted_host(self):
        root = self._make_minimal_repo()
        errors, report = audit_citations(root)
        self.assertEqual(errors, [])
        self.assertTrue(report["ok"])

        (root / "grammar-ja/猫.en.md").write_text(
            "# 猫\n\n## Guides\n- [Random Blog](https://unreviewed-blog.example/cat)\n",
            encoding="utf-8",
        )
        errors, _ = audit_citations(root)
        self.assertTrue(any("untrusted or unclassified source host" in e for e in errors), errors)

    def test_primary_attestation_host_requires_example_link_and_fragment(self):
        root = self._make_minimal_repo()
        (root / "grammar-ja/猫.en.md").write_text(
            "# 猫\n\n## Guides\n"
            "- [Tofugu: Cat](https://www.tofugu.com/japanese-grammar/cat/)\n"
            "- [Aozora](https://www.aozora.gr.jp/cards/1/files/1.html#:~:text=cat)\n",
            encoding="utf-8",
        )
        errors, _ = audit_citations(root)
        self.assertTrue(any("must be marked as an Example link" in e for e in errors), errors)

        (root / "grammar-ja/猫.en.md").write_text(
            "# 猫\n\n## Guides\n"
            "- [Tofugu: Cat](https://www.tofugu.com/japanese-grammar/cat/)\n"
            '- [Aozora](https://www.aozora.gr.jp/cards/1/files/1.html#:~:text=cat "Example")\n',
            encoding="utf-8",
        )
        errors, _ = audit_citations(root)
        self.assertEqual(errors, [])

    def test_generated_heading_ids_require_exact_pins_without_stale_entries(self):
        root = self._make_minimal_repo()
        hosts = root / "references/trusted-sources.json"
        doc = json.loads(hosts.read_bytes())
        doc["hosts"]["nihongokyoshi-net.com"] = load_trusted_sources(
            ROOT / "references/trusted-sources.json")["nihongokyoshi-net.com"]
        hosts.write_text(json.dumps(doc))
        url = "https://nihongokyoshi-net.com/lesson/#i-3"
        (root / "grammar-ja/猫.en.md").write_text(f"# 猫\n\n## Guides\n- [日本語NET]({url}:~:text=word)\n")
        for pins, expected in (({}, "missing or invalid"), ({url: "bad"}, "missing or invalid"),
                               ({url: "a" * 64, url + "4": "b" * 64}, "stale unused"), ({url: "a" * 64}, None)):
            (root / "references/guide-headings.json").write_text(json.dumps(pins))
            errors, report = audit_citations(root)
            if expected:
                self.assertTrue(any(expected in error for error in errors), errors)
            else:
                self.assertEqual(errors, [])
                self.assertEqual(report["externalLinks"]["pinnedHeadings"], 1)

    def test_supplement_heading_pins_are_required_and_used(self):
        root = self._make_minimal_repo()
        url = "https://nihongokyoshi-net.com/lesson/#2"
        (root / "references/supplement.json").write_text(json.dumps([{"guides": [{"url": url}]}]))
        self.assertTrue(any("missing or invalid heading pin" in e for e in audit_citations(root)[0]))
        (root / "references/guide-headings.json").write_text(json.dumps({url: "a" * 64}))
        self.assertEqual(audit_citations(root)[0], [])

    def test_unpinned_and_orphan_pdfs_are_rejected(self):
        root = self._make_minimal_repo()
        pdf_url = "https://www2.ninjal.ac.jp/papers/cat.pdf"
        (root / "grammar-ja/猫.en.md").write_text(
            f"# 猫\n\n## Guides\n- [NINJAL Paper]({pdf_url})\n",
            encoding="utf-8",
        )
        errors, _ = audit_citations(root)
        self.assertTrue(any("unpinned PDF guide URL" in e for e in errors), errors)

        (root / "references/guide-pdfs.json").write_text(
            json.dumps({pdf_url: "c" * 64, "https://www2.ninjal.ac.jp/papers/old.pdf": "d" * 64}),
            encoding="utf-8",
        )
        errors, _ = audit_citations(root)
        self.assertTrue(any("stale unused PDF pin" in e for e in errors), errors)

    def test_pdf_pins_bind_the_reviewed_page(self):
        root = self._make_minimal_repo()
        base = "https://www2.ninjal.ac.jp/papers/cat.pdf"
        (root / "references/guide-pdfs.json").write_text(json.dumps({base + "#page=8": "c" * 64}))
        for suffix, expected in (("#page=8", None), ("#page=9", "unpinned PDF"), ("", "unpinned PDF"),
                                 ("#page=0", "unsupported PDF"), ("#arbitrary", "unsupported PDF")):
            (root / "grammar-ja/猫.en.md").write_text(f"# 猫\n\n## Guides\n- [Paper]({base}{suffix})\n")
            errors, _ = audit_citations(root)
            if expected:
                self.assertTrue(any(expected in e for e in errors), errors)
            else:
                self.assertEqual(errors, [])

    def test_claim_ledger_archive_mismatch_is_rejected(self):
        root = self._make_minimal_repo()
        (root / "references/ninjal-usage-links.json").write_text(json.dumps({
            "schemaVersion": 1,
            "sourceID": "ninjal",
            "archiveSHA256": "0" * 64,
            "reviewedAt": "2026-12-12",
            "lists": {},
        }), encoding="utf-8")
        errors, _ = audit_citations(root)
        self.assertTrue(any("ninjal-usage-links.json: archiveSHA256 disagrees" in e for e in errors), errors)

    def test_trusted_sources_loader_rejects_non_human_entry(self):
        root = self._make_minimal_repo()
        trusted_path = root / "references/trusted-sources.json"
        data = json.loads(trusted_path.read_text(encoding="utf-8"))
        data["hosts"]["www.tofugu.com"]["humanMade"] = False
        trusted_path.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaisesRegex(ValueError, "humanMade=true"):
            load_trusted_sources(trusted_path)

    def test_guide_fragment_targets_include_qa_and_related_links(self):
        rows = [
            ("ja", "猫", 1, {
                "ruleID": "grammar.ja.cat",
                "info": {
                    "en": {
                        "Guides": [{"url": "https://www.tofugu.com/a#g"}],
                        "Q&A": [{"url": "https://japanese.stackexchange.com/a/1#q"}],
                        "Related": {"犬": [{"url": "https://guidetojapanese.org/b#r"}]},
                    }
                },
            })
        ]
        found = targets(rows)
        self.assertEqual(set(found.keys()), {
            "https://www.tofugu.com/a",
            "https://japanese.stackexchange.com/a/1",
            "https://guidetojapanese.org/b",
        })

    def test_adversarial_bypasses_are_rejected(self):
        from audit_citations import check_trusted_url

        root = self._make_minimal_repo()
        hosts = load_trusted_sources(root / "references/trusted-sources.json")

        # 1. Arbitrary GitHub repo, prefix-collision repo, and dot-segment traversal must fail.
        err, _ = check_trusted_url("https://github.com/random-user/ai-slop/blob/main/README.md", hosts)
        self.assertIsNotNone(err)
        self.assertIn("outside pinned allowedPathPrefixes", err)

        err, _ = check_trusted_url("https://github.com/aehlke/takoboto-grammar-db-evil/blob/main/README.md", hosts)
        self.assertIsNotNone(err)
        self.assertIn("outside pinned allowedPathPrefixes", err)

        for traversal_url in (
            "https://github.com/ManabiIO/manabi-grammar-db/blob/main/docs/../../evil/slop.md",
            "https://github.com/ManabiIO/manabi-grammar-db/blob/main/docs/%2e%2e/evil.md",
        ):
            err, _ = check_trusted_url(traversal_url, hosts)
            self.assertIsNotNone(err)
            self.assertIn("unsafe dot or backslash segments", err)

        # 2. Pinned GitHub path succeeds for corpus_provenance, but is forbidden in Guides.
        pinned_gh = "https://github.com/ManabiIO/manabi-grammar-db/blob/main/docs/talpco.md"
        err, _ = check_trusted_url(pinned_gh, hosts)
        self.assertIsNone(err)
        (root / "grammar-ja/猫.en.md").write_text(
            f"# 猫\n\n## Guides\n- [Repo Doc]({pinned_gh})\n", encoding="utf-8"
        )
        errors, _ = audit_citations(root)
        self.assertTrue(any("not allowed in this citation role" in e for e in errors), errors)

        # 3. Tracking query params on a trusted host must fail.
        (root / "grammar-ja/猫.en.md").write_text(
            "# 猫\n\n## Guides\n- [Tofugu](https://www.tofugu.com/japanese-grammar/cat/?utm_source=spam)\n",
            encoding="utf-8",
        )
        errors, _ = audit_citations(root)
        self.assertTrue(any("tracking query parameters" in e for e in errors), errors)

        # 4. Unpinned Wikibooks URL (missing ?oldid=) must fail.
        (root / "grammar-ja/猫.en.md").write_text(
            "# 猫\n\n## Guides\n- [Wikibooks](https://en.wikibooks.org/wiki/Japanese/Grammar)\n",
            encoding="utf-8",
        )
        errors, _ = audit_citations(root)
        self.assertTrue(any("must pin a positive 'oldid' revision parameter" in e for e in errors), errors)

        # 5. Corrupted internal ledger entries (jgram-annotations, ninjal-comparisons, wiktionary-relationships) must fail.
        (root / "grammar-ja/猫.en.md").write_text(
            "# 猫\n\n## Guides\n- [Tofugu: Cat](https://www.tofugu.com/japanese-grammar/cat/)\n",
            encoding="utf-8",
        )
        sha_a = "9a99c418147a88d42f2e45b2ae2a6a2677f66476d26e8babd3597934e8be1190"
        sha_b = "21db3087c49c9e05eaf50f735d5c704b971df20d206b56a079dee1f50bf3a6a9"
        (root / "references/jgram-annotations.json").write_text(json.dumps({
            "sourceID": "jgram-wayback",
            "archiveSHA256": sha_a,
            "reviewedAt": "2026-12-12",
            "positions": {"bad-key": [99999]},
        }), encoding="utf-8")
        (root / "references/ninjal-comparisons.json").write_text(json.dumps({
            "sourceID": "ninjal",
            "archiveSHA256": sha_b,
            "reviewedAt": "2026-12-12",
            "targets": {"bad-comp-key": "not-a-ninjal-id"},
            "forms": {},
        }), encoding="utf-8")
        (root / "references/wiktionary-relationships.json").write_text(json.dumps({
            "sourceID": "wiktionary",
            "reviewedAt": "2026-12-12",
            "senses": {"wiktionary:missing": "not-a-sha"},
            "groups": {"wiktionary:missing": {"line": 0, "kind": "bogus", "targets": [], "termsSHA256": "bad"}},
        }), encoding="utf-8")
        errors, _ = audit_citations(root)
        self.assertTrue(any("jgram-annotations.json: invalid position key" in e for e in errors), errors)
        self.assertTrue(any("jgram-annotations.json: invalid target entry IDs" in e for e in errors), errors)
        self.assertTrue(any("ninjal-comparisons.json: invalid comparison target key" in e for e in errors), errors)
        self.assertTrue(any("ninjal-comparisons.json: invalid target ID" in e for e in errors), errors)
        self.assertTrue(any("wiktionary-relationships.json: unknown sense ref" in e for e in errors), errors)
        self.assertTrue(any("wiktionary-relationships.json: invalid group record" in e for e in errors), errors)

    def test_see_also_ledger_checks_pin_attribution_date_and_registry_endpoints_offline(self):
        root = self._make_minimal_repo()
        path = root / "references/wiktionary-see-also.json"
        original = (ROOT / "references/wiktionary-see-also.json").read_bytes()
        path.write_bytes(original)
        registry = json.loads((ROOT / "references/registry.json").read_bytes())

        def errors_for(reg=registry):
            errors, checked = _audit_claim_ledgers(root, reg)
            return [error for error in errors if path.name in error], checked

        self.assertEqual(errors_for()[0], [])
        self.assertIn(path.name, errors_for()[1]["verifiedLedgers"])
        source = next(s for s in registry["sources"] if s["id"] == "wiktionary")
        source["attribution"] = ""
        self.assertIn("attribution", errors_for()[0][0])
        registry = json.loads((ROOT / "references/registry.json").read_bytes())
        changed = copy.deepcopy(registry)
        sense = next(r for r in changed["references"] if r["id"] == "wiktionary:ja-kai-question")
        sense["selector"]["definitionPath"] = [2]
        self.assertIn("changed Wiktionary See also sense", errors_for(changed)[0][0])

        for field, value, expected in [
            ("reviewedAt", "2026-02-30", "reviewedAt date"),
            ("sourceID", "jawiktionary", "source, license or attribution"),
        ]:
            review = json.loads(original)
            review[field] = value
            raw = json.dumps(review).encode()
            path.write_bytes(raw)
            self.assertIn("SHA-256", errors_for(registry)[0][0])
            with patch("wiktionary_relationships.SEE_ALSO_SHA256", hashlib.sha256(raw).hexdigest()):
                self.assertIn(expected, errors_for(registry)[0][0])

        review = json.loads(original)
        review["sections"]["wiktionary:ja-kai-question"]["terms"][0]["target"] = "wiktionary:unknown"
        raw = json.dumps(review).encode()
        path.write_bytes(raw)
        with patch("wiktionary_relationships.SEE_ALSO_SHA256", hashlib.sha256(raw).hexdigest()):
            self.assertIn("Wrong Wiktionary See also target", errors_for(registry)[0][0])

    def test_single_source_point_and_unpinned_bound_wiktionary_guide_are_rejected(self):
        root = self._make_minimal_repo()
        reg_path = root / "references/registry.json"
        reg = json.loads(reg_path.read_text(encoding="utf-8"))
        # Restrict bindings to only takoboto:1 and only a takoboto.jp Guide -> fails >=2 independent sources.
        reg["references"] = [reg["references"][0]]
        reg["bindings"][0]["references"] = ["takoboto:1"]
        reg_path.write_text(json.dumps(reg), encoding="utf-8")
        (root / "grammar-ja/猫.en.md").write_text(
            "# 猫\n\n## Guides\n- [Takoboto](https://takoboto.jp/bunpo/1/)\n", encoding="utf-8"
        )
        errors, _ = audit_citations(root)
        self.assertTrue(any("fewer than 2 independent human sources" in e for e in errors), errors)

        # Bind a Wiktionary entry and link unpinned /wiki/猫 -> fails bound Wiktionary pinning check.
        reg["sources"].append({
            "id": "wiktionary",
            "name": "English Wiktionary",
            "licenseID": "CC-BY-SA-4.0",
            "licenseURL": "https://creativecommons.org/licenses/by-sa/4.0/",
            "attribution": "Wiktionary contributors.",
            "modifications": "Selected sense.",
        })
        reg["references"].append({
            "id": "wiktionary:ja-neko",
            "sourceID": "wiktionary",
            "pageID": 123,
            "pageTitle": "猫",
            "revision": 999999,
            "wikitextSHA256": "c" * 64,
            "title": "猫",
            "aliases": [],
            "targetLanguage": "ja",
            "contentLanguage": "en",
            "reviewedAt": "2026-12-12",
            "selector": {"sectionPath": ["Japanese", "Noun"], "definitionPath": [1]},
        })
        reg["bindings"][0]["references"] = ["takoboto:1", "wiktionary:ja-neko"]
        reg_path.write_text(json.dumps(reg), encoding="utf-8")
        ts_path = root / "references/trusted-sources.json"
        ts = json.loads(ts_path.read_text(encoding="utf-8"))
        ts["hosts"]["en.wiktionary.org"] = {
            "name": "English Wiktionary",
            "tier": "reference_lexicon",
            "humanMade": True,
            "rationale": "Revision-pinned dictionary.",
        }
        ts_path.write_text(json.dumps(ts), encoding="utf-8")
        (root / "grammar-ja/猫.en.md").write_text(
            "# 猫\n\n## Guides\n- [Wiktionary](https://en.wiktionary.org/wiki/%E7%8C%AB#Noun)\n",
            encoding="utf-8",
        )
        errors, _ = audit_citations(root)
        self.assertTrue(any("bound Wiktionary guide for '猫' must pin an 'oldid' revision" in e for e in errors), errors)


if __name__ == "__main__":
    unittest.main()
