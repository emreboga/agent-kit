# Semantic review skill

Build a layered HTML guide for a GitHub pull request in Codex or Claude Code.
The human reviews the changes and decides whether to approve. The skill never comments, approves, merges or modifies a PR.

This is an unreleased pilot implementation. Wider sharing and releases require human review and completion of the pilot gates.
The source currently lives in this checkout. No new remote repository or release is created by the implementation.

## Requirements

Use macOS, Python 3.9 or later, Git and an authenticated GitHub CLI.
Run from the intended repository clone with a GitHub.com `origin` remote.
Use existing gh authentication and the existing agent session. No separate model key, service or package manager is needed.
Prefer read-only GitHub access where your account setup supports it. The script cannot reduce an existing token's permissions.
Private repositories need Pull requests read access and Contents read access for comparison and tree metadata.

## Install a reviewed version

After human approval, maintain the source in a private GitHub repository and publish reviewed release tags.
Choose a reviewed tag in that private source clone. Copy the **entire** skill directory, including scripts, references and assets.
The commands below are manual installation examples. Do not run them before reviewing the release contents.

```sh
# From the private skill source clone, after selecting a reviewed release tag:
test ! -e "$HOME/.agents/skills/semantic-review" &&
test ! -L "$HOME/.agents/skills/semantic-review" &&
mkdir -p "$HOME/.agents/skills" &&
cp -R skills/semantic-review "$HOME/.agents/skills/semantic-review"

# For Claude Code:
test ! -e "$HOME/.claude/skills/semantic-review" &&
test ! -L "$HOME/.claude/skills/semantic-review" &&
mkdir -p "$HOME/.claude/skills" &&
cp -R skills/semantic-review "$HOME/.claude/skills/semantic-review"
```

