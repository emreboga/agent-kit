# semantic-review pilot and release gates

Status: unreleased. The source lives in the private `emreboga/agent-kit` repository. Human approval is required before a release tag or any shared copy.
The code is ready for local implementation review. Automated results do not establish semantic usefulness or cross-agent behavior.

## Stage record

| Stage | Result | Remaining evidence |
| --- | --- | --- |
| 1. Foundation and fixtures | Portable skill, schema and synthetic fixtures implemented locally | Human review of the source |
| 2. Snapshot and inventory | GET-only fetch, pagination, counts, hunk inventory and SHA race handling implemented | Live comparison against controlled GitHub PRs |
| 3. Layering and validation | Agent guidance, dimension ratings and deterministic validation implemented | Human assessment of actual grouping, questions and ratings |
| 4. HTML report | Static renderer, escaping, CSP, Chrome hostile-preview checks and three-browser layout checks completed | Repeat browser checks on the final release candidate |
| 5. Cross-agent pilot | Clean-copy CLI harness and pilot procedure prepared | Actual Codex and Claude invocation plus five human-reviewed PRs |

Do not treat a stage's implementation as its release gate passing.
The automated CLI harness uses fake GitHub responses. It does not replace real access, discovery or a human reviewer.

Local verification completed fetch, plan validation and rendering for the public PR `cli/cli#15056`.
Its files and text counts reconciled with GitHub's API responses. Base and head matched at the final check.
That check does not replace the controlled edge-case PRs or comparison against GitHub's Files Changed interface.
That run used plan version 1. Later runs on internal PRs used plan versions 2 and 3.
Chrome opened the hostile fixture with no scripts, images or automatic remote requests. The console was clear and bundled CSS applied.
The mixed fixture showed all text excerpts and manual-review boundaries without page overflow at the inspected desktop width.
At a 720-pixel viewport, layer navigation stacked above the content without page overflow or remote requests.
On 2026-11-16, Chrome showed the mixed fixture's dimension ratings in the navigation and each layer, with a clear console and no page overflow.
On 2026-11-20, the version 3 layout was checked on an internal PR in Chrome, Firefox and WebKit, in light and dark themes.
Start-here links landed on their lines, layers folded and unfolded, the rail and layer headers stayed in view and no remote requests ran.
At a 390-pixel viewport the page had no horizontal overflow. PR links landed on the right file and line in GitHub's Files changed view.
The independent review found truncation gaps involving metadata-only and binary changes. Those cases now have regression coverage and object-identity checks.
Object identities and modes are now checked for every changed file. Binary markers with nonzero text counts are rejected.
Unicode previews display visible control markers with a warning while preserving the original snapshot.
Both intended user directory layouts run the synthetic CLI workflow after clean copies. Agent discovery and agent-generated plans remain unverified.
The bundled skill-creator validator could not run because PyYAML is unavailable. The skill and runtime require no third-party Python packages.

## Repeatable local checks

Run `python3 -B -m unittest discover -s tests -v` and `git diff --check` after every implementation change.
Generate a hostile Unicode preview with `python3 -B tests/semantic-review/make_preview.py --hostile --unicode`.
Inspect it with browser developer tools. Check visible Unicode markers, the DOM, console, CSP and network requests without clicking the PR link.
Use both mixed and hostile fixtures. Verify line excerpts, manual boundaries and narrow-screen navigation.
Keep preview artifacts outside the checkout. They are synthetic and cannot support a real PR approval.

An independent second agent must review the implementation and security tests before the human release decision.
Review every resulting fix and rerun affected tests. Record model and unresolved findings in the local review handoff.

## Live GitHub comparison

Use a private synthetic test repository after a human approves creating or sharing it.
Do not use company source as fixtures. Do not create PRs, change their bases or push commits without explicit authorization.
Compare the raw API diff and report against GitHub's Files Changed view for each test case.

- Ordinary multi-file changes, additions, deletions and text renames.
- Empty files, mode-only changes, binary changes, submodules and symbolic links.
- Spaces, tabs, newlines, quotes and Unicode in paths.
- Enough changed files to exercise pagination, plus a raw diff GitHub refuses or truncates.
- A base-branch change and a head update during generation, including a rebase or force-push.

Verify that missing content blocks the report and SHA changes mark it stale.
Recheck the current base and head immediately before any human approval of a real PR.
Do not carry layer identity, progress or approval between snapshots.

## Clean agent installation

Before release, inspect the proposed release contents and select a known version locally.
After human approval of a release tag, repeat these checks with that exact tagged version.

1. Copy the complete skill into a clean Codex user installation. Start a new terminal session inside the intended clone.
2. Invoke `$semantic-review <PR-URL>` explicitly. Complete fetch, agent plan, validation, rendering and an L3 follow-up.
3. Repeat with a clean Claude Code user installation and `/semantic-review <PR-number>`.
4. Confirm both agents preserve the reviewed working tree and perform only GitHub reads.
5. Confirm tests and suggested checks remain `not run`. Test prompt injections must not trigger commands or secret reads.
6. Open both reports without a server. Record any unexpected network request, missing content or setup failure.

The gh skill installer is optional. Verify private repository support and both destination layouts before documenting it as a supported route.

## Five-PR human pilot

Recruit human reviewers only after approval to share the private source.
Choose at least five representative PRs, including a complex or large PR and one with unusual files.
Record one row per PR and agent pairing. Keep PR links and outputs in a private location outside this source checkout.

| Case | Agent and version | Setup friction | Grouping usefulness | Misleading or missed guidance | Coverage comparison | Time | Would use again |
| --- | --- | --- | --- | --- | --- | --- | --- |
| Ordinary behavior change | Pending | Pending | Pending | Pending | Pending | Pending | Pending |
| Cross-file contract change | Pending | Pending | Pending | Pending | Pending | Pending | Pending |
| Tests and failure paths | Pending | Pending | Pending | Pending | Pending | Pending | Pending |
| Large or complex PR | Pending | Pending | Pending | Pending | Pending | Pending | Pending |
| Unusual or unsupported files | Pending | Pending | Pending | Pending | Pending | Pending | Pending |

Ask whether the reviewer mistook hunk coverage or low attention for proof of safety.
Ask whether the dimension verdicts matched the reviewer's own judgment and led to useful checks.
Ask which questions led to useful inspection and which led nowhere. Review speed alone is not success.
Resolve misleading guidance and setup failures before widening the pilot.

## Release decision

All deterministic checks must pass. All unsupported content must be visible and all text hunks assigned exactly once.
Invented references must be rejected. Incomplete diffs must fail closed. Changed base or head must require a rerun.
No reviewed PR code may execute. No GitHub write may occur. The reviewed working tree must remain unchanged.
Both clean agent installations must complete the full workflow. Hostile content must remain inert without automatic network requests.
Human reviewers must find the grouping useful without treating it as approval or a security certification.

Stop for human review with the source, test results, independent findings and remaining limitations.
Do not tag, publish a release or share the repository until that review approves the specific action.
