# Changelog

## Unreleased

### semantic-review

Portable semantic-review pilot implementation with GitHub snapshots, hunk accounting and static HTML guides.
Reports expose hidden Unicode controls. Custom output paths preserve macOS aliases and factual percentages are allowed in guidance.
Snapshot checks verify every changed file's identity and mode. Contradictory binary counts and unsupported type changes block generation.
Malformed GitHub tree responses block generation with a message instead of a Python traceback.
Plan version 2 rates each layer on design, readability and naming, with a cited line or `not assessed`. Version 1 plans are rejected.
Diff excerpts number every line and highlight cited lines with their explanation. Evidence links jump to the cited line.
Plan version 3 adds `attention_points`, a ranked list the report shows first as "Start here". Version 2 plans are rejected.
Plan version 4 replaces the dimension attention levels with verdicts that say whether a layer meets the bar. Version 3 plans are rejected.
The dimensions are trade-offs (justified, questionable or costly), readability for people and agents (clear, dense or tangled) and docs (complete, gaps or stale).
The report shows layer attention as Focus, apart from the verdicts.
Uncertainties are labelled "Uncertain" in the report, where they were "Open".
The report gains a layer rail, collapsible layers, light and dark themes and links from files and cited lines to the PR.
Risks, uncertainties, questions, checks and dimension questions may be empty. The guidance asks the agent to answer from code what it can, check claims about code outside the diff and reread the plan before validating.
Wider rollout and releases remain gated on human review, live cross-agent checks and the reviewer pilot.
