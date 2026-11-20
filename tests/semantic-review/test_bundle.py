import ast
import json
import unittest

from helpers import ROOT
from validate import DIMENSIONS, LAYER_FIELDS, NOT_CHECKED, VERDICTS


class BundleTests(unittest.TestCase):
    def test_portable_frontmatter_and_required_resources(self):
        skill = ROOT / "skills" / "semantic-review"
        content = (skill / "SKILL.md").read_text()
        front = content.split("---\n", 2)[1]
        entries = dict(line.split(": ", 1) for line in front.strip().splitlines())
        self.assertEqual(set(entries), {"name", "description"})
        self.assertEqual(entries["name"], "semantic-review")
        self.assertRegex(entries["name"], r"^[a-z0-9]+(?:-[a-z0-9]+)*$")
        self.assertLessEqual(len(entries["name"]), 64)
        self.assertTrue(entries["description"].strip())
        self.assertLessEqual(len(entries["description"]), 1024)
        self.assertFalse(any(c in entries["description"] for c in "<>"))
        for resource in ("scripts/review.py", "scripts/inventory.py", "scripts/validate.py", "scripts/render.py",
                         "scripts/github_objects.py", "references/plan.md", "references/plan.schema.json",
                         "references/review-guidance.md", "assets/report.css"):
            self.assertTrue((skill / resource).is_file(), resource)
        self.assertNotIn("[TODO:", content)

    def test_schema_contract_matches_validator_fields(self):
        schema = json.loads((ROOT / "skills/semantic-review/references/plan.schema.json").read_text())
        layer = schema["properties"]["layers"]["items"]
        self.assertEqual(set(layer["required"]), LAYER_FIELDS)
        self.assertEqual(set(layer["properties"]), LAYER_FIELDS)
        self.assertFalse(layer["additionalProperties"])
        dimensions = layer["properties"]["dimensions"]
        self.assertEqual(set(dimensions["required"]), set(DIMENSIONS))
        self.assertEqual(set(dimensions["properties"]), set(DIMENSIONS))
        for key in DIMENSIONS:
            verdicts = dimensions["properties"][key]["allOf"][1]["properties"]["verdict"]["enum"]
            self.assertEqual(tuple(verdicts), VERDICTS[key] + (NOT_CHECKED,), key)

    def test_syntax_and_whitespace(self):
        paths = [ROOT / "README.md", ROOT / "CHANGELOG.md"]
        for folder in (ROOT / "skills", ROOT / "tests", ROOT / "docs"):
            paths.extend(p for p in folder.rglob("*") if p.suffix in (".py", ".md", ".json", ".css"))
        for path in paths:
            content = path.read_text()
            with self.subTest(path=path.relative_to(ROOT)):
                self.assertTrue(not content or content.endswith("\n"))
                self.assertFalse(any(line.rstrip() != line for line in content.splitlines()))
                if path.suffix == ".py":
                    ast.parse(content, filename=str(path))
                if path.suffix == ".md":
                    self.assertNotIn(", and ", content)
                    self.assertNotIn(", or ", content)
                    self.assertNotIn("\u2014", content)
                    self.assertNotIn("\u2013", content)


if __name__ == "__main__":
    unittest.main()
