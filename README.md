# Semantic review skill

`semantic-review` turns a GitHub pull request into a local HTML guide that helps you review it. It runs inside Codex or Claude Code.

The agent groups the PR's diff into layers of related changes. Each layer says why its changes belong together and where to focus. It lists risks, questions and checks. It cites the diff lines behind each one. You still read the code and decide whether to approve.

The Python scripts fetch the PR, check the agent's plan and render the HTML. They never call a model. The skill doesn't run the PR's code, change your checkout or write to GitHub.

This is an unreleased pilot. Nobody has yet confirmed that either agent finds and runs the skill as intended. [PILOT.md](PILOT.md) lists what still needs checking before release.

## Requirements

- macOS with Python 3.9 or later and Git.
- The GitHub CLI (`gh`), logged in with read access to the PR and the repository contents.
- A Codex or Claude Code session. The skill needs no model API key of its own.
- A clone of the repository you're reviewing, with `origin` on GitHub.com.

`origin` can use `git@github.com:`, `https://github.com/` or `ssh://git@github.com/`. GitHub Enterprise and URLs with embedded credentials don't work.
A PR URL must match `origin`. If `origin` is your fork, review upstream PRs from an upstream clone.

## Install

Clone this private repository and check out a commit that has been reviewed. Don't assume the latest `main` has been.
From the root of that checkout, copy the whole `skills/semantic-review` folder into your agent's skills folder.

For Claude Code:

```sh
test -f skills/semantic-review/SKILL.md &&
test ! -e "$HOME/.claude/skills/semantic-review" &&
test ! -L "$HOME/.claude/skills/semantic-review" &&
mkdir -p "$HOME/.claude/skills" &&
cp -R skills/semantic-review "$HOME/.claude/skills/semantic-review"
```

For Codex:

```sh
test -f skills/semantic-review/SKILL.md &&
test ! -e "$HOME/.agents/skills/semantic-review" &&
test ! -L "$HOME/.agents/skills/semantic-review" &&
mkdir -p "$HOME/.agents/skills" &&
cp -R skills/semantic-review "$HOME/.agents/skills/semantic-review"
```

Both stop if a copy is already installed. To update, compare the installed folder with the new commit, then replace it.
Don't install the skill inside the repository you're reviewing. A PR could change the scripts it would then run.

Start a new agent session so it picks up the skill.
If it doesn't show up, see the [Claude Code](https://code.claude.com/docs/en/skills) or [Codex](https://learn.chatgpt.com/docs/build-skills) skills docs.

## Review a PR

Start your agent in the clone you're reviewing and send:

```text
# Claude Code
/semantic-review 123

# Codex
$semantic-review https://github.com/OWNER/REPO/pull/123
```

A bare number means a PR in `origin`. URLs must be plain, without a query string or `#` fragment.

The agent then:

1. Fetches a snapshot of the PR from GitHub and lists every diff hunk.
2. Groups the hunks into layers and writes them to `plan.json`.
3. Validates the plan. Every hunk must be in exactly one layer and every cited line must exist.
4. Checks GitHub once more for changes to the PR, then writes `report.html`.
5. Gives you the report's path. Open it in a browser beside the terminal.

Ask about any layer by its ID, for example "Walk me through L1."

## Reading the report

The report shows the commits it was built from, a suggested review order and the diff for every layer.

Each layer has an attention level of high, medium or low, with a reason. It also rates three things on the same scale: design and trade-offs, readability and complexity, then naming, style and docs.
A rating can also be `not assessed` when the agent lacked context, such as the repository's naming conventions. Every other rating cites a diff line.
These levels say where to look, not how good the code is. Low attention never means you can skip a change.

Tests and suggested checks always say `not run`, because the skill never runs them.

Some changes can't be reviewed as text. The report lists these under "Manual review required": binary files, submodule contents, symlinks and changes with no text, such as a mode change.

The report is a snapshot. STALE means the PR's base or head changed after the fetch. UNVERIFIED means the final check against GitHub failed.
In both cases, run a new review. Check the PR's current state yourself before approving, because the report can't see later changes.

