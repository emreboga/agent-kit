"""Generate a synthetic guide outside the checkout. No GitHub or agent calls."""

import argparse
from pathlib import Path
import tempfile

from helpers import ROOT, plan, snapshot
from inventory import digest, inventory
from render import render
import review
from validate import validate


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--hostile", action="store_true")
    parser.add_argument("--unicode", action="store_true", help="Include hidden Unicode controls in the synthetic diff")
    args = parser.parse_args()
    snap = snapshot("hostile" if args.hostile else "mixed")
    if args.unicode:
        lines = snap["diff"].split("\n")
        in_hunk = False
        for index, line in enumerate(lines):
            if line.startswith("@@ "):
                in_hunk = True
            elif in_hunk and line.startswith("+"):
                lines[index] += " \u202e\u2066\u2069\u200b"
                break
        snap["diff"] = "\n".join(lines)
        snap["inventory"] = inventory(snap["diff"], snap["files"])
        snap["snapshot_id"] = digest({key: value for key, value in snap.items() if key != "snapshot_id"})
    guide = plan(snap)
    validate(guide, snap)
    run = review.create_run(str(Path(tempfile.gettempdir()).resolve() / "semantic-review-previews"), ROOT)
    review.write_json(run, "snapshot.json", snap)
    review.write_json(run, "plan.json", guide)
    freshness = {"status": "unverified", "message": "SYNTHETIC PREVIEW: no live PR was fetched or checked. Do not use for approval.",
                 "checked_at": "Not checked: synthetic fixture"}
    review.write(run, "report.html", render(snap, guide, freshness))
    print(run / "report.html")


if __name__ == "__main__":
    main()
