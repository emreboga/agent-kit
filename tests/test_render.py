import re
import unittest

from helpers import plan, snapshot
from render import render


FRESH = dict(status="current", message="Synthetic only", checked_at="now")


class DiffExcerptTests(unittest.TestCase):
    def setUp(self):
        self.snap = snapshot()
        self.plan = plan(self.snap)
        self.layer = self.plan["layers"][0]
        self.evidence = self.layer["evidence"][0]
        self.anchor = f'{self.evidence["hunk_id"]}-{self.evidence["side"]}-{self.evidence["line"]}'

    def html(self):
        return render(self.snap, self.plan, FRESH)

    def test_cited_line_is_highlighted_with_its_explanation_and_linked(self):
        self.evidence["explanation"] = "The retry budget is read here."
        html = self.html()
        self.assertIn(f'<a href="#{self.anchor}">', html)
        cited_row = re.search(rf'<span id="{self.anchor}"></span><span class="row \w+ cited">.*?'
                              r'<span class="row note">([^<]*)</span>', html)
        self.assertIsNotNone(cited_row)
        self.assertEqual(cited_row[1], "The retry budget is read here.")

    def test_only_cited_lines_are_highlighted(self):
        cited = {(e["hunk_id"], e["side"], e["line"]) for layer in self.plan["layers"]
                 for e in layer["evidence"] + [d for r in layer["dimensions"].values() for d in r["evidence"]]}
        self.assertEqual(self.html().count(" cited\">"), len(cited))

    def test_rows_carry_old_and_new_line_numbers(self):
        hunk = next(h for h in self.snap["inventory"]["hunks"] if h["old_count"] and h["new_count"])
        first = hunk["diff"].split("\n")[1]
        expected_old = hunk["old_start"] if first[0] in " -" else ""
        expected_new = hunk["new_start"] if first[0] in " +" else ""
        self.assertIn(f'<span class="ln">{expected_old}</span><span class="ln">{expected_new}</span>', self.html())

    def test_identical_explanations_on_one_line_show_once(self):
        explanation = self.evidence["explanation"]
        for rating in self.layer["dimensions"].values():
            for evidence in rating["evidence"]:
                self.assertEqual((evidence["hunk_id"], evidence["line"], evidence["explanation"]),
                                 (self.evidence["hunk_id"], self.evidence["line"], explanation))
        segment = self.html().split(f'<span id="{self.anchor}"></span>', 1)[1].split("</code>", 1)[0]
        self.assertEqual(segment.count(explanation), 1)

    def test_empty_lists_and_dimension_questions_are_left_out(self):
        self.layer["risks"] = []
        for rating in self.layer["dimensions"].values():
            rating["question"] = ""
        article = self.html().split(f'<article id="{self.layer["id"]}">', 1)[1].split("</article>", 1)[0]
        self.assertNotIn("<h3>Risks</h3>", article)
        self.assertNotIn("Question: ", article)
        self.assertIn("<h3>Reviewer questions</h3>", article)


if __name__ == "__main__":
    unittest.main()
