"""Read only relevant tree metadata, without fetching blobs or following links."""

import re

from inventory import require


SHA = re.compile(r"[0-9a-f]{40}\Z")


def attach_identities(files, repo, base, head, api):
    trees, commits = {}, {}

    def tree(sha):
        if sha not in trees:
            data = api(f"repos/{repo}/git/trees/{sha}")
            require(isinstance(data, dict) and data.get("truncated") is False and isinstance(data.get("tree"), list),
                    "Tree metadata is incomplete. Cannot verify changed files.")
            entries = {}
            for item in data["tree"]:
                require(isinstance(item, dict), "Invalid tree entry.")
                path = item.get("path")
                require(isinstance(path, str) and path and "/" not in path and path not in entries,
                        "Invalid tree entry.")
                require(isinstance(item.get("sha"), str) and SHA.fullmatch(item["sha"]), "Invalid tree object ID.")
                require((item.get("mode"), item.get("type")) in {
                    ("100644", "blob"), ("100755", "blob"), ("120000", "blob"),
                    ("160000", "commit"), ("040000", "tree")}, "Unsupported tree object type.")
                entries[path] = {key: item[key] for key in ("sha", "mode", "type")}
            trees[sha] = entries
        return trees[sha]

    def lookup(commit, path):
        parts = path.split("/")
        require(all(p and p not in (".", "..") for p in parts), "Invalid repository path.")
        if commit not in commits:
            data = api(f"repos/{repo}/git/commits/{commit}")
            sha = data["tree"]["sha"]
            require(isinstance(sha, str) and SHA.fullmatch(sha), "Invalid commit tree ID.")
            commits[commit] = sha
        sha = commits[commit]
        for index, part in enumerate(parts):
            entry = tree(sha).get(part)
            if entry is None:
                return None
            if index == len(parts) - 1:
                require(entry["type"] != "tree", "Changed-file metadata refers to a directory.")
                return entry
            require(entry["type"] == "tree", "Refusing to traverse a symbolic link or submodule.")
            sha = entry["sha"]
        return None

    for item in files:
        item["old_object"] = lookup(base, item.get("previous_filename", item["filename"]))
        item["new_object"] = lookup(head, item["filename"])
    return files
