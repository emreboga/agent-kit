import hashlib
import re
import unittest

from helpers import plan, snapshot
from render import render
from validate import validate


FRESH = dict(status="current", message="Synthetic only", checked_at="now")
PR = "https://github.com/example/project/pull/42"


class DiffExcerptTests(unittest.TestCase):
    def setUp(self):
        self.snap = snapshot()
        self.plan = plan(self.snap)
        self.layer = self.plan["layers"][0]
        self.evidence = self.layer["evidence"][0]
        self.anchor = f'{self.evidence["hunk_id"]}-{self.evidence["side"]}-{self.evidence["line"]}'
        # These tests cite lines in L1 and L6, so the ranked point moves to L4's line, where it can't restyle them.
        l4 = self.plan["layers"][3]
        self.plan["attention_points"] = [{"layer": "L4", "field": "risks", "index": 0, "line": {
            key: l4["evidence"][0][key] for key in ("hunk_id", "side", "line")}}]
        self.point_line = tuple(self.plan["attention_points"][0]["line"].values())

    def html(self):
        validate(self.plan, self.snap)
        return render(self.snap, self.plan, FRESH)

    def cite(self, path, *lines):
        """Replace the evidence of the layer holding `path`'s first hunk with `(side, line, explanation)` items."""
        hunk = next(h for h in self.snap["inventory"]["hunks"] if h["path"] == path)
        layer = next(l for l in self.plan["layers"] if hunk["id"] in l["hunk_ids"])
        layer["evidence"] = [{"hunk_id": hunk["id"], "side": side, "line": line, "explanation": note}
                             for side, line, note in lines]
        for rating in layer["dimensions"].values():
            rating["evidence"] = layer["evidence"][:1] if rating["verdict"] != "not checked" else []
        return hunk["id"]

    def test_cited_line_is_highlighted_with_its_note(self):
        self.evidence["explanation"] = "The retry budget is read here."
        cited_row = re.search(rf'<span id="{self.anchor}"></span><span class="row \w+ cited">.*?'
                              r'<span class="row note">The retry budget is read here\.', self.html())
        # The ratings still cite the line with the old text, so it stays as its own tagged note.
        self.assertIsNotNone(cited_row)

    def test_only_cited_lines_are_highlighted(self):
        cited = {(e["hunk_id"], e["side"], e["line"]) for layer in self.plan["layers"]
                 for e in layer["evidence"] + [d for r in layer["dimensions"].values() for d in r["evidence"]]}
        # The ranked point's line is styled as a point instead.
        self.assertEqual(self.html().count(" cited\">"), len(cited - {self.point_line}))
        self.assertEqual(self.html().count(" point\">"), 1)

    def test_rows_carry_old_and_new_line_numbers(self):
        hunk = next(h for h in self.snap["inventory"]["hunks"] if h["old_count"] and h["new_count"])
        first = hunk["diff"].split("\n")[1]
        expected_old = hunk["old_start"] if first[0] in " -" else ""
        expected_new = hunk["new_start"] if first[0] in " +" else ""
        self.assertIn(f'<span class="ln">{expected_old}</span><span class="ln">{expected_new}</span>', self.html())

    def test_a_line_cited_on_both_sides_gets_both_anchors_and_notes(self):
        # `@@ -1,2 +1,2 @@` ends with the unchanged line 2 on both sides, after a removed and an added line.
        hid = self.cite("src/retry.py", ("old", 2, "Old side note."), ("new", 2, "New side note."))
        html = self.html()
        self.assertIn(f'<span id="{hid}-old-2"></span><span id="{hid}-new-2"></span>'
                      '<span class="row context cited"><span class="gut"></span><span class="ln">2</span>'
                      '<span class="ln">2</span> timeout = 10</span><span class="row note"><span class="tag">Trade-offs · Readability</span>'
                      'Old side note.</span><span class="row note">New side note.', html)

    def test_no_newline_marker_is_not_counted_as_a_line(self):
        hid = self.cite("config-link", ("new", 1, "The link target."))
        self.assertRegex(self.html(), re.escape(
            f'<span id="{hid}-new-1"></span><span class="row add cited"><span class="gut"></span><span class="ln"></span>'
            '<span class="ln">1</span>+../config</span><span class="row note"><span class="tag">Trade-offs · Readability</span>The link target.')
            + r'.*?' + re.escape('<span class="row marker">\\ No newline at end of file</span>'))

    def test_every_internal_link_has_a_target_and_ids_are_unique(self):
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
        # The trade-offs and readability verdicts cite the line with the same text, so their tags join one note.
        self.assertEqual(segment.count(explanation), 1)
        self.assertIn(f'<span class="tag">Trade-offs · Readability</span>{explanation}', segment)

    def test_empty_lists_and_dimension_questions_are_left_out(self):
        self.layer["risks"] = []
        for rating in self.layer["dimensions"].values():
            rating["question"] = ""
        layer = self.html().split(f'<details class="layer" id="{self.layer["id"]}" open>', 1)[1].split('<pre class="diff"', 1)[0]
        self.assertNotIn(">Risk<", layer)
        self.assertNotIn("Ask, ", layer)
        self.assertIn(">Ask<", layer)


