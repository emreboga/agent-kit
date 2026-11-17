"""Validate structure and references. Semantic quality still needs a human."""

import re

from inventory import require


LAYER_FIELDS = {"id", "title", "why", "attention", "attention_reason", "summary",
                "affected_behavior", "risks", "uncertainties", "questions", "checks",
                "hunk_ids", "evidence", "tests", "test_note", "depends_on", "dimensions"}
# The renderer shows these labels in this order. A key added here also needs a schema entry.
DIMENSIONS = {"design": "Design and trade-offs", "readability": "Readability and complexity",
              "naming_style_docs": "Naming, style and docs"}
DIMENSION_LEVELS = ("high", "medium", "low", "not assessed")
PERCENTAGE = r"\d+(?:\.\d+)?\s*(?:%|percent\b)"
CONFIDENCE_PERCENTAGE = re.compile(
    rf"\b{PERCENTAGE}\s*(?:confident|confidence|certain|certainty|safe|sure)\b|"
    rf"\b(?:confidence|certainty)(?:\s+score)?\s*(?::|=|is|of)?\s*{PERCENTAGE}", re.I)


def obj(value, keys):
    require(isinstance(value, dict) and set(value) == keys, "Object has missing or unknown fields.")


def prose(value):
    require(isinstance(value, str) and bool(value.strip()), "Required guidance is empty.")
    require(not CONFIDENCE_PERCENTAGE.search(value), "Confidence percentages are not allowed in guidance.")


def strings(value):
    require(isinstance(value, list), "Expected a list of guidance.")
    for item in value:
        prose(item)


def ids(value, allowed):
    require(isinstance(value, list) and all(isinstance(v, str) for v in value), "Expected reference IDs.")
    require(len(value) == len(set(value)) and set(value) <= allowed, "Duplicate or invented reference.")


def evidence_lines(value, layer, hunks):
    require(isinstance(value, list), "Evidence must be a list.")
    for evidence in value:
        obj(evidence, {"hunk_id", "side", "line", "explanation"})
        require(evidence["hunk_id"] in layer["hunk_ids"], "Evidence points outside its layer.")
        require(evidence["side"] in ("old", "new") and type(evidence["line"]) is int,
                "Invalid evidence line reference.")
        hunk = hunks[evidence["hunk_id"]]
        start, count = hunk[evidence["side"] + "_start"], hunk[evidence["side"] + "_count"]
        require(start <= evidence["line"] < start + count, "Evidence line is outside the hunk.")
        prose(evidence["explanation"])


def dimensions(value, layer, hunks):
    obj(value, set(DIMENSIONS))
    for rating in value.values():
        obj(rating, {"attention", "reason", "evidence", "question"})
        require(rating["attention"] in DIMENSION_LEVELS, "Invalid dimension attention level.")
        prose(rating["reason"])
        # Optional, so a dimension doesn't have to repeat a question the layer already asks.
        require(isinstance(rating["question"], str), "Dimension question must be text.")
        if rating["question"]:
            prose(rating["question"])
        evidence_lines(rating["evidence"], layer, hunks)
        # A rating without a cited line cannot be checked. "Not assessed" cites nothing because nothing was rated.
        require(bool(rating["evidence"]) == (rating["attention"] != "not assessed"),
                "Rated dimensions need evidence; not assessed dimensions must not cite any.")


def validate(plan, snapshot):
    obj(plan, {"schema_version", "snapshot_id", "overview", "review_order", "manual_ack", "layers"})
    require(type(plan["schema_version"]) is int and plan["schema_version"] == 2,
            "Unsupported plan version.")
    require(plan["snapshot_id"] == snapshot["snapshot_id"], "Plan belongs to a different snapshot.")
    prose(plan["overview"])
    inv = snapshot["inventory"]
    hunks = {h["id"]: h for h in inv["hunks"]}
    manual = {f["file_id"] for f in inv["manual_review"]}
    ids(plan["manual_ack"], manual)
    require(set(plan["manual_ack"]) == manual, "Manual review exclusions are not acknowledged.")
    require(isinstance(plan["layers"], list), "Expected layers.")
    layer_ids = []
    assigned = []
    for layer in plan["layers"]:
        obj(layer, LAYER_FIELDS)
        require(isinstance(layer["id"], str) and re.fullmatch(r"L[1-9][0-9]*", layer["id"]),
                "Layer ID must look like L1.")
        layer_ids.append(layer["id"])
        for key in ("title", "why", "attention_reason", "summary", "affected_behavior", "test_note"):
            prose(layer[key])
        require(layer["attention"] in ("high", "medium", "low"), "Invalid attention level.")
        # Empty is allowed. Requiring an item made agents invent risks for layers that change no behavior.
        for key in ("risks", "uncertainties", "questions", "checks"):
            strings(layer[key])
        ids(layer["hunk_ids"], set(hunks))
        require(bool(layer["hunk_ids"]), "A layer must contain a text hunk.")
        assigned.extend(layer["hunk_ids"])
        require(isinstance(layer["evidence"], list) and bool(layer["evidence"]), "Evidence is required.")
        evidence_lines(layer["evidence"], layer, hunks)
        dimensions(layer["dimensions"], layer, hunks)
        require(isinstance(layer["tests"], list), "Expected test evidence.")
        for test in layer["tests"]:
            obj(test, {"hunk_id", "description", "status"})
            require(test["hunk_id"] in layer["hunk_ids"], "Invented test reference.")
            prose(test["description"])
            require(test["status"] == "not run", "This guide cannot claim test execution.")
    require(len(layer_ids) == len(set(layer_ids)), "Duplicate layer ID.")
    require(len(assigned) == len(set(assigned)) and set(assigned) == set(hunks),
            "Every text hunk must appear in exactly one layer.")
    ids(plan["review_order"], set(layer_ids))
    require(set(plan["review_order"]) == set(layer_ids), "Review order must include every layer.")
    positions = {lid: i for i, lid in enumerate(plan["review_order"])}
    for layer in plan["layers"]:
        ids(layer["depends_on"], set(layer_ids))
        require(all(positions[dep] < positions[layer["id"]] for dep in layer["depends_on"]),
                "Review order violates a dependency or contains a cycle.")
    return plan
