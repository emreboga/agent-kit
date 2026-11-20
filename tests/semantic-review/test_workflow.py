import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch

from helpers import ROOT, fixture, plan, snapshot
from inventory import ReviewError, digest
import review
from validate import PLAN_FIELDS, PLAN_VERSION


FAKE_GH = r'''
import json, os, sys
from pathlib import Path
args = sys.argv[1:]
root = Path(os.environ['SR_FIXTURE_DIR'])
with (root/'calls.jsonl').open('a') as log:
    log.write(json.dumps(args)+'\n')
assert args[:5] == ['api', '--hostname', 'github.com', '--method', 'GET']
endpoint = args[5]
scenario = os.environ.get('SR_SCENARIO', '')
if '/compare/' in endpoint:
    print(json.dumps({'merge_base_commit': {'sha': '1'*40}}))
elif '/git/commits/' in endpoint or '/git/trees/' in endpoint:
    objects = json.loads((root/'objects.json').read_text())
    print(json.dumps(objects[endpoint]))
elif '/files?' in endpoint:
    files = json.loads((root/'files.json').read_text())
    page = int(endpoint.split('page=')[-1])
    if scenario == 'missing-file': files = files[:-1]
    print(json.dumps(files[(page-1)*100:page*100]))
elif 'Accept: application/vnd.github.diff' in args:
    if scenario == 'unavailable':
        print('secret failure data', file=sys.stderr)
        sys.exit(1)
    data = (root/'diff').read_text()
    if scenario == 'truncated': data = data[:data.index('@@ -10')]
    sys.stdout.write(data)
else:
    count_file = root/'metadata-count'
    count = int(count_file.read_text()) if count_file.exists() else 0
    count_file.write_text(str(count+1))
    meta = json.loads((root/'metadata.json').read_text())
    if scenario == 'changed-head' and count >= 2: meta['head']['sha'] = '3'*40
    if scenario == 'changed-base' and count >= 2: meta['base']['sha'] = '4'*40
    if scenario == 'changed-base-ref' and count >= 2: meta['base']['ref'] = 'other'
    if scenario == 'changed-during-fetch' and count >= 1: meta['base']['sha'] = '4'*40
    if scenario == 'recheck-failed' and count >= 2: sys.exit(1)
    print(json.dumps(meta))
'''


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name).resolve()
        self.repo = self.root / "checkout"
        self.repo.mkdir()
        subprocess.run(["git", "init", "-q", str(self.repo)], check=True)
        subprocess.run(["git", "-C", str(self.repo), "remote", "add", "origin", "git@github.com:example/project.git"], check=True)
        self.fake = self.root / "fake"
        self.fake.mkdir()
        self.bin = self.root / "bin"
        self.bin.mkdir()
        gh = self.bin / "gh"
        gh.write_text(f"#!{sys.executable}\n" + FAKE_GH)
        gh.chmod(0o700)
        self.skill = self.root / "installed" / "semantic-review"
        shutil.copytree(ROOT / "skills" / "semantic-review", self.skill, ignore=shutil.ignore_patterns("__pycache__"))
        snap = snapshot()
        diff, files = fixture()
        (self.fake / "diff").write_text(diff)
        (self.fake / "files.json").write_text(json.dumps(files))
        self.meta = {"number": 42, "title": "Synthetic retry change", "base": {"sha": "1"*40, "ref": "main", "repo": {"full_name": "example/project"}},
                     "head": {"sha": "2"*40}, "changed_files": len(files),
                     "additions": snap["additions"], "deletions": snap["deletions"]}
        (self.fake / "metadata.json").write_text(json.dumps(self.meta))
        self.write_objects(files)
        self.env = dict(os.environ, PATH=str(self.bin) + os.pathsep + os.environ["PATH"], SR_FIXTURE_DIR=str(self.fake), PYTHONDONTWRITEBYTECODE="1")

    def write_objects(self, files):
        from inventory import EMPTY_BLOB
        db = {}
        for commit, side in (("1"*40, "old"), ("2"*40, "new")):
            directories = {}
            for item in files:
                if (side == "old" and item["status"] == "added") or (side == "new" and item["status"] == "removed"):
                    continue
                path = item.get("previous_filename", item["filename"]) if side == "old" else item["filename"]
                obj = item.get(side + "_object")
                if obj is None:
                    sha = EMPTY_BLOB if item["filename"].startswith("empty") else digest(path)[:40]
                    obj = dict(sha=sha, mode="100644", type="blob")
                cursor = directories
                parts = path.split("/")
                for part in parts[:-1]:
                    cursor = cursor.setdefault(part, {})
                cursor[parts[-1]] = obj

            def store(directory):
                entries = []
                for name, value in sorted(directory.items()):
                    if "sha" in value:
                        entries.append(dict(value, path=name))
                    else:
                        entries.append(dict(path=name, type="tree", mode="040000", sha=store(value)))
                sha = digest(entries)[:40]
                db[f"repos/example/project/git/trees/{sha}"] = dict(tree=entries, truncated=False)
                return sha

            db[f"repos/example/project/git/commits/{commit}"] = {"tree": {"sha": store(directories)}}
        (self.fake / "objects.json").write_text(json.dumps(db))

    def invoke(self, *args, scenario=""):
        return subprocess.run([sys.executable, "-B", str(self.skill / "scripts" / "review.py"), *args],
                              cwd=self.repo, env=dict(self.env, SR_SCENARIO=scenario), capture_output=True, text=True, timeout=30)

    def fetch(self, scenario=""):
        result = self.invoke("fetch", "42", "--output-root", str(self.root / "reports"), scenario=scenario)
        self.assertEqual(result.returncode, 0, result.stderr)
        run = Path(json.loads(result.stdout)["run_directory"])
        snap = json.loads((run / "snapshot.json").read_text())
        # The template an agent starts from has the current version and every top-level field.
        template = json.loads((run / "plan.json").read_text())
        self.assertEqual((set(template), template["schema_version"]), (PLAN_FIELDS, PLAN_VERSION))
        review.write_json(run, "plan.json", plan(snap))
        return run

    def test_clean_copy_full_cli_workflow_is_get_only_and_preserves_checkout(self):
        (self.repo / "do-not-run.sh").write_text("exit 99\n")
        before = subprocess.check_output(["git", "-C", str(self.repo), "status", "--porcelain", "--untracked-files=all"])
        run = self.fetch()
        self.assertEqual(self.invoke("validate", str(run)).returncode, 0)
        rendered = self.invoke("render", str(run))
        self.assertEqual(rendered.returncode, 0, rendered.stderr)
        self.assertEqual(json.loads(rendered.stdout)["status"], "current")
        html = (run / "report.html").read_text()
        self.assertIn("Submodule contents require manual review", html)
        self.assertIn("Symbolic link target", html)
        self.assertIn("not run", html)
        after = subprocess.check_output(["git", "-C", str(self.repo), "status", "--porcelain", "--untracked-files=all"])
        self.assertEqual(before, after)
        for line in (self.fake / "calls.jsonl").read_text().splitlines():
            args = json.loads(line)
            self.assertEqual(args[:5], ["api", "--hostname", "github.com", "--method", "GET"])
        self.assertEqual(list(self.skill.rglob("__pycache__")), [])

    def test_both_user_installation_layouts_run_complete_cli_workflow(self):
        for agent in (".agents", ".claude"):
            installed = self.root / "clean-home" / agent / "skills" / "semantic-review"
            shutil.copytree(self.skill, installed)
            original = self.skill
            self.skill = installed
            try:
                run = self.fetch()
                self.assertEqual(self.invoke("validate", str(run)).returncode, 0)
                self.assertEqual(self.invoke("render", str(run)).returncode, 0)
            finally:
                self.skill = original

    def test_stale_base_head_and_unverified_reports_require_rerun(self):
        for scenario, expected in [("changed-base", "stale"), ("changed-head", "stale"),
                                   ("changed-base-ref", "stale"), ("recheck-failed", "unverified")]:
            with self.subTest(scenario=scenario):
                (self.fake / "metadata-count").unlink(missing_ok=True)
                run = self.fetch()
                result = self.invoke("render", str(run), scenario=scenario)
                self.assertEqual(result.returncode, 3, result.stderr)
                self.assertEqual(json.loads(result.stdout)["status"], expected)
                self.assertIn(expected.upper(), (run / "report.html").read_text())

    def test_incomplete_unavailable_and_racing_fetches_fail_closed(self):
        for scenario in ("missing-file", "unavailable", "truncated", "changed-during-fetch"):
            with self.subTest(scenario=scenario):
                (self.fake / "metadata-count").unlink(missing_ok=True)
                result = self.invoke("fetch", "42", "--output-root", str(self.root / "reports"), scenario=scenario)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(list((self.root / "reports").glob("**/report.html")), [])
                self.assertNotIn("secret", result.stdout + result.stderr)

    def test_wrong_repository_and_unsafe_targets_block_before_requests(self):
        for target in ("https://github.com/other/project/pull/42", "https://evil.invalid/example/project/pull/42", "0", "--help; touch owned"):
            result = self.invoke("fetch", target, "--output-root", str(self.root / "reports"))
            self.assertEqual(result.returncode, 2)
        self.assertFalse((self.fake / "calls.jsonl").exists())

    def test_invalid_rerender_removes_previous_report_and_never_claims_success(self):
        run = self.fetch()
        self.assertEqual(self.invoke("render", str(run)).returncode, 0)
        invalid = json.loads((run / "plan.json").read_text())
        invalid["layers"].pop()
        review.write_json(run, "plan.json", invalid)
        self.assertEqual(self.invoke("render", str(run)).returncode, 2)
        self.assertFalse((run / "report.html").exists())

    def test_tampered_snapshot_and_duplicate_json_block(self):
        run = self.fetch()
        snap = json.loads((run / "snapshot.json").read_text())
        snap["diff"] += "malicious trailing data\n"
        review.write_json(run, "snapshot.json", snap)
        self.assertEqual(self.invoke("validate", str(run)).returncode, 2)
        run = self.fetch()
        review.write(run, "plan.json", '{"schema_version":1,"schema_version":1}')
        self.assertEqual(self.invoke("validate", str(run)).returncode, 2)

    def test_paginated_inventory_and_ceiling(self):
        rows = [dict(filename=f"empty-{i}", status="added", additions=0, deletions=0, changes=0) for i in range(101)]
        (self.fake / "files.json").write_text(json.dumps(rows))
        (self.fake / "diff").write_text("".join(f'diff --git a/{f["filename"]} b/{f["filename"]}\nnew file mode 100644\nindex 0000000..e69de29\n' for f in rows))
        self.meta.update(changed_files=101, additions=0, deletions=0)
        (self.fake / "metadata.json").write_text(json.dumps(self.meta))
        self.write_objects(rows)
        run = self.fetch()
        self.assertEqual(len(json.loads((run / "snapshot.json").read_text())["inventory"]["manual_review"]), 101)
        self.assertIn("per_page=100&page=2", (self.fake / "calls.jsonl").read_text())
        self.meta["changed_files"] = 3000
        (self.fake / "metadata.json").write_text(json.dumps(self.meta))
        self.assertEqual(self.invoke("fetch", "42", "--output-root", str(self.root / "reports")).returncode, 2)

    def test_empty_pr_can_render_without_invented_layers(self):
        (self.fake / "files.json").write_text("[]")
        (self.fake / "diff").write_text("")
        self.meta.update(changed_files=0, additions=0, deletions=0)
        (self.fake / "metadata.json").write_text(json.dumps(self.meta))
        run = self.fetch()
        self.assertEqual(self.invoke("render", str(run)).returncode, 0)
        self.assertIn("0 text hunks assigned exactly once", (run / "report.html").read_text())

    def test_origin_formats(self):
        for url in ("git@github.com:example/project.git", "https://github.com/example/project.git", "ssh://git@github.com/example/project.git"):
            with patch("review.command", return_value=url):
                self.assertEqual(review.local_repository(), "example/project")
        with patch("review.command", return_value="https://token@github.com/example/project.git"):
            with self.assertRaises(ReviewError):
                review.local_repository()

    def test_missing_origin_reports_a_local_configuration_problem(self):
        run = self.fetch()
        subprocess.run(["git", "-C", str(self.repo), "remote", "remove", "origin"], check=True)
        result = self.invoke("render", str(run))
        self.assertEqual(result.returncode, 2)
        self.assertIn("No readable origin remote", result.stderr)
        self.assertNotIn("authentication", result.stderr)
        self.assertFalse((run / "report.html").exists())

    def test_recreated_plan_with_public_permissions_still_blocks(self):
        run = self.fetch()
        (run / "plan.json").chmod(0o644)
        result = self.invoke("render", str(run))
        self.assertEqual(result.returncode, 2)
        self.assertIn("0600", result.stderr)
        self.assertFalse((run / "report.html").exists())


if __name__ == "__main__":
    unittest.main()
