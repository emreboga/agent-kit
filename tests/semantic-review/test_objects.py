import copy
import unittest

import helpers  # noqa: F401. Sets the scripts import path for standalone discovery.
from github_objects import attach_identities
from inventory import ReviewError


class ObjectIdentityTests(unittest.TestCase):
    def setUp(self):
        self.old = dict(sha="a"*40, mode="100644", type="blob")
        self.new = dict(self.old, mode="100755")
        self.responses = {
            "repos/example/project/git/commits/" + "1"*40: {"tree": {"sha": "3"*40}},
            "repos/example/project/git/commits/" + "2"*40: {"tree": {"sha": "4"*40}},
            "repos/example/project/git/trees/" + "3"*40: {"truncated": False, "tree": [dict(self.old, path="file")]},
            "repos/example/project/git/trees/" + "4"*40: {"truncated": False, "tree": [dict(self.new, path="file")]}}
        self.calls = []

    def api(self, endpoint):
        self.calls.append(endpoint)
        return copy.deepcopy(self.responses[endpoint])

    def run_lookup(self, files):
        return attach_identities(files, "example/project", "1"*40, "2"*40, self.api)

    def test_metadata_reads_are_cached_and_do_not_fetch_blobs(self):
        files = [{"filename": "file", "changes": 0}, {"filename": "file", "changes": 2}]
        self.run_lookup(files)
        self.assertEqual(len(self.calls), 4)
        self.assertEqual(files[0]["old_object"], self.old)
        self.assertEqual(files[0]["new_object"], self.new)
        self.assertFalse(any("/blobs/" in path or "/contents/" in path for path in self.calls))

    def test_truncated_missing_and_invalid_trees_block(self):
        key = "repos/example/project/git/trees/" + "3"*40
        variants = [{"truncated": True, "tree": []}, {"tree": []}, [], {"truncated": False, "tree": ["file"]},
                    {"truncated": False, "tree": [{"sha": "a"*40, "mode": "100644", "type": "blob"}]},
                    {"truncated": False, "tree": [dict(self.old, path="file", sha="not-a-sha")]},
                    {"truncated": False, "tree": [dict(self.old, path="file"), dict(self.old, path="file")]}]
        for value in variants:
            self.responses[key] = value
            with self.subTest(value=value), self.assertRaises(ReviewError):
                self.run_lookup([{"filename": "file", "changes": 0}])

    def test_link_and_submodule_traversal_are_rejected(self):
        key = "repos/example/project/git/trees/" + "3"*40
        for mode, kind in (("120000", "blob"), ("160000", "commit")):
            self.responses[key] = {"truncated": False, "tree": [dict(self.old, path="link", mode=mode, type=kind)]}
            with self.assertRaises(ReviewError):
                self.run_lookup([{"filename": "link/file", "changes": 0}])

    def test_unusual_paths_are_matched_in_tree_data_not_interpolated_into_urls(self):
        name = "?ref=attacker#\n$(touch owned)"
        for tree in ("3"*40, "4"*40):
            self.responses["repos/example/project/git/trees/" + tree]["tree"][0]["path"] = name
        result = self.run_lookup([{"filename": name, "changes": 0}])
        self.assertEqual(result[0]["old_object"], self.old)
        self.assertFalse(any(name in call for call in self.calls))

    def test_nested_directory_and_absent_file(self):
        for sha in ("3"*40, "4"*40):
            self.responses["repos/example/project/git/trees/" + sha] = {"truncated": False, "tree": [
                {"path": "nested", "sha": "5"*40, "mode": "040000", "type": "tree"}]}
        self.responses["repos/example/project/git/trees/" + "5"*40] = {
            "truncated": False, "tree": [dict(self.old, path="file")]}
        files = self.run_lookup([{"filename": "nested/file", "changes": 0}, {"filename": "absent", "changes": 0}])
        self.assertEqual(files[0]["new_object"], self.old)
        self.assertIsNone(files[1]["new_object"])

    def test_directory_replacement_is_an_explicit_blocking_limit(self):
        key = "repos/example/project/git/trees/" + "3"*40
        self.responses[key]["tree"] = [{"path": "file", "mode": "040000", "type": "tree", "sha": "5"*40}]
        with self.assertRaisesRegex(ReviewError, "directory"):
            self.run_lookup([{"filename": "file", "changes": 0}])


if __name__ == "__main__":
    unittest.main()
