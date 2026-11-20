import copy
import unittest

from helpers import plan, snapshot
from inventory import ReviewError, inventory
from validate import VERDICTS, validate


class ValidationTests(unittest.TestCase):
    def setUp(self):
        self.snap = snapshot()
        self.plan = plan(self.snap)

    def test_valid_plan(self):
        self.assertIs(validate(self.plan, self.snap), self.plan)

    def test_missing_duplicate_and_invented_hunks(self):
        variants = []
        missing = copy.deepcopy(self.plan)
        missing["layers"].pop()
        missing["review_order"].pop()
        variants.append(missing)
        duplicate = copy.deepcopy(self.plan)
        duplicate["layers"][1]["hunk_ids"].append(duplicate["layers"][0]["hunk_ids"][0])
        variants.append(duplicate)
        invented = copy.deepcopy(self.plan)
        invented["layers"][0]["hunk_ids"] = ["H" + "f" * 24]
        variants.append(invented)
        for value in variants:
            with self.subTest(value=value["review_order"]), self.assertRaises(ReviewError):
                validate(value, self.snap)

    def test_required_guidance_fields(self):
        for field in self.plan["layers"][0]:
            invalid = copy.deepcopy(self.plan)
            del invalid["layers"][0][field]
            with self.subTest(field=field), self.assertRaises(ReviewError):
                validate(invalid, self.snap)
        for field in ("title", "why", "attention_reason", "summary", "affected_behavior", "test_note"):
            invalid = copy.deepcopy(self.plan)
            invalid["layers"][0][field] = "  "
            with self.subTest(field=field), self.assertRaises(ReviewError):
                validate(invalid, self.snap)

    def test_invalid_references_and_tests(self):
        for field, value in [("line", 999), ("line", True), ("line", 0), ("side", "head"),
                             ("hunk_id", self.plan["layers"][1]["hunk_ids"][0])]:
            invalid = copy.deepcopy(self.plan)
            invalid["layers"][0]["evidence"][0][field] = value
            with self.subTest(field=field), self.assertRaises(ReviewError):
                validate(invalid, self.snap)
        invalid = copy.deepcopy(self.plan)
        invalid["layers"][0]["tests"] = [{"hunk_id": invalid["layers"][0]["hunk_ids"][0],
                                          "description": "budget test", "status": "passed"}]
        with self.assertRaises(ReviewError):
            validate(invalid, self.snap)

    def test_manual_exclusions_cannot_be_hidden(self):
        self.plan["manual_ack"].pop()
        with self.assertRaises(ReviewError):
            validate(self.plan, self.snap)

    def test_bound_to_snapshot_and_strict_fields(self):
        for key, value in [("snapshot_id", "0" * 64), ("schema_version", True), ("schema_version", 3),
                           ("extra", "invented")]:
            invalid = copy.deepcopy(self.plan)
            invalid[key] = value
            with self.subTest(key=key), self.assertRaises(ReviewError):
                validate(invalid, self.snap)

    def test_attention_levels_and_percentages(self):
        for attention in ("high", "medium", "low"):
            self.plan["layers"][0]["attention"] = attention
            validate(self.plan, self.snap)
        for value in ("99% confident", "99 percent safe", "98.5% confidence", "Confidence: 99%", "Confidence score is 98 percent"):
            self.plan["layers"][0]["attention_reason"] = value
            with self.assertRaises(ReviewError):
                validate(self.plan, self.snap)
        self.plan["layers"][0]["attention"] = "safe"
        with self.assertRaises(ReviewError):
            validate(self.plan, self.snap)

    def test_factual_percentages_are_allowed_throughout_guidance(self):
        values = ["The PR raises the alert threshold from 50% to 80%.",
                  "similarity index 100%", "5 percent of quota"]
        self.plan["overview"] = values[0]
        layer = self.plan["layers"][0]
        for key in ("title", "why", "attention_reason", "summary", "affected_behavior", "test_note"):
            layer[key] = values[0]
        for key in ("risks", "uncertainties", "questions", "checks"):
            layer[key] = values
        layer["evidence"][0]["explanation"] = values[1]
        layer["tests"] = [{"hunk_id": layer["hunk_ids"][0], "description": values[2], "status": "not run"}]
        validate(self.plan, self.snap)

    def test_dimension_verdicts_and_evidence(self):
        dims = self.plan["layers"][0]["dimensions"]
        evidence = dims["trade_offs"]["evidence"]
        for key, verdicts in VERDICTS.items():
            for verdict in verdicts:
                dims[key].update(verdict=verdict, evidence=evidence)
                validate(self.plan, self.snap)
            dims[key].update(verdict="not checked", evidence=[])
            validate(self.plan, self.snap)
        dims["trade_offs"].update(verdict="questionable", evidence=evidence)
        other_hunk = self.plan["layers"][1]["hunk_ids"][0]
        # Another dimension's verdict, an attention level and the old field are all refused.
        for change in ({"verdict": "clear"}, {"verdict": "high"}, {"verdict": ["justified"]}, {"verdict": "not checked"},
                       {"evidence": []}, {"reason": " "}, {"question": " "}, {"question": None},
                       {"reason": "99% confident"}, {"attention": "low"},
                       {"evidence": [dict(evidence[0], line=999)]},
                       {"evidence": [dict(evidence[0], hunk_id=other_hunk)]}):
            invalid = copy.deepcopy(self.plan)
            invalid["layers"][0]["dimensions"]["trade_offs"].update(change)
            with self.subTest(change=change), self.assertRaises(ReviewError):
                validate(invalid, self.snap)

    def test_lists_and_dimension_questions_may_be_empty(self):
        layer = self.plan["layers"][0]
        for key in ("risks", "uncertainties", "questions", "checks"):
            layer[key] = []
        for rating in layer["dimensions"].values():
            rating["question"] = ""
        # The fixture ranks this layer's risk, so the point moves to the next layer's.
        self.plan["attention_points"][0].update(layer="L2", line={
            key: self.plan["layers"][1]["evidence"][0][key] for key in ("hunk_id", "side", "line")})
        validate(self.plan, self.snap)
        layer["risks"] = [" "]
        with self.assertRaises(ReviewError):
            validate(self.plan, self.snap)

    def test_attention_points(self):
        point = self.plan["attention_points"][0]
        other_hunk = self.plan["layers"][1]["hunk_ids"][0]
        for change in ({"layer": "L99"}, {"field": "evidence"}, {"index": 1}, {"index": -1}, {"index": True},
                       {"line": dict(point["line"], hunk_id=other_hunk)}, {"line": dict(point["line"], line=999)},
                       {"line": dict(point["line"], explanation="extra")}, {"text": "copied"}, {"layer": ["L1"]},
                       {"field": ["risks"]}):
            invalid = copy.deepcopy(self.plan)
            invalid["attention_points"][0].update(change)
            with self.subTest(change=change), self.assertRaises(ReviewError):
                validate(invalid, self.snap)
        repeated = copy.deepcopy(self.plan)
        repeated["attention_points"].append(copy.deepcopy(point))
        too_many = copy.deepcopy(self.plan)
        too_many["attention_points"] = [dict(point, layer=layer["id"], line={
            key: layer["evidence"][0][key] for key in ("hunk_id", "side", "line")}) for layer in self.plan["layers"]] * 2
        unranked = copy.deepcopy(self.plan)
        unranked["attention_points"] = []
        for value in (repeated, too_many, unranked):
            with self.subTest(points=len(value["attention_points"])), self.assertRaises(ReviewError):
                validate(value, self.snap)
        for layer in unranked["layers"]:
            for key in ("risks", "uncertainties", "questions", "checks"):
                layer[key] = []
        validate(unranked, self.snap)

    def test_dimensions_are_exact(self):
        for change in ("drop", "extra", "field"):
            invalid = copy.deepcopy(self.plan)
            dims = invalid["layers"][0]["dimensions"]
            if change == "drop":
                del dims["readability"]
            elif change == "extra":
                dims["security"] = copy.deepcopy(dims["trade_offs"])
            else:
                dims["trade_offs"]["score"] = 3
            with self.subTest(change=change), self.assertRaises(ReviewError):
                validate(invalid, self.snap)

    def test_review_order_and_dependency_cycles(self):
        self.plan["layers"][1]["depends_on"] = ["L1"]
        validate(self.plan, self.snap)
        for order in (list(reversed(self.plan["review_order"])), ["L1"], self.plan["review_order"] + ["L1"]):
            invalid = copy.deepcopy(self.plan)
            invalid["review_order"] = order
            with self.assertRaises(ReviewError):
                validate(invalid, self.snap)
        self.plan["layers"][0]["depends_on"] = ["L2"]
        with self.assertRaises(ReviewError):
            validate(self.plan, self.snap)

    def test_empty_diff_has_no_layers(self):
        snap = snapshot()
        snap.update(diff="", files=[], inventory=inventory("", []))
        validate(plan(snap), snap)


if __name__ == "__main__":
    unittest.main()