## When it refuses to run

The skill stops instead of producing a partial guide. It stops when:

- GitHub won't return the full diff.
- The PR changes 3,000 files or more.
- The diff and GitHub's file list disagree.
- The diff has syntax the parser doesn't recognise.
- The diff isn't valid UTF-8 text or contains binary patch data.
- A file appears twice in the diff or switches between a file and a directory.
- GitHub's tree data for a changed file is missing or truncated.
- The PR changes while the snapshot is being fetched.

Each `git` or `gh` call has a 120-second timeout and a 64 MiB output limit.

## Running the scripts yourself

The agent runs these, but you may want them when something goes wrong.
Run them from the clone you're reviewing, using the installed copy of the skill.

```sh
skill="$HOME/.claude/skills/semantic-review"   # Codex: $HOME/.agents/skills/semantic-review
python3 "$skill/scripts/review.py" fetch 123
python3 "$skill/scripts/review.py" validate "$run"
python3 "$skill/scripts/review.py" render "$run"
```

`fetch` prints JSON with a `run_directory`. Use that as `$run`. It writes `snapshot.json` and an empty `plan.json` for the agent to fill in.
`validate` works offline. `render` validates again, checks GitHub and writes `report.html`.
The plan format is in [references/plan.md](skills/semantic-review/references/plan.md). Don't edit `snapshot.json`: the scripts check its hash.

| Exit code | Meaning |
| --- | --- |
| `0` | Success. For `render`, the PR had not changed at the final check. |
| `2` | Blocked: bad input, failed GitHub read or a storage problem such as wrong file permissions. Don't trust any `report.html` already in the folder. |
| `3` | `render` wrote a STALE or UNVERIFIED report. Start a new review. |

## Storage and privacy

Each run gets a private `review-*` folder under `~/.local/state/semantic-review`.
`fetch --output-root PATH` uses another folder, which must be outside the clone you're reviewing.
Folders must belong to you with mode `0700`. Files must have mode `0600`, so keep that mode if you replace `plan.json` with another tool.

Reports and snapshots can contain private source code. Don't commit, upload or attach them. Delete a run folder once you're done with it.

GitHub sees authenticated read requests. Your agent's provider sees the review context, under your account's existing policies. PR descriptions and comments aren't stored.

The report is static HTML with no JavaScript. Its Content Security Policy blocks every remote load. Its only outside link goes to the PR on GitHub.
Hidden Unicode characters, such as text direction overrides, show as visible markers with a warning. Don't copy marked lines as source code.

The agent is told to ignore instructions inside PR content. That is a prompt, not a sandbox. Your agent's tool permissions are what actually limit it.

## Development

Run the tests from this repository, not from a PR you're reviewing:

```sh
python3 -B -m unittest discover -s tests -v
git diff --check
```

The tests need only the standard library. They use synthetic diffs, temporary Git repositories and a fake `gh`.
They copy the skill into both install folders and run the full workflow, but never start an agent or call GitHub. They also check Python syntax, whitespace and a few Markdown rules.

To look at a report built from synthetic data:

```sh
python3 -B tests/make_preview.py
python3 -B tests/make_preview.py --hostile --unicode
```

Each command prints the path of a report in your temporary folder. Previews are marked as unverified.

| Path | What it holds |
| --- | --- |
| [skills/semantic-review/SKILL.md](skills/semantic-review/SKILL.md) | Instructions the agent follows |
| [scripts/](skills/semantic-review/scripts/) | `review.py` runs fetch, validate and render. The other scripts parse the diff, check the plan and build the HTML. |
| [references/](skills/semantic-review/references/) | Plan format, its JSON schema and guidance on building layers |
| [assets/report.css](skills/semantic-review/assets/report.css) | Styles embedded in each report |
| [tests/](tests/) | Tests, fixtures and the preview script |
| [PILOT.md](PILOT.md) | Manual checks done so far and what's left before release |
| [CHANGELOG.md](CHANGELOG.md) | Changes waiting for the first release |
