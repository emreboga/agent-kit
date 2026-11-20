"""Synthetic review inputs shared by tests and the local preview."""

import json
from pathlib import Path
import sys


# tests/semantic-review/helpers.py, so the repository root is two folders up.
ROOT = Path(__file__).resolve().parents[2]
SCRIPTS = ROOT / "skills" / "semantic-review" / "scripts"
sys.path.insert(0, str(SCRIPTS))

from inventory import digest, inventory  # noqa: E402


def fixture(name="mixed"):
    base = Path(__file__).resolve().parent / "fixtures"
    return ((base / (name + ".diff")).read_text(),
            json.loads((base / (name + ".files.json")).read_text()))


def snapshot(name="mixed"):
    diff, files = fixture(name)
    snap = {"schema_version": 1, "repository": "example/project", "pr": 42,
            "title": "Synthetic retry budget change", "base_sha": "1" * 40, "head_sha": "2" * 40,
            "base_ref": "main", "fetched_at": "2026-01-01T00:00:00+00:00",
            "diff_base_sha": "1" * 40,
            "changed_files": len(files), "additions": sum(f["additions"] for f in files),
            "deletions": sum(f["deletions"] for f in files), "files": files,
            "diff": diff, "inventory": inventory(diff, files)}
    snap["snapshot_id"] = digest(snap)
    return snap


def plan(snap):
    hunks = snap["inventory"]["hunks"]
    layers = []
    for i, hunk in enumerate(hunks, 1):
        side = "new" if hunk["new_count"] else "old"
        layers.append({"id": f"L{i}", "title": "Inspect " + hunk["path"],
                       "why": "This fixture isolates one hunk to exercise deterministic validation.",
                       "attention": "medium", "attention_reason": "Changed behavior requires caller checks; runtime context is unavailable.",
                       "summary": "Synthetic change for parser and renderer checks.",
                       "affected_behavior": "The fixture does not describe a deployed application.",
                       "risks": ["The visible change could disagree with caller assumptions."],
                       "uncertainties": ["No production context is supplied by this fixture."],
                       "questions": ["Which callers depend on the previous behavior?"],
                       "checks": ["Inspect the affected callers; not run."],
                       "hunk_ids": [hunk["id"]], "evidence": [{"hunk_id": hunk["id"], "side": side,
                           "line": hunk[side + "_start"], "explanation": "The cited line is visible in the recorded diff."}],
                       "tests": [], "test_note": "Suggested checks are not run. Inspect test coverage manually.",
                       "depends_on": [], "dimensions": {
                           key: {"attention": attention, "reason": "The fixture supplies no codebase conventions to compare against."
                                 if attention == "not assessed" else "The cited line is the only visible change in this hunk.",
                                 "evidence": [] if attention == "not assessed" else [
                                     {"hunk_id": hunk["id"], "side": side, "line": hunk[side + "_start"],
                                      "explanation": "The cited line is visible in the recorded diff."}],
                                 "question": "Would a reader of this file expect this change here?"}
                           for key, attention in (("design", "medium"), ("readability", "low"),
                                                  ("naming_style_docs", "not assessed"))}})
    # The first layer's risk is ranked first, at the line its evidence cites.
    points = [{"layer": layers[0]["id"], "field": "risks", "index": 0,
               "line": {key: layers[0]["evidence"][0][key] for key in ("hunk_id", "side", "line")}}] if layers else []
    return {"schema_version": 3, "snapshot_id": snap["snapshot_id"],
            "overview": "Synthetic fixture preview. Human review of the actual PR remains required.",
            "review_order": [layer["id"] for layer in layers],
            "manual_ack": [f["file_id"] for f in snap["inventory"]["manual_review"]],
            "attention_points": points, "layers": layers}
