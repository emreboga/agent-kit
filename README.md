# agent-kit

Tools for working with AI coding agents in Claude Code and Codex.

| Tool | What it does |
| --- | --- |
| [semantic-review](docs/semantic-review.md) | Turns a GitHub pull request into a local HTML review guide that groups the diff into layers and says where to look first |

## Layout

Each kind of tool has its own top-level folder, with one subfolder per tool:

| Folder | Contents |
| --- | --- |
| [skills/](skills/) | Skills an agent loads on demand. Install one by copying its folder into the agent's skills directory. |
| [docs/](docs/) | One page per tool for the people using or changing it |
| [tests/](tests/) | One folder of tests per tool |

## Tests

Tests use only the Python standard library. Run one tool's tests by its folder:

```sh
python3 -B -m unittest discover -s tests/semantic-review
```

[CHANGELOG.md](CHANGELOG.md) lists changes for every tool.
