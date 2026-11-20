# semantic-review

`semantic-review` turns a GitHub pull request into a local HTML review guide. It runs inside Codex or Claude Code.

The agent groups the diff into layers of related changes. Each layer explains why its changes belong together and where to focus, with risks, questions and checks tied to cited diff lines.
Python scripts fetch the PR, validate the agent's grouping and render the report. The skill only reads from GitHub and never runs the PR's code.

## Install

From the root of this repository:

```sh
cp -R skills/semantic-review ~/.claude/skills/   # Claude Code
cp -R skills/semantic-review ~/.agents/skills/   # Codex
```

Don't install it inside a repository you review with it, since a PR could change its scripts.

## Review a PR

From a clone of the target repository:

```text
/semantic-review 123                                       # Claude Code
$semantic-review https://github.com/OWNER/REPO/pull/123   # Codex
```

`origin` must point to GitHub.com and a PR URL must match it.

The agent fetches a snapshot of the PR, groups every diff hunk into layers in `plan.json` and validates it. Validation fails unless each hunk is in exactly one layer and every cited line exists.
Rendering checks GitHub again and writes `report.html`. Ask about a layer by ID, for example "Walk me through L1."

## Reading the report

Each layer has a focus level (high, medium or low) with a reason: how much of your time it needs. Low never means skip.
Each layer also gets a verdict on three dimensions, with the line that prompted it:

- Trade-offs: what the change gains and gives up. Justified, questionable or costly.
- Readability: how easily people and coding agents can understand and safely change it. Clear, dense or tangled.
- Docs: whether code comments and public docs match the change. Complete, gaps or stale.

`Not checked` means the agent lacked the context to judge. Hover a verdict for its reason.

The report opens with "Start here": up to five items the agent ranked across all layers, each linking to its line. A rail lists the layers in review order. Each layer folds.
Each layer's diff highlights the lines its evidence cites, with the explanation under each one. Ranked lines carry their number. The other lines still need review.
Files and cited lines link to the PR's changes on GitHub, which show its current state rather than the snapshot.

Tests and suggested checks are always `not run`. Binary files, submodules, symlinks and changes with no text are listed under "Manual review required".

STALE means the PR's base or head changed after the fetch. UNVERIFIED means the final GitHub check failed. Either way, run a new review.

The skill fails closed. Incomplete or unparseable diffs, counts that disagree with GitHub, PRs with 3,000 files or more and PRs that change mid-fetch all block the report.

## Storage and privacy

Runs go under `~/.local/state/semantic-review` (`--output-root` to change). Folders must be `0700` and files `0600`.
Snapshots and reports contain source code, so treat them as private.

The report is static HTML with no JavaScript and a CSP that blocks remote loads. Hidden Unicode characters show as visible markers.
The agent is told to ignore instructions in PR content. That's a prompt, not a sandbox: your agent's tool permissions are the real limit.

## Development

```sh
python3 -B -m unittest discover -s tests/semantic-review -v
python3 -B tests/semantic-review/make_preview.py --hostile --unicode   # synthetic report preview
```

Tests use only the standard library, a fake `gh` and synthetic diffs.

### How it works

The scripts before the agent make its output checkable. They list every hunk first, so validation can prove nothing was skipped and no cited line was invented.
They also catch truncated diffs from GitHub and pin the PR to one version.

- `review.py fetch` reads the PR, file list, raw diff and tree data from GitHub. Tree reads go through `github_objects.py`, which never fetches file contents or follows symlinks.
- `inventory.py` parses the diff and cross-checks it against GitHub's counts, modes and blob IDs. Anything missing or unrecognised blocks the run.
- The result is `snapshot.json`. Its SHA-256 is the snapshot ID, which later steps recompute.
- **Agent:** reads the snapshot, groups the hunks into layers and writes `plan.json` against that ID.
- `validate.py` checks that every hunk is in exactly one layer and every cited line exists.
- `render.py` escapes everything into static HTML.
- `review.py render` rechecks the PR's base and head on GitHub and marks the report STALE if either moved.

| Path | Contents |
| --- | --- |
| [SKILL.md](../skills/semantic-review/SKILL.md) | Agent instructions |
| [scripts/](../skills/semantic-review/scripts/) | `review.py` entry point, diff parser, validator and renderer |
| [references/](../skills/semantic-review/references/) | Plan format, JSON schema and layering guidance |
| [tests/semantic-review/](../tests/semantic-review/) | Tests, fixtures and preview script |
| [semantic-review-pilot.md](semantic-review-pilot.md) | Manual checks and release criteria |
