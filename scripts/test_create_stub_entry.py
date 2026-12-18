import unittest

from content import YAML_SCHEMA, load_yaml, validate
from create_stub_entry import build_markdown_stub, build_yaml_stub


class CreateStubEntryTests(unittest.TestCase):
    def test_yaml_stub_omits_filename_derived_identity_fields_and_validates(self):
        stub = build_yaml_stub("猫", "ja", "en", "grammar.ja.cat.test", variant=2)
        parsed = load_yaml(stub, "猫.v2.yaml")
        validate(parsed, YAML_SCHEMA, "猫.v2.yaml")
        self.assertEqual(parsed, {
            "ruleID": "grammar.ja.cat.test",
            "ruleVersion": 1,
            "examples": [],
        })

    def test_markdown_stub_contains_only_matching_h1(self):
        self.assertEqual(build_markdown_stub("猫"), "# 猫\n")


if __name__ == "__main__":
    unittest.main()
