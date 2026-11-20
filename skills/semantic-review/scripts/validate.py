"""Validate structure and references. Semantic quality still needs a human."""

import re

from inventory import require


LAYER_FIELDS = {"id", "title", "why", "attention", "attention_reason", "summary",
                "affected_behavior", "risks", "uncertainties", "questions", "checks",
                "hunk_ids", "evidence", "tests", "test_note", "depends_on", "dimensions"}
# The renderer shows these labels in this order. A key added here also needs a schema entry and VERDICTS.
DIMENSIONS = {"trade_offs": "Trade-offs", "readability": "Readability", "docs": "Docs"}
# Each dimension's verdicts, from no concern to a concern. The renderer styles them by that position.
VERDICTS = {"trade_offs": ("justified", "questionable", "costly"),
            "readability": ("clear", "dense", "tangled"),
            "docs": ("complete", "gaps", "stale")}
NOT_CHECKED = "not checked"
# The lists an attention point can name, in the order the renderer shows them.
POINT_FIELDS = ("risks", "uncertainties", "questions", "checks")
MAX_POINTS = 5
PLAN_VERSION = 4
PLAN_FIELDS = {"schema_version", "snapshot_id", "overview", "review_order", "manual_ack", "attention_points", "layers"}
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


def line_in_layer(ref, layer, hunks):
    require(ref["hunk_id"] in layer["hunk_ids"], "Evidence points outside its layer.")
    require(ref["side"] in ("old", "new") and type(ref["line"]) is int, "Invalid evidence line reference.")
    hunk = hunks[ref["hunk_id"]]
    start, count = hunk[ref["side"] + "_start"], hunk[ref["side"] + "_count"]
    require(start <= ref["line"] < start + count, "Evidence line is outside the hunk.")


def evidence_lines(value, layer, hunks):
    require(isinstance(value, list), "Evidence must be a list.")
    for evidence in value:
        obj(evidence, {"hunk_id", "side", "line", "explanation"})
        line_in_layer(evidence, layer, hunks)
        prose(evidence["explanation"])


def attention_points(value, layers, hunks):
    """The plan's ranked "Start here" list. Each point names a layer's own item, so its text is never copied."""
    require(isinstance(value, list) and len(value) <= MAX_POINTS, f"Expected at most {MAX_POINTS} attention points.")
    seen = set()
    for point in value:
        obj(point, {"layer", "field", "index", "line"})
        require(isinstance(point["layer"], str) and point["layer"] in layers and point["field"] in POINT_FIELDS,
                "Attention point names an unknown item.")
        items = layers[point["layer"]][point["field"]]
        require(type(point["index"]) is int and 0 <= point["index"] < len(items), "Attention point names an unknown item.")
        key = (point["layer"], point["field"], point["index"])
        require(key not in seen, "Attention points repeat an item.")
        seen.add(key)
        obj(point["line"], {"hunk_id", "side", "line"})
        line_in_layer(point["line"], layers[point["layer"]], hunks)
    # A guide that lists risks or questions but ranks none puts nothing at the top of the page.
    has_items = any(layer[field] for layer in layers.values() for field in POINT_FIELDS)
    require(bool(value) or not has_items, "Rank at least one risk, uncertainty, question or check as an attention point.")


def dimensions(value, layer, hunks):
    obj(value, set(DIMENSIONS))
    for key, rating in value.items():
        obj(rating, {"verdict", "reason", "evidence", "question"})
        require(rating["verdict"] in VERDICTS[key] + (NOT_CHECKED,), "Invalid dimension verdict.")
        prose(rating["reason"])
        # Optional, so a dimension doesn't have to repeat a question the layer already asks.
        require(isinstance(rating["question"], str), "Dimension question must be text.")
        if rating["question"]:
            prose(rating["question"])
        evidence_lines(rating["evidence"], layer, hunks)
        # A verdict without a cited line cannot be checked. "Not checked" cites nothing because nothing was judged.
        require(bool(rating["evidence"]) == (rating["verdict"] != NOT_CHECKED),
                "Verdicts need evidence; not checked dimensions must not cite any.")


def validate(plan, snapshot):
    obj(plan, PLAN_FIELDS)
    require(type(plan["schema_version"]) is int and plan["schema_version"] == PLAN_VERSION,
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
        for key in POINT_FIELDS:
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
    attention_points(plan["attention_points"], {layer["id"]: layer for layer in plan["layers"]}, hunks)
    return plan
