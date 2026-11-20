#!/usr/bin/env python3
"""Read-only GitHub snapshot, validation and report commands. Standard library only."""

import sys

# Keep installed skill bundles unchanged when running the CLI.
sys.dont_write_bytecode = True

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
import tempfile

from inventory import ReviewError, digest, file_metadata, inventory, require
from github_objects import attach_identities
from render import render
from validate import PLAN_VERSION, validate


MAX_BYTES = 64 * 1024 * 1024
REPOSITORY = re.compile(r"[A-Za-z0-9-]+/[A-Za-z0-9_.-]+\Z")
SHA = re.compile(r"[0-9a-f]{40}\Z")


def now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def repository(value):
    require(isinstance(value, str) and REPOSITORY.fullmatch(value)
            and value.split("/")[1] not in (".", ".."), "Invalid GitHub repository identifier.")
    return value


def command(args, failure_message="Required command failed. Check tool availability and access."):
    env = os.environ.copy()
    # gh debug output can contain authentication details. Never forward its stderr.
    env.pop("GH_DEBUG", None)
    env.update({"GH_HOST": "github.com", "GH_PROMPT_DISABLED": "1",
                "GH_NO_UPDATE_NOTIFIER": "1", "GH_PAGER": "cat"})
    try:
        result = subprocess.run(args, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                env=env, timeout=120, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise ReviewError("Required command failed or timed out. Check tool availability and access.") from exc
    require(result.returncode == 0, failure_message)
    require(len(result.stdout) <= MAX_BYTES, "Response exceeds the 64 MiB local safety limit. No report generated.")
    try:
        return result.stdout.decode("utf-8", errors="strict")
    except UnicodeDecodeError as exc:
        raise ReviewError("Response is not valid UTF-8. No text coverage claim is possible.") from exc


def api(endpoint, diff=False):
    args = ["gh", "api", "--hostname", "github.com", "--method", "GET", endpoint,
            "-H", "Accept: application/vnd.github.diff" if diff else "Accept: application/vnd.github+json"]
    output = command(args, "GitHub read request failed. Check authentication, access, rate limits and diff availability.")
    return output if diff else strict_json(output)


def strict_json(value):
    def pairs(items):
        result = {}
        for key, item in items:
            require(key not in result, "JSON contains duplicate keys.")
            result[key] = item
        return result

    def constant(_):
        raise ReviewError("Non-finite JSON values are not allowed.")

    return json.loads(value, object_pairs_hook=pairs, parse_constant=constant)


def checkout():
    return Path(command(["git", "rev-parse", "--show-toplevel"],
                        "Cannot find the Git checkout. Run from the intended repository clone.").strip()).resolve()


def local_repository():
    origin = command(["git", "config", "--get", "remote.origin.url"],
                     "No readable origin remote is configured. Set origin to the intended GitHub repository.").strip()
    match = re.fullmatch(r"(?:git@github\.com:|https://github\.com/|ssh://git@github\.com/)([^/]+/[^/]+?)(?:\.git)?/?", origin)
    require(match is not None, "Origin must identify a GitHub.com repository without embedded credentials.")
    return repository(match[1])


def target(value, local):
    if re.fullmatch(r"[1-9][0-9]*", value):
        return local, int(value)
    match = re.fullmatch(r"https://github\.com/([^/]+/[^/]+)/pull/([1-9][0-9]*)/?", value)
    require(match is not None, "Use a positive PR number or a GitHub.com PR URL.")
    repo = repository(match[1])
    require(repo.lower() == local.lower(), "PR repository does not match this checkout's origin. Stop and confirm the intended clone.")
    return repo, int(match[2])


def metadata(repo, number):
    data = api(f"repos/{repo}/pulls/{number}")
    require(isinstance(data, dict) and data.get("number") == number, "Unexpected PR metadata.")
    require(data["base"]["repo"]["full_name"].lower() == repo.lower(), "PR base repository does not match.")
    base, head = data["base"]["sha"], data["head"]["sha"]
    require(SHA.fullmatch(base) and SHA.fullmatch(head), "Invalid snapshot SHAs.")
    for key in ("changed_files", "additions", "deletions"):
        require(type(data.get(key)) is int and data[key] >= 0, "Invalid PR counts.")
    require(data["changed_files"] < 3000, "PR reaches GitHub's file-list ceiling. Cannot establish full inventory.")
    require(isinstance(data.get("title"), str) and isinstance(data["base"].get("ref"), str), "Missing PR title or base branch.")
    return {"repository": repo, "pr": number, "base_sha": base, "head_sha": head,
            "base_ref": data["base"]["ref"], "title": data["title"],
            "changed_files": data["changed_files"], "additions": data["additions"], "deletions": data["deletions"]}


def same_state(left, right):
    return all(left[k] == right[k] for k in ("base_sha", "head_sha", "base_ref"))


def changed_files(repo, number, expected):
    result = []
    for page in range(1, 32):
        batch = api(f"repos/{repo}/pulls/{number}/files?per_page=100&page={page}")
        require(isinstance(batch, list) and len(batch) <= 100, "Invalid file-list page.")
        result.extend(batch)
        require(len(result) <= expected and len(result) < 3000, "File pagination exceeds snapshot counts or API ceiling.")
        if len(batch) < 100:
            break
    require(len(result) == expected, "File pagination is incomplete or the PR changed.")
    return file_metadata(result)


def no_symlinks(path):
    for part in [path, *path.parents]:
        require(not part.is_symlink(), "Private output paths must not contain symbolic links.")


def outside(path, root):
    require(path != root and root not in path.parents, "Review data must be outside the reviewed checkout.")


def private_dir(path):
    no_symlinks(path)
    info = path.stat()
    require(stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid()
            and stat.S_IMODE(info.st_mode) == 0o700, "Review directory must be owned by you with mode 0700.")


def output_path(value):
    path = Path(os.path.abspath(os.path.expanduser(value)))
    # macOS aliases are system paths. User-created symlinks below them must still be rejected.
    if sys.platform == "darwin":
        for name in ("tmp", "var"):
            alias, canonical = Path("/" + name), Path("/private") / name
            if (path == alias or alias in path.parents) and alias.is_symlink() and alias.resolve() == canonical:
                path = canonical / path.relative_to(alias)
                break
    return path


def create_run(output_root, root):
    path = output_path(output_root)
    no_symlinks(path)
    outside(path.resolve(), root)
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    private_dir(path)
    run = Path(tempfile.mkdtemp(prefix="review-", dir=path))
    private_dir(run)
    return run


def open_run(value):
    run = output_path(value)
    private_dir(run)
    outside(run.resolve(), checkout())
    return run


def private_file(path):
    require(not path.is_symlink(), "Review files must not be symbolic links.")
    info = path.stat()
    require(stat.S_ISREG(info.st_mode) and info.st_uid == os.getuid()
            and stat.S_IMODE(info.st_mode) == 0o600 and info.st_nlink == 1,
            "Review files must be private regular files with mode 0600 and no hard links.")
    require(info.st_size <= MAX_BYTES, "Review file exceeds 64 MiB.")


def write(run, name, value):
    path = run / name
    if path.exists() or path.is_symlink():
        private_file(path)
    fd, temp = tempfile.mkstemp(prefix=".writing-", dir=run)
    try:
        with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as stream:
            stream.write(value)
        os.replace(temp, path)
    finally:
        if os.path.exists(temp):
            os.unlink(temp)


def write_json(run, name, value):
    write(run, name, json.dumps(value, indent=2, ensure_ascii=True) + "\n")


def read_json(run, name):
    path = run / name
    private_file(path)
    return strict_json(path.read_text(encoding="utf-8"))


def load_snapshot(run):
    snap = read_json(run, "snapshot.json")
    require(snap["schema_version"] == 1, "Unsupported snapshot version.")
    repository(snap["repository"])
    require(type(snap["pr"]) is int and snap["pr"] > 0, "Invalid PR number.")
    require(SHA.fullmatch(snap["base_sha"]) and SHA.fullmatch(snap["head_sha"]), "Invalid SHAs.")
    require(SHA.fullmatch(snap["diff_base_sha"]), "Invalid old-side context SHA.")
    contents = {k: v for k, v in snap.items() if k != "snapshot_id"}
    require(digest(contents) == snap["snapshot_id"], "Snapshot changed. Fetch a new snapshot.")
    require(inventory(snap["diff"], snap["files"]) == snap["inventory"], "Snapshot inventory disagrees with its diff.")
    require(snap["changed_files"] == len(snap["files"])
            and sum(f["additions"] for f in snap["files"]) == snap["additions"]
            and sum(f["deletions"] for f in snap["files"]) == snap["deletions"], "Snapshot counts disagree.")
    return snap


def fetch(args):
    for name in ("git", "gh", "python3"):
        require(shutil.which(name) is not None, f"Required tool unavailable: {name}")
    root = checkout()
    repo, number = target(args.pr, local_repository())
    before = metadata(repo, number)  # An authenticated read also verifies PR access.
    files = changed_files(repo, number, before["changed_files"])
    diff = api(f"repos/{repo}/pulls/{number}", diff=True)
    comparison = api(f'repos/{repo}/compare/{before["base_sha"]}...{before["head_sha"]}?per_page=1')
    diff_base = comparison["merge_base_commit"]["sha"]
    require(isinstance(diff_base, str) and SHA.fullmatch(diff_base), "GitHub comparison base is unavailable.")
    # Tree metadata catches omitted mode changes and ambiguous zero-count changes.
    # It avoids the Contents API's symlink dereferencing.
    attach_identities(files, repo, diff_base, before["head_sha"], api)
    inv = inventory(diff, files)
    require(sum(f["additions"] for f in files) == before["additions"]
            and sum(f["deletions"] for f in files) == before["deletions"], "PR and file counts disagree.")
    after = metadata(repo, number)
    require(same_state(before, after) and all(before[k] == after[k] for k in ("changed_files", "additions", "deletions")),
            "PR changed during fetch. Rerun from a new snapshot.")
    snapshot = dict(before, schema_version=1, fetched_at=now(), diff_base_sha=diff_base,
                    files=files, diff=diff, inventory=inv)
    snapshot["snapshot_id"] = digest(snapshot)
    run = create_run(args.output_root, root)
    write_json(run, "snapshot.json", snapshot)
    write_json(run, "plan.json", {"schema_version": PLAN_VERSION, "snapshot_id": snapshot["snapshot_id"], "overview": "",
                                 "review_order": [], "manual_ack": [], "attention_points": [], "layers": []})
    print(json.dumps({"run_directory": str(run), "snapshot_id": snapshot["snapshot_id"],
                      "coverage": inv["coverage"]}))
    return 0


def finish(args):
    run = open_run(args.run)
    if args.action == "render":
        # An invalid rerender must not leave an older successful guide in its place.
        old = run / "report.html"
        if old.exists() or old.is_symlink():
            private_file(old)
            old.unlink()
    snap = load_snapshot(run)
    plan = validate(read_json(run, "plan.json"), snap)
    if args.action == "validate":
        print("Plan validated. Hunk accounting does not establish semantic quality.")
        return 0
    require(local_repository().lower() == snap["repository"].lower(), "Run this command from the intended repository clone.")
    messages = {
        "current": "Base and head matched at the final check. Verify the current PR state again before approving.",
        "stale": "STALE: the PR base or head changed. Rerun the skill. Do not use this guide for the current PR.",
        "unverified": "UNVERIFIED: the final GitHub state check failed. Rerun the skill before using this guide."
    }
    freshness = {}

    def recheck():
        try:
            current = metadata(snap["repository"], snap["pr"])
            status = "current" if same_state(snap, current) else "stale"
        except (ReviewError, ValueError, KeyError, TypeError):
            status = "unverified"
        freshness.update(status=status, message=messages[status], checked_at=now())
        return freshness

    write(run, "report.html", render(snap, plan, recheck))
    write_json(run, "freshness.json", freshness)
    print(json.dumps({"report": str(run / "report.html"), **freshness}))
    return 0 if freshness["status"] == "current" else 3


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="action", required=True)
    get = sub.add_parser("fetch", help="Fetch a GitHub snapshot without checking out PR code")
    get.add_argument("pr", help="PR number or GitHub.com URL; must match origin")
    get.add_argument("--output-root", default="~/.local/state/semantic-review")
    for action in ("validate", "render"):
        sub.add_parser(action).add_argument("run", help="Private run directory printed by fetch")
    args = parser.parse_args(argv)
    try:
        return fetch(args) if args.action == "fetch" else finish(args)
    except ReviewError as exc:
        print("Blocked: " + str(exc), file=sys.stderr)
        return 2
    except (ValueError, KeyError, TypeError, OSError, RecursionError):
        # Do not echo untrusted response bodies, filenames or credential-bearing errors.
        print("Blocked: invalid, incomplete or inaccessible review data. No successful report was generated.", file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