Run each block only when its `test` succeeds. For updates, compare the old and reviewed directories before replacing the installation.
Keep the reviewed user installation outside the checkout being reviewed. Direct project installations inside that checkout are unsupported in this MVP.
Scripts installed inside the reviewed checkout could be changed by the PR. Do not execute them as review tools.
Do not copy reports into the installation. Verify discovery in a fresh agent session after installation.
See [Codex skills](https://developers.openai.com/codex/skills) and [Claude Code skills](https://code.claude.com/docs/en/skills).

GitHub CLI also documents [a skill command](https://cli.github.com/manual/gh_skill).
Private-source installation and both destination layouts remain unverified here. Manual installation is the MVP distribution method.

## Use

Start the agent inside the repository being reviewed. Invoke the installed skill explicitly:

```text
# Codex
$semantic-review https://github.com/OWNER/REPO/pull/123

# Claude Code
/semantic-review 123
```

The agent fetches a snapshot, reads its hunks and writes a structured plan.
Validation checks exact hunk accounting and evidence references before rendering the HTML guide.
Open the reported local `report.html` path beside the terminal. Ask follow-ups with layer IDs, such as “Walk me through L3.”
The report has navigation and readable excerpts. It has no progress state, commenting controls, scripts or browser-to-agent connection.

For troubleshooting, the deterministic steps are:

```sh
python3 /installed/semantic-review/scripts/review.py fetch 123
# The agent writes plan.json in the returned private run directory.
python3 /installed/semantic-review/scripts/review.py validate /private/run-directory
python3 /installed/semantic-review/scripts/review.py render /private/run-directory
```

Quote actual paths containing spaces. `fetch --output-root /private/output-root` changes where new run directories are created.
On macOS, `/tmp` resolves to `/private/tmp` and `/var` resolves to `/private/var`. The requested directory is preserved through those aliases.
Exit `0` means the command succeeded. For rendering, it also means base and head matched at the recorded final check time.
Exit `2` means blocked input, access, validation or storage. Exit `3` means a visibly stale or unverified report requiring a rerun.
A failed rerender removes its previous `report.html`, so an old successful report does not remain at that run's report path.

## Snapshot and coverage boundary

GitHub's raw PR diff is the source. The script never calculates a replacement from a local merge base.
It reconciles each file and text change count with the paginated REST file list and the PR totals.
It checks hunk ranges, complete bodies, unique file mappings and the base and head before and after fetching.
It reads relevant Git tree metadata for every changed file to verify blob identities and file modes.
These checks detect omitted mode changes and distinguish unchanged contents from a truncated binary diff.
It traverses directory metadata without fetching blobs or following symlinks. Unavailable or truncated tree metadata blocks the snapshot.
GitHub's comparison API supplies the old-side context SHA. The raw PR diff remains the source of text hunks.
Rendering checks the SHAs again. A failed final check produces an unverified report with a failure exit code.
Before approving, verify the current PR state yourself. Changes after the final check cannot update a static report.

Every inventoried text hunk belongs to exactly one semantic layer. Evidence line references must exist inside the stated hunk and side.
Binary contents, submodule contents, symlink effects and changes without text hunks remain explicit manual-review boundaries.
Submodule pointer hunks and symlink target hunks are still mapped to layers.
Metadata-only renames, mode changes and empty-file changes appear in the changed-file inventory and manual-review list.
Deletions and renames with text changes retain their text hunks and old-side evidence.

The script fails closed when content cannot be reliably inventoried. It never substitutes per-file API patches for the raw diff.
Missing files, missing hunks, invalid ranges, unknown syntax and mismatched counts block a report.
GitHub limits the [file-list endpoint](https://docs.github.com/en/rest/pulls/pulls#list-pull-requests-files) to 3,000 files.
This MVP rejects PRs at that ceiling. GitHub can also refuse a raw diff below that ceiling.
Each subprocess has a 120-second timeout. Each fetched response and persisted input file has a 64 MiB acceptance limit.
Responses are captured before that size check, so this is not a streaming memory bound.
Diffs must use supported Git unified syntax and strict UTF-8. Unsupported encodings and binary patch payloads block generation.
File-to-directory transitions block when a path identifies a directory or traversal would follow a file on the other side.
These compatibility limits fail closed.
Type changes represented by repeated diff sections for one path also block generation, including regular-file-to-symlink replacements.
Binary sections with nonzero reported text counts block generation because text coverage cannot be established.
The agent must stop if its context budget cannot support reading every hunk. Parser completeness does not overcome model context limits.

Matching counts and valid references establish text accounting, not correct semantic grouping or useful guidance.
Attention labels explain evidence and uncertainty. They are not confidence scores and low-attention changes still require review.
Tests and suggested checks are always labeled `not run`. The skill does not execute reviewed code, dependencies or test commands.

## Privacy and storage

Default output: `~/.local/state/semantic-review/review-*/`.
Each run contains `snapshot.json`, `plan.json`, `report.html` and `freshness.json` after rendering.
The snapshot includes the raw diff, selected PR metadata, relevant object identities and the derived inventory.
It excludes PR descriptions and comments.
Directories use mode `0700`; files use `0600`. Symlink outputs, hard-linked files and outputs inside the reviewed checkout are rejected.
The scripts do not change the checkout, fetch Git objects or execute hooks. Invocation suppresses Python bytecode writes.
Do not commit, upload or attach these outputs. They may contain private source code.
Delete a run's directory in Finder when it is no longer needed. Delete the output root to remove all runs.
Additional context saved by the agent belongs inside that private run directory and should be deleted with it.

Generation is not fully offline or on-premises. GitHub receives authenticated read requests.
The selected agent provider processes supplied context under the company's existing account and policies.
The HTML report itself needs no server, CDN or network requests to open. Its PR link navigates only when a human clicks it.
All untrusted content is escaped as text. A restrictive CSP blocks scripts, remote resources, frames and forms.
Directional controls, format controls, non-ASCII spaces and other hidden controls appear as visible Unicode markers with a warning.
Those display substitutions preserve the original snapshot. Report excerpts containing markers should not be copied as source code.
The report contains no JavaScript. Its CSS is bundled locally and embedded with a CSP hash.

Prompt instructions are not a sandbox. The agent must treat PR content and model output as untrusted data.
Existing tool permissions remain the enforcement boundary. Local hashes detect accidental edits, not a local attacker who can rewrite the snapshot.
Owner-only storage does not protect against another process running as the same user or a compromised browser or CLI.
Review scripts and release contents before installing them for a team.

## Development checks

Run all deterministic checks from this repository root:

```sh
python3 -B -m unittest discover -s tests -v
git diff --check
```

The suite uses Python's standard library, synthetic diffs, temporary Git repositories and a fake gh executable.
It exercises parser counts, unusual Git-quoted paths, unsupported content, pagination, incomplete responses and base/head races.
It checks validation, hostile HTML escaping, CSP hashes, private files and GET-only command construction.
The full CLI test copies the complete skill into a clean directory and checks that the synthetic reviewed tree remains unchanged.
It does not demonstrate discovery or model behavior in either terminal agent.

Generate local synthetic previews without GitHub or model calls:

```sh
python3 -B tests/make_preview.py
python3 -B tests/make_preview.py --hostile
python3 -B tests/make_preview.py --hostile --unicode
```

These previews are labeled synthetic and unverified. Their layers test rendering rather than semantic grouping quality.
Fixtures contain no company code. Large and unavailable responses are tested without downloading private PRs.

## Troubleshooting

- Access failure: check `gh` authentication and PR read access privately. Never paste tokens or debug output into the agent.
- Wrong repository: use the intended clone. PR URLs must match its GitHub.com origin. Enterprise hosts are outside this MVP.
- Coverage failure: compare the raw diff and file metadata. Do not bypass validation or replace missing data with a local diff.
- Permission failure: choose an owner-only directory outside the checkout. Existing output roots must already have mode `0700`.
- Plan failure: use [the plan contract](skills/semantic-review/references/plan.md). Fix the plan without editing its snapshot or validator.
- Stale or unverified: fetch a new snapshot and regenerate the plan. Never carry progress or approval across snapshots.

## Human review before release

Follow [the pilot and release gates](PILOT.md). Stop before remote creation, a release tag or any sharing until a human approves.
Live GitHub comparisons, clean agent discovery and five representative human reviews remain release gates.
No marketplace, custom installer, service, persistent progress or automatic GitHub write action is included.
