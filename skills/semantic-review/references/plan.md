# Plan contract, version 3

The machine-readable shape is [plan.schema.json](plan.schema.json).
`scripts/validate.py` also checks relationships that JSON Schema cannot express.
Unknown fields are rejected. Use JSON, without Markdown fences or duplicate keys.

The fetch command creates an incomplete `plan.json` template in the private run directory.
Replace it with this structure. Use actual snapshot IDs and hunk IDs.

```json
{
  "schema_version": 3,
  "snapshot_id": "copy from snapshot.json",
  "overview": "Explain the changed behavior and the review boundaries.",
  "review_order": ["L1"],
  "manual_ack": [],
  "attention_points": [{
    "layer": "L1",
    "field": "risks",
    "index": 0,
    "line": { "hunk_id": "copy the same hunk ID", "side": "new", "line": 12 }
  }],
  "layers": [{
    "id": "L1",
    "title": "Retry budget enforcement",
    "why": "The request loop and its tests define the same retry budget.",
    "attention": "high",
    "attention_reason": "The new exit condition changes failed-request handling; caller assumptions are unknown.",
    "summary": "Requests stop after the configured attempt count.",
    "affected_behavior": "Repeated failures now return an error sooner.",
    "risks": ["Callers may depend on the previous retry duration."],
    "uncertainties": ["The diff does not show the production retry settings."],
    "questions": ["Does the budget include the first attempt?"],
    "checks": ["Inspect the caller's timeout handling; not run."],
    "hunk_ids": ["copy an inventoried hunk ID"],
    "evidence": [{
      "hunk_id": "copy the same hunk ID",
      "side": "new",
      "line": 12,
      "explanation": "The loop exits when the attempt count reaches the budget."
    }],
    "tests": [],
    "test_note": "No tests are visible in this layer's diff; suggested checks are not run.",
    "depends_on": [],
    "dimensions": {
      "design": {
        "attention": "high",
        "reason": "The budget moves from each client into the shared loop, so callers can no longer set their own.",
        "evidence": [{
          "hunk_id": "copy the same hunk ID",
          "side": "new",
          "line": 12,
          "explanation": "The loop reads one budget for every caller."
        }],
        "question": "Should callers with tighter deadlines be able to override the budget?"
      },
      "readability": {
        "attention": "low",
        "reason": "The exit condition is one comparison next to the counter it reads.",
        "evidence": [{
          "hunk_id": "copy the same hunk ID",
          "side": "new",
          "line": 12,
          "explanation": "The comparison and the counter share a line."
        }],
        "question": "Is the counter's starting value clear without reading the caller?"
      },
      "naming_style_docs": {
        "attention": "not assessed",
        "reason": "No other retry settings were found at the recorded commits to compare naming against.",
        "evidence": [],
        "question": "Does max_attempts match how other settings in this service are named?"
      }
    }
  }]
}
```

Each evidence line must exist on its stated side within its referenced hunk.
Evidence must reference a hunk assigned to that layer. Paths and excerpts are derived from the inventory, never supplied by the plan.
Use the old side for removed lines. An empty side has no valid evidence lines.
`tests` items have exactly `hunk_id`, `description` and `status`. Status must be `not run`.
List relevant tests visible in the diff. Describe missing coverage and suggested checks in `test_note` and `checks`.
`dimensions` has exactly three entries: `design`, `readability` and `naming_style_docs`.
Each has exactly `attention`, `reason`, `evidence` and `question`.
Attention is `high`, `medium`, `low` or `not assessed`.
A rated dimension needs at least one evidence line, checked like layer evidence.
A `not assessed` dimension has an empty evidence list and a reason naming the missing context.
A dimension `question` may be an empty string. Leave it empty when the layer's own questions cover it.
`risks`, `uncertainties`, `questions` and `checks` may be empty lists. Leave them empty rather than pad them.
Every other guidance field requires text. For uncertainty, describe a specific context gap or explain what the available evidence resolves.
Factual percentages, such as alert thresholds and Git similarity values, are allowed.
Do not give numerical confidence scores or imply that code is safe.
The validator rejects common confidence-percentage wording. It cannot determine the meaning of every sentence; human review remains required.

`attention_points` ranks at most five layer items, most important first. The report numbers them under "Start here".
Each names a layer, a list (`risks`, `uncertainties`, `questions` or `checks`) and an index into that list.
Its `line` must exist in a hunk of that layer, like evidence, but has no explanation: the item's own text is shown.
An item can be ranked once. A plan whose layers list any such item must rank at least one.

`manual_ack` must contain exactly the file IDs from `inventory.manual_review`.
The renderer always shows the inventory's reasons, even when the plan only acknowledges those IDs.
It never replaces an unsupported file with a text coverage claim.
Every text hunk must appear once across `hunk_ids`. No layer may be empty.
`review_order` must contain each layer exactly once. Dependencies must appear earlier in that order.
An empty text diff has no layers and an empty review order. Its manual entries still require acknowledgement.

The snapshot ID binds the plan to the complete recorded snapshot, including its raw diff and metadata.
It detects accidental changes; it is not a signature against an attacker who can rewrite local files.
