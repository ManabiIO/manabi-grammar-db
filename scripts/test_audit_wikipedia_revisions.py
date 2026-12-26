import copy
import unittest
from unittest.mock import patch

from audit_wikipedia_revisions import audit
import wikipedia_examples as wiki


class RevisionAuditTests(unittest.TestCase):
    def setUp(self):
        oid = next(k for k, (tag, _) in wiki.REVIEWED.items() if tag == wiki.EXACT)
        self.earlier = wiki.REVIEWED[oid][1]
        self.item = wiki.example("corpus-0000.normalized.zip", oid, "12", "A", "123", "甲。")
        self.rows = [("ja", "A", 1, {"ruleID": "a", "exampleSentences": [self.item]})]
        self.pages = {
            key: {"pageid": 12, "title": "A", "revisions": [
                {"revid": int(key), "timestamp": date, "slots": {"main": {"content": "[[甲]]。"}}}
            ]}
            for key, date in (("123", "2024-01-03T00:00:00Z"), (self.earlier, "2021-01-01T00:00:00Z"))
        }
        self.fetch = self.enterContext(patch.object(wiki, "fetch_history_page", side_effect=self.pages.__getitem__))
        self.enterContext(patch("audit_wikipedia_revisions.time.sleep"))

    def test_reuses_revisions_but_checks_each_placement_without_the_archive(self):
        self.rows.append(copy.deepcopy(self.rows[0]))
        with patch.object(wiki, "select", side_effect=AssertionError):
            self.assertEqual(audit(self.rows), (2, 2))
        self.assertEqual(self.fetch.call_count, 2)
        other = self.rows[1][-1]
        other["exampleSentences"][0]["sentence"] = "乙。"
        with self.assertRaisesRegex(ValueError, "inconsistent Wikipedia"):
            audit(self.rows)

    def test_both_records_need_matching_identity_dates_and_wording(self):
        for key, page in self.pages.items():
            rev = page["revisions"][0]
            for row, changes in [
                (page, {"pageid": 13}), (rev, {"revid": 99}), (rev, {"timestamp": ""}),
                (rev, {"timestamp": "2021-02-31T00:00:00Z"}), (rev, {"slots": None}),
                (rev["slots"]["main"], {"content": "甲！"}),
            ]:
                with self.subTest(oldid=key, change=changes), patch.dict(row, changes):
                    with self.assertRaisesRegex(ValueError, "a sent_"):
                        audit(self.rows)
        with patch.dict(self.pages["123"], title="B"), self.assertRaisesRegex(ValueError, "page move"):
            audit(self.rows)
        with patch.dict(self.pages["123"]["revisions"][0], timestamp="2020-01-01T00:00:00Z"):
            with self.assertRaisesRegex(ValueError, "predate"):
                audit(self.rows)
