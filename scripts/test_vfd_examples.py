import io
import unittest
from unittest.mock import patch

from content import validate_example_provenance, validate_source_content
from local_translation import AI_PREFIX
import vfd_examples as vfd


class VFDTests(unittest.TestCase):
    def setUp(self):
        self.header = "\t".join(vfd.HEADER) + "\n"
        self.body = '"A\nB"\timage\t1\tC\tD\nE\timage\t2\t F \tG\n'
        self.item = vfd.response(2, 4, " F ")
        self.data = {"ruleID": "fixture", "targetLanguage": "ja", "info": {}, "examples": [],
                     "exampleSentences": [self.item]}
        self.rows = [("ja", "A", 1, self.data)]

    def test_reads_only_the_spoken_response_and_accounts_for_multiline_rows(self):
        records = vfd.selected_rows(io.StringIO(self.header + self.body), {2})
        self.assertEqual(records, {2: self.item})
        self.assertEqual(self.item["sentence"], "F")
        self.assertTrue(self.item["provenance"]["original"]["url"].endswith("#L4"))
        with self.assertRaisesRegex(ValueError, "Missing"):
            vfd.selected_rows(io.StringIO(self.header + self.body), {3})
        with self.assertRaisesRegex(ValueError, "columns"):
            vfd.selected_rows(io.StringIO(self.header.replace("verbal_response", "text") + self.body), {1})
        with self.assertRaisesRegex(ValueError, "Invalid VFD"):
            vfd.selected_rows(io.StringIO(self.header + self.body.replace(" F ", "x")), {2})

    def test_admits_only_labeled_local_english_and_verifies_against_publisher(self):
        original = dict(self.item)
        self.item.update(translationOrigin="ai", translations={"en": AI_PREFIX + "B"})
        validate_source_content(self.rows)
        with patch.object(vfd, "read_selected", return_value={2: original}):
            self.assertEqual(vfd.verify(self.rows, None), 1)
        with patch.object(vfd, "read_selected", return_value={2: vfd.response(2, 4, "C")}):
            with self.assertRaisesRegex(ValueError, "publisher"):
                vfd.verify(self.rows, None)

    def test_variant_links_are_local_and_cannot_replace_publisher_words(self):
        original = dict(self.item)
        url = "https://example.org/guide"
        self.data.update(alternativeForms=["F"], info={"en": {"Guides": [{"url": url}]}})
        self.item.update(illustratedVariant={"form": "F", "guideURLs": [url]},
                         translationOrigin="ai", translations={"en": AI_PREFIX + "B"})
        validate_source_content(self.rows)
        with patch.object(vfd, "read_selected", return_value={2: original}):
            self.assertEqual(vfd.verify(self.rows, None), 1)
            with patch.dict(self.item, sentence="FF"), self.assertRaisesRegex(ValueError, "publisher"):
                vfd.verify(self.rows, None)
        with patch.dict(self.item["illustratedVariant"], guideURLs=[]), self.assertRaisesRegex(ValueError, "documented"):
            validate_source_content(self.rows)

    def test_rejects_different_field_origin_or_credit(self):
        for row, changes in [
            (self.item, {"translationOrigin": "human", "translations": {"en": "B"}}),
            (self.item["provenance"], {"attribution": "other"}),
            (self.item["provenance"]["sentenceDB"], {"field": "non_verbal_response"}),
            (self.item["provenance"]["sentenceDB"], {"line": 10}),
        ]:
            with patch.dict(row, changes):
                with self.assertRaises(ValueError):
                    validate_example_provenance(self.data, "ja", "fixture")
                with self.assertRaises(ValueError):
                    validate_source_content(self.rows)
