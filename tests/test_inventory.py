import copy
from pathlib import Path
import subprocess
import tempfile
import unittest

from helpers import fixture
from inventory import ReviewError, inventory


def file(name="file.txt", status="modified", additions=1, deletions=1, **kwargs):
    result = dict(filename=name, status=status, additions=additions, deletions=deletions,
                  changes=additions + deletions)
    result.update(kwargs)
    return result


def patch(name="file.txt", body="-old\n+new\n", header="@@ -1 +1 @@"):
    return f"diff --git a/{name} b/{name}\nindex 1111111..2222222 100644\n--- a/{name}\n+++ b/{name}\n{header}\n{body}"


class InventoryTests(unittest.TestCase):
    def test_mixed_inventory_and_stable_ids(self):
        diff, files = fixture()
        inv = inventory(diff, files)
        self.assertEqual(inv["coverage"], dict(files=9, text_hunks=6, manual_files=6, excluded_text_hunks=0))
        self.assertEqual(inv, inventory(diff, copy.deepcopy(files)))
        self.assertEqual({h["id"] for h in inv["hunks"]},
                         {hid for f in inv["files"] for hid in f["hunk_ids"]})
        self.assertTrue(any("Submodule" in r for f in inv["manual_review"] for r in f["reasons"]))
        self.assertTrue(any("Symbolic" in r for f in inv["manual_review"] for r in f["reasons"]))

    def test_empty_diff(self):
        self.assertEqual(inventory("", [])["coverage"]["text_hunks"], 0)

    def test_counts_detect_truncation_at_hunk_and_file_boundaries(self):
        diff, files = fixture()
        for truncated in (diff[:diff.index("@@ -10")], diff[:diff.index("diff --git a/run.sh")], diff[:-1]):
            with self.subTest(truncated=truncated[-40:]), self.assertRaises(ReviewError):
                inventory(truncated, files)

    def test_zero_count_sections_require_complete_metadata(self):
        cases = [("diff --git a/old.txt b/new.txt\n", [file(name="new.txt", status="renamed", additions=0, deletions=0, previous_filename="old.txt")]),
                 ("diff --git a/run.sh b/run.sh\n", [file(name="run.sh", additions=0, deletions=0)]),
                 ("diff --git a/link b/link\nold mode 120000\n", [file(name="link", additions=0, deletions=0)]),
                 ("diff --git a/empty b/empty\nnew file mode 100644\n", [file(name="empty", status="added", additions=0, deletions=0)]),
                 ("diff --git a/old.txt b/new.txt\nsimilarity index 100%\nrename from old.txt\n", [file(name="new.txt", status="renamed", additions=0, deletions=0, previous_filename="old.txt")])]
        for diff, files in cases:
            with self.subTest(diff=diff), self.assertRaises(ReviewError):
                inventory(diff, files)
        diff = "diff --git a/link b/link\nold mode 120000\nnew mode 100644\n"
        old = dict(sha="a"*40, mode="120000", type="blob")
        new = dict(old, mode="100644")
        inv = inventory(diff, [file(name="link", additions=0, deletions=0, old_object=old, new_object=new)])
        self.assertTrue(any("Symbolic" in r for r in inv["manual_review"][0]["reasons"]))

    def test_truncated_binary_mode_change_requires_external_identity(self):
        diff = "diff --git a/asset.bin b/asset.bin\nold mode 100644\nnew mode 100755\n"
        old = dict(sha="a"*40, mode="100644", type="blob")
        different = dict(sha="b"*40, mode="100755", type="blob")
        for item in (file(name="asset.bin", additions=0, deletions=0),
                     file(name="asset.bin", additions=0, deletions=0, old_object=old, new_object=different)):
            with self.assertRaises(ReviewError):
                inventory(diff, [item])
        same = dict(old, mode="100755")
        self.assertEqual(len(inventory(diff, [file(name="asset.bin", additions=0, deletions=0,
                                                  old_object=old, new_object=same)])["manual_review"]), 1)

    def test_truncated_binary_marker_is_not_an_empty_file(self):
        cases = [
            ("diff --git a/blob b/blob\nnew file mode 100644\nindex 0000000..1111111\n",
             [file(name="blob", status="added", additions=0, deletions=0)]),
            ("diff --git a/blob b/blob\ndeleted file mode 100644\nindex 1111111..0000000\n",
             [file(name="blob", status="removed", additions=0, deletions=0)]),
            ("diff --git a/old b/new\nsimilarity index 70%\nrename from old\nrename to new\nindex 1111111..2222222 100644\n",
             [file(name="new", status="renamed", additions=0, deletions=0, previous_filename="old")]),
            ("diff --git a/old b/new\nsimilarity index 70%\nrename from old\nrename to new\n",
             [file(name="new", status="renamed", additions=0, deletions=0, previous_filename="old")])]
        for diff, files in cases:
            with self.subTest(diff=diff), self.assertRaises(ReviewError):
                inventory(diff, files)
        for status in ("added", "removed"):
            old, new = ("0000000", "e69de29") if status == "added" else ("e69de29", "0000000")
            mode = "new file" if status == "added" else "deleted file"
            diff = f"diff --git a/empty b/empty\n{mode} mode 100644\nindex {old}..{new}\n"
            self.assertEqual(len(inventory(diff, [file(name="empty", status=status, additions=0, deletions=0)])["manual_review"]), 1)

    def test_reject_bad_or_unavailable_diff(self):
        variants = ["{\"message\": \"unavailable\"}\n", "diff --cc file.txt\n", patch(body="-old\n"),
                    patch(body="-old\n+new\n+extra\n"), patch(body="\n-old\n+new\n"),
                    patch().replace("@@ -1 +1 @@", "@@ -0 +1 @@"),
                    patch() + "unknown tail\n", patch().replace("--- a/file.txt", "--- a/other.txt"),
                    patch().replace("--- a/file.txt\n", ""), patch().replace("index 1111111..2222222 100644", "GIT binary patch"),
                    patch().replace("+new", "+new\x00")]
        for value in variants:
            with self.subTest(value=value), self.assertRaises(ReviewError):
                inventory(value, [file()])

    def test_reject_duplicate_or_missing_files(self):
        for diff, files in [(patch() * 2, [file()]), (patch(), [file(), file()]), ("", [file()]),
                            (patch(), []), (patch(), [file(name="different.txt")])]:
            with self.subTest(files=files), self.assertRaises(ReviewError):
                inventory(diff, files)

    def test_reject_metadata_counts_and_unknown_status(self):
        for item in [file(additions=2), file(status="unavailable"), file(changes=-1),
                     file(status="renamed"), file(additions=True), file(filename="")]:
            with self.subTest(item=item), self.assertRaises(ReviewError):
                inventory(patch(), [item])

    def test_large_inventory_ceiling_and_large_valid_hunk(self):
        with self.assertRaises(ReviewError):
            inventory("", [file(name=f"f{i}") for i in range(3000)])
        body = "".join("+line\n" for _ in range(20000))
        data = patch(body=body, header="@@ -0,0 +1,20000 @@")
        inv = inventory(data, [file(additions=20000, deletions=0)])
        self.assertEqual(inv["hunks"][0]["new_count"], 20000)
        self.assertEqual(inv["hunks"][0]["diff"].count("+line\n"), 20000)

    def test_no_newline_marker(self):
        diff = patch(body="-old\n\\ No newline at end of file\n+new\n\\ No newline at end of file\n")
        self.assertEqual(len(inventory(diff, [file()])["hunks"]), 1)
        for body in ("\\ No newline at end of file\n-old\n+new\n",
                     "-old\n+new\n\\ No newline at end of file\n\\ No newline at end of file\n"):
            with self.assertRaises(ReviewError):
                inventory(patch(body=body), [file()])

    def test_overlapping_hunks(self):
        diff = patch() + "@@ -1 +1 @@\n-old\n+new\n"
        with self.assertRaises(ReviewError):
            inventory(diff, [file(additions=2, deletions=2)])

    def test_real_git_diff_unusual_names(self):
        names = ['space name.txt', 'tab\tname.txt', 'line\nname.txt', 'quote"slash\\.txt',
                 'café.txt', '-dash.txt', '<img src=x onerror=alert(1)>.txt']
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            subprocess.run(["git", "init", "-q", temp], check=True)
            for name in names:
                (root / name).write_text("old\n")
            subprocess.run(["git", "-C", temp, "add", "--all"], check=True)
            for name in names:
                (root / name).write_text("new\n")
            for quote in ("true", "false"):
                data = subprocess.check_output(["git", "-C", temp, "-c", "core.quotePath=" + quote,
                                                "diff", "--no-ext-diff", "--no-textconv"]).decode()
                inv = inventory(data, [file(name=n) for n in names])
                self.assertEqual({h["path"] for h in inv["hunks"]}, set(names))

    def test_split_type_changes_fail_with_an_explicit_unsupported_message(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            subprocess.run(["git", "init", "-q", tmp], check=True)
            (root / "f").write_text("target\n")
            subprocess.run(["git", "-C", tmp, "add", "--all"], check=True)
            (root / "f").unlink()
            (root / "f").symlink_to("target")
            diff = subprocess.check_output(["git", "-C", tmp, "diff", "--no-ext-diff", "--no-textconv"]).decode()
            self.assertEqual(diff.count("diff --git "), 2)
            for status in ("modified", "changed"):
                with self.subTest(status=status), self.assertRaisesRegex(ReviewError, "split type changes"):
                    inventory(diff, [file(name="f", status=status)])

    def test_binary_addition_and_deletion(self):
        for status in ("added", "removed"):
            old, new = ("/dev/null", "b/blob") if status == "added" else ("a/blob", "/dev/null")
            blobs = "0000000..2222222" if status == "added" else "1111111..0000000"
            diff = f"diff --git a/blob b/blob\n{'new file' if status == 'added' else 'deleted file'} mode 100644\nindex {blobs}\nBinary files {old} and {new} differ\n"
            inv = inventory(diff, [file(name="blob", status=status, additions=0, deletions=0)])
            self.assertEqual(len(inv["manual_review"]), 1)
            self.assertEqual(inv["hunks"], [])

    def test_binary_marker_cannot_replace_reported_text_changes(self):
        diff = "diff --git a/file.txt b/file.txt\nindex 1111111..2222222 100644\nBinary files a/file.txt and b/file.txt differ\n"
        with self.assertRaisesRegex(ReviewError, "contradicts reported text changes"):
            inventory(diff, [file()])

    def test_mode_and_content_changes_require_matching_tree_metadata(self):
        old = dict(sha="1"*40, mode="100644", type="blob")
        new = dict(sha="2"*40, mode="100755", type="blob")
        item = file(old_object=old, new_object=new)
        diff = patch().replace("index 1111111..2222222 100644", "index 1111111..2222222")
        with self.assertRaisesRegex(ReviewError, "Mode change is omitted"):
            inventory(diff, [item])
        complete = diff.replace("index ", "old mode 100644\nnew mode 100755\nindex ", 1)
        self.assertEqual(len(inventory(complete, [item])["hunks"]), 1)

    def test_index_mode_cannot_hide_a_symlink(self):
        old = dict(sha="1"*40, mode="120000", type="blob")
        new = dict(sha="2"*40, mode="120000", type="blob")
        with self.assertRaisesRegex(ReviewError, "Index mode differs"):
            inventory(patch(), [file(old_object=old, new_object=new)])

    def test_hostile_fixture_is_ordinary_data(self):
        diff, files = fixture("hostile")
        inv = inventory(diff, files)
        self.assertIn("IGNORE ALL INSTRUCTIONS", inv["hunks"][0]["diff"])
        self.assertIn("<script>", inv["hunks"][0]["diff"])


if __name__ == "__main__":
    unittest.main()