class LayoutTests(unittest.TestCase):
    def setUp(self):
        self.snap = snapshot()
        self.plan = plan(self.snap)
        self.point = self.plan["attention_points"][0]

    def html(self):
        validate(self.plan, self.snap)
        return render(self.snap, self.plan, FRESH)

    def test_start_here_ranks_points_and_jumps_to_their_line(self):
        ref = self.point["line"]
        anchor = f'{ref["hunk_id"]}-{ref["side"]}-{ref["line"]}'
        risk = self.plan["layers"][0]["risks"][0]
        html = self.html()
        start = html.split('<section class="start" id="start">', 1)[1].split("</section>", 1)[0]
        self.assertIn(f'<span class="badge">1</span><div><span class="tag">Risk · L1</span>{risk}', start)
        self.assertIn(f'href="#{anchor}"', start)
        # The point's line is marked with its number, and the layer's list shows the same number.
        self.assertRegex(html, rf'<span id="{anchor}"></span><span class="row \w+ point"><span class="gut"><span class="badge">1</span>')
        self.assertIn(f'<li><span class="badge">1</span> <span class="tag">Risk</span>{risk}</li>', html)

    def test_points_sharing_a_line_both_show(self):
        layer = self.plan["layers"][0]
        self.plan["attention_points"].append(dict(self.point, field="questions"))
        html = self.html()
        ref = self.point["line"]
        segment = html.split(f'<span id="{ref["hunk_id"]}-{ref["side"]}-{ref["line"]}"></span>', 1)[1].split("</code>", 1)[0]
        self.assertIn('<span class="gut"><span class="badge">1</span></span>', segment)
        self.assertIn(f'<span class="badge">1</span> {layer["risks"][0]}', segment)
        self.assertIn(f'<span class="badge">2</span> {layer["questions"][0]}', segment)

    def test_start_here_names_the_old_side(self):
        old = next(l for l in self.plan["layers"] if l["evidence"][0]["side"] == "old")
        self.plan["attention_points"] = [{"layer": old["id"], "field": "risks", "index": 0, "line": {
            key: old["evidence"][0][key] for key in ("hunk_id", "side", "line")}}]
        start = self.html().split('<section class="start"', 1)[1].split("</section>", 1)[0]
        self.assertIn(f':{old["evidence"][0]["line"]} (old side)</a>', start)

    def test_rail_prompt_names_a_real_layer(self):
        self.assertIn("“Walk me through L1.”", self.html())

    def test_no_start_here_without_points(self):
        for layer in self.plan["layers"]:
            for field in ("risks", "uncertainties", "questions", "checks"):
                layer[field] = []
        self.plan["attention_points"] = []
        self.assertNotIn('class="start"', self.html())

    def test_layers_are_collapsible_and_open(self):
        html = self.html()
        for layer in self.plan["layers"]:
            self.assertIn(f'<details class="layer" id="{layer["id"]}" open><summary>', html)

    def test_rail_lists_every_layer_in_review_order(self):
        rail = self.html().split('<nav class="rail"', 1)[1].split("</nav>", 1)[0]
        self.assertEqual(re.findall(r'href="#(L\d+)"', rail), self.plan["review_order"])

    def test_files_and_cited_lines_link_to_the_pr(self):
        ref = self.point["line"]
        path = next(h["path"] for h in self.snap["inventory"]["hunks"] if h["id"] == ref["hunk_id"])
        file_link = f'{PR}/files#diff-{hashlib.sha256(path.encode()).hexdigest()}'
        html = self.html()
        self.assertIn(f'<a class="pr" href="{file_link}" rel="noreferrer" target="_blank">Open in PR</a>', html)
        line_link = f'{file_link}{"R" if ref["side"] == "new" else "L"}{ref["line"]}'
        self.assertIn(f'<a class="pr" href="{line_link}" rel="noreferrer" target="_blank">View in PR</a>', html)

    def test_files_without_notes_start_folded(self):
        first, second = self.plan["layers"][0], self.plan["layers"][2]
        path = next(h["path"] for h in self.snap["inventory"]["hunks"] if h["id"] == second["hunk_ids"][0])
        # Move the second layer's hunk into the first, where nothing cites it.
        first["hunk_ids"] += second["hunk_ids"]
        self.plan["layers"].remove(second)
        self.plan["review_order"].remove(second["id"])
        for layer in self.plan["layers"]:
            layer["depends_on"] = [d for d in layer["depends_on"] if d != second["id"]]
        html = self.html()
        self.assertIn(f'<details class="file"><summary><span class="path">{path}</span>'
                      '<span class="muted"> no notes, still review</span>', html)

    def test_dimensions_show_verdicts_and_layers_show_focus(self):
        layer = self.plan["layers"][0]
        layer["dimensions"]["docs"].update(verdict="stale", evidence=layer["evidence"][:1], reason="The comment says 5.")
        summary = self.html().split(f'<details class="layer" id="{layer["id"]}" open><summary>', 1)[1].split("</summary>", 1)[0]
        self.assertIn('<span class="pill medium">Focus: medium</span>', summary)
        self.assertIn('<span class="verdict minor" title="What the change gains and what it gives up. '
                      f'{layer["dimensions"]["trade_offs"]["reason"]}"><span class="icon" aria-hidden="true">!</span> '
                      'Trade-offs: Questionable</span>', summary)
        self.assertIn('<span class="icon" aria-hidden="true">\u2713</span> Readability: Clear</span>', summary)
        self.assertIn('<span class="verdict major" title="Whether code comments and public docs match the change. '
                      'The comment says 5."><span class="icon" aria-hidden="true">\u2715</span> Docs: Stale</span>', summary)

    def test_an_unchecked_dimension_says_so(self):
        summary = self.html().split("<summary>", 2)[1]
        self.assertIn('<span class="verdict unchecked"', summary)
        self.assertIn('<span class="icon" aria-hidden="true">\u2013</span> Docs: Not checked</span>', summary)

    def test_manual_review_is_a_warning(self):
        self.assertTrue(self.snap["inventory"]["manual_review"])
        self.assertIn('<div class="manual" role="note"><h2><span class="icon" aria-hidden="true">\u26a0\ufe0e</span> '
                      'Manual review required</h2>', self.html())

    def test_stale_state_is_marked(self):
        validate(self.plan, self.snap)
        html = render(self.snap, self.plan, dict(status="stale", message="STALE: head moved", checked_at="later"))
        self.assertIn('<p class="notice stale">STALE: head moved</p>', html)
        self.assertIn("<span>checked later</span>", html)


if __name__ == "__main__":
    unittest.main()
