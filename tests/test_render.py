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

    def cite(self, path, *lines):
        """Replace the evidence of the layer holding `path`'s first hunk with `(side, line, explanation)` items."""
        hunk = next(h for h in self.snap["inventory"]["hunks"] if h["path"] == path)
        layer = next(l for l in self.plan["layers"] if hunk["id"] in l["hunk_ids"])
        layer["evidence"] = [{"hunk_id": hunk["id"], "side": side, "line": line, "explanation": note}
                             for side, line, note in lines]
        return hunk["id"]

    def test_a_line_cited_on_both_sides_gets_both_anchors_and_notes(self):
        # `@@ -1,2 +1,2 @@` ends with the unchanged line 2 on both sides, after a removed and an added line.
        hid = self.cite("src/retry.py", ("old", 2, "Old side note."), ("new", 2, "New side note."))
        self.assertIn(f'<span id="{hid}-old-2"></span><span id="{hid}-new-2"></span>'
                      '<span class="row context cited"><span class="ln">2</span><span class="ln">2</span> timeout = 10</span>'
                      '<span class="row note">Old side note.</span><span class="row note">New side note.</span>',
                      self.html())

    def test_no_newline_marker_is_not_counted_as_a_line(self):
        hid = self.cite("config-link", ("new", 1, "The link target."))
        # The fixture's dimension ratings cite the same line, so their note may follow this one.
        self.assertRegex(self.html(), re.escape(
            f'<span id="{hid}-new-1"></span><span class="row add cited"><span class="ln"></span>'
            '<span class="ln">1</span>+../config</span><span class="row note">The link target.</span>')
            + r'(<span class="row note">[^<]*</span>)*' + re.escape('<span class="row marker">\\ No newline at end of file</span>'))

    def test_every_link_has_a_target_and_ids_are_unique(self):
        self.cite("src/retry.py", ("old", 1, "Removed."), ("old", 2, "Old."), ("new", 2, "New."))
        html = self.html()
        ids = re.findall(r' id="([^"]+)"', html)
        self.assertEqual(len(ids), len(set(ids)))
        self.assertLessEqual(set(re.findall(r'href="#([^"]+)"', html)), set(ids))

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
