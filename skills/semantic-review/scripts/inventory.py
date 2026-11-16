"""Account for GitHub's unified diff without reading paths from the checkout."""

import hashlib
import json
import re


class ReviewError(Exception):
    """A condition that blocks a trustworthy guide."""


def require(condition, message):
    if not condition:
        raise ReviewError(message)


def digest(value):
    return hashlib.sha256(json.dumps(value, sort_keys=True, ensure_ascii=True,
                                     separators=(",", ":")).encode()).hexdigest()


def git_quote(path, ascii_only=True):
    result = '"'
    escapes = {9: r"\t", 10: r"\n", 13: r"\r", 34: r'\"', 92: r"\\",
               7: r"\a", 8: r"\b", 11: r"\v", 12: r"\f"}
    for char in path:
        value = ord(char)
        if value in escapes:
            result += escapes[value]
        elif value < 32 or value == 127 or (ascii_only and value > 127):
            result += "".join(f"\\{byte:03o}" for byte in char.encode("utf-8"))
        else:
            result += char
    return result + '"'


def path_forms(path):
    forms = {git_quote(path), git_quote(path, False)}
    if not any(ord(c) < 32 or c in '\\"' or ord(c) == 127 for c in path):
        forms.add(path)
    return forms


def file_metadata(files):
    require(isinstance(files, list) and len(files) < 3000,
            "File list is invalid or reaches GitHub's 3000-file ceiling.")
    cleaned = []
    seen = set()
    for item in files:
        require(isinstance(item, dict), "Invalid file metadata.")
        name = item.get("filename")
        require(isinstance(name, str) and name and "\x00" not in name and name not in seen,
                "Invalid or duplicate filename.")
        seen.add(name)
        status = item.get("status")
        require(status in {"added", "removed", "modified", "renamed", "copied", "changed"},
                "Unsupported file status.")
        record = {"filename": name, "status": status}
        for key in ("additions", "deletions", "changes"):
            value = item.get(key)
            require(type(value) is int and value >= 0, "Invalid file change counts.")
            record[key] = value
        require(record["changes"] == record["additions"] + record["deletions"],
                "File change counts disagree.")
        if status in {"renamed", "copied"}:
            previous = item.get("previous_filename")
            require(isinstance(previous, str) and previous and "\x00" not in previous,
                    "Rename or copy has no previous filename.")
            record["previous_filename"] = previous
        for key in ("old_object", "new_object"):
            if key in item:
                value = item[key]
                require(value is None or (isinstance(value, dict) and set(value) == {"sha", "mode", "type"}
                        and isinstance(value["sha"], str) and re.fullmatch(r"[0-9a-f]{40}", value["sha"])
                        and (value["mode"], value["type"]) in {
                            ("100644", "blob"), ("100755", "blob"), ("120000", "blob"), ("160000", "commit")}),
                        "Invalid recorded object identity.")
                record[key] = value
        cleaned.append(record)
    return cleaned


HUNK = re.compile(r"@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@(?:.*)\Z")
INDEX = re.compile(r"index ([0-9a-f]{7,40})\.\.([0-9a-f]{7,40})(?: [0-7]{6})?\Z")
EMPTY_BLOB = "e69de29bb2d1d6434b8b29ae775ad8c2e48c5391"
MODE = re.compile(r"(?:old mode|new mode|new file mode|deleted file mode) ([0-7]{6})\Z")


def inventory(diff, files):
    """Reject unknown syntax and reconcile each file's text counts with the API."""
    files = file_metadata(files)
    require(isinstance(diff, str) and "\x00" not in diff, "Diff is not ordinary UTF-8 text.")
    require(not diff or diff.endswith("\n"), "Diff ends before its final newline.")
    headers = {}
    for index, item in enumerate(files):
        old = item.get("previous_filename", item["filename"])
        for left in path_forms("a/" + old):
            for right in path_forms("b/" + item["filename"]):
                header = f"diff --git {left} {right}"
                require(header not in headers or headers[header] == index,
                        "Ambiguous diff paths.")
                headers[header] = index
    sections = []
    for line in diff.split("\n")[:-1]:
        if line.startswith("diff --git "):
            require(line in headers, "Diff contains a file absent from metadata.")
            sections.append((headers[line], [line]))
        else:
            require(bool(sections), "Unexpected content before the first file.")
            sections[-1][1].append(line)
    require(len({index for index, _ in sections}) == len(sections),
            "Repeated diff sections for one file are unsupported, including split type changes. No coverage claim is possible.")
    require(len(sections) == len(files), "Diff and metadata file counts disagree.")
    records, hunks, manual = [], [], []
    for index, lines in sections:
        item = files[index]
        name = item["filename"]
        old = item.get("previous_filename", name)
        fid = "F" + digest(item)[:20]
        record = dict(item, id=fid, header="", hunk_ids=[])
        header_lines = [lines[0]]
        offset = 1
        modes = set()
        mode_headers = {}
        rename_headers = {}
        has_index = False
        blob_ids = None
        index_mode = None
        similarity = None
        binary = False
        marker_old = marker_new = False
        while offset < len(lines) and not lines[offset].startswith("@@"):
            line = lines[offset]
            match = MODE.fullmatch(line)
            if match:
                kind = line.rsplit(" ", 1)[0]
                require(kind not in mode_headers, "Duplicate mode header.")
                mode_headers[kind] = match[1]
                modes.add(match[1])
            elif INDEX.fullmatch(line):
                require(not has_index, "Duplicate index header.")
                has_index = True
                blob_ids = INDEX.fullmatch(line).groups()
                if len(line.split()) == 3:
                    index_mode = line.split()[-1]
                    modes.add(index_mode)
            elif re.fullmatch(r"(?:dis)?similarity index (?:100|[0-9]{1,2})%", line):
                require(similarity is None, "Duplicate similarity header.")
                similarity = int(line.split()[-1][:-1]) if line.startswith("similarity") else -1
            elif line.startswith(("rename from ", "copy from ")):
                require(line.split(" ", 2)[2] in path_forms(old), "Old rename path disagrees.")
                kind = line.split(" ", 2)[0] + " from"
                require(kind not in rename_headers, "Duplicate rename header.")
                rename_headers[kind] = True
            elif line.startswith(("rename to ", "copy to ")):
                require(line.split(" ", 2)[2] in path_forms(name), "New rename path disagrees.")
                kind = line.split(" ", 2)[0] + " to"
                require(kind not in rename_headers, "Duplicate rename header.")
                rename_headers[kind] = True
            elif line.startswith("--- "):
                require(not marker_old and line[4:].removesuffix("\t") in path_forms("a/" + old) | {"/dev/null"},
                        "Invalid old file marker.")
                require((line[4:] == "/dev/null") == (item["status"] == "added"),
                        "Old file marker contradicts status.")
                marker_old = True
            elif line.startswith("+++ "):
                require(not marker_new and line[4:].removesuffix("\t") in path_forms("b/" + name) | {"/dev/null"},
                        "Invalid new file marker.")
                require((line[4:] == "/dev/null") == (item["status"] == "removed"),
                        "New file marker contradicts status.")
                marker_new = True
            elif line.startswith("Binary files ") and line.endswith(" differ"):
                valid = {f"Binary files {a} and {b} differ"
                         for a in path_forms("a/" + old) | ({"/dev/null"} if item["status"] == "added" else set())
                         for b in path_forms("b/" + name) | ({"/dev/null"} if item["status"] == "removed" else set())}
                require(line in valid and not binary, "Invalid binary marker.")
                binary = True
            else:
                raise ReviewError("Unknown diff header or omitted content. No coverage claim is possible.")
            header_lines.append(line)
            offset += 1
        require(modes <= {"100644", "100755", "120000", "160000"}, "Unsupported file mode.")
        require(("old mode" in mode_headers) == ("new mode" in mode_headers), "Incomplete mode change.")
        require(("new file mode" in mode_headers) == (item["status"] == "added"), "Missing or contradictory added-file mode.")
        require(("deleted file mode" in mode_headers) == (item["status"] == "removed"), "Missing or contradictory deleted-file mode.")
        expected_rename = ({"rename from", "rename to"} if item["status"] == "renamed" else
                           {"copy from", "copy to"} if item["status"] == "copied" else set())
        require(set(rename_headers) == expected_rename, "Incomplete or contradictory rename or copy headers.")
        require(marker_old == marker_new, "Incomplete text file markers.")
        require(not binary or not marker_old, "Binary section contains text markers.")
        adds = deletes = 0
        previous_old = previous_new = -1
        while offset < len(lines):
            start = offset
            match = HUNK.fullmatch(lines[offset])
            require(match is not None and marker_old and marker_new and not binary,
                    "Invalid hunk header or missing file markers.")
            a, ac, b, bc = match.groups()
            a, ac, b, bc = int(a), int(ac or 1), int(b), int(bc or 1)
            require((a > 0 or ac == 0) and (b > 0 or bc == 0) and ac + bc > 0,
                    "Invalid hunk range.")
            require(a >= previous_old and b >= previous_new, "Overlapping or unordered hunks.")
            previous_old, previous_new = a + ac, b + bc
            offset += 1
            used_a = used_b = 0
            changed = False
            can_mark = False
            while offset < len(lines) and not lines[offset].startswith("@@"):
                line = lines[offset]
                if line == "\\ No newline at end of file":
                    require(can_mark, "Misplaced no-newline marker.")
                    can_mark = False
                else:
                    require(bool(line) and line[0] in " +-", "Invalid or truncated hunk body.")
                    used_a += line[0] in " -"
                    used_b += line[0] in " +"
                    adds += line[0] == "+"
                    deletes += line[0] == "-"
                    changed |= line[0] in "+-"
                    can_mark = True
                offset += 1
            require((used_a, used_b) == (ac, bc), "Hunk body does not match its declared ranges.")
            require(changed, "A text hunk contains no changes.")
            excerpt = "\n".join(lines[start:offset]) + "\n"
            hid = "H" + digest([name, len(record["hunk_ids"]), excerpt])[:24]
            record["hunk_ids"].append(hid)
            hunks.append({"id": hid, "file_id": fid, "path": name,
                          "old_start": a, "old_count": ac, "new_start": b,
                          "new_count": bc, "diff": excerpt})
        require(not (record["hunk_ids"] or binary or item["status"] in {"added", "removed"}) or has_index,
                "Missing index header. File section may be truncated.")
        require(bool(record["hunk_ids"] or binary or mode_headers or rename_headers),
                "File section has no complete change. Diff may be truncated.")
        require(not marker_old or bool(record["hunk_ids"]), "Text markers have no hunks.")
        if blob_ids:
            old_blob, new_blob = blob_ids
            require((set(old_blob) == {"0"}) == (item["status"] == "added")
                    and (set(new_blob) == {"0"}) == (item["status"] == "removed"),
                    "Index blobs contradict file status.")
            if not record["hunk_ids"] and not binary:
                # Empty additions are the only content changes that need no hunk or binary marker.
                empty_add = item["status"] == "added" and EMPTY_BLOB.startswith(new_blob)
                empty_delete = item["status"] == "removed" and EMPTY_BLOB.startswith(old_blob)
                require(empty_add or empty_delete or old_blob == new_blob,
                        "Changed blobs have no text hunks or binary marker. Diff may be truncated.")
        elif rename_headers:
            require(similarity == 100, "Rename without content requires a complete similarity header.")
        if not has_index and not record["hunk_ids"] and not binary:
            old_object, new_object = item.get("old_object"), item.get("new_object")
            require(old_object is not None and new_object is not None
                    and old_object["sha"] == new_object["sha"],
                    "Metadata-only changes require matching GitHub object identities. Content may be omitted.")
        if "old_object" in item and "new_object" in item:
            old_object, new_object = item["old_object"], item["new_object"]
            require((old_object is None) == (item["status"] == "added")
                    and (new_object is None) == (item["status"] == "removed"), "Tree identities contradict file status.")
            for obj, kind in ((old_object, "old mode"), (new_object, "new mode"),
                              (old_object, "deleted file mode"), (new_object, "new file mode")):
                if kind in mode_headers:
                    require(obj is not None and obj["mode"] == mode_headers[kind], "Mode differs from recorded tree metadata.")
            for obj in (old_object, new_object):
                if obj:
                    modes.add(obj["mode"])
                    require(index_mode is None or obj["mode"] == index_mode, "Index mode differs from recorded tree metadata.")
            if old_object and new_object and old_object["mode"] != new_object["mode"]:
                require("old mode" in mode_headers and "new mode" in mode_headers, "Mode change is omitted from diff.")
            if blob_ids:
                for obj, blob in zip((old_object, new_object), blob_ids):
                    require(obj is None or obj["sha"].startswith(blob), "Diff index differs from recorded tree metadata.")
        if binary:
            require(item["additions"] == item["deletions"] == 0,
                    "Binary marker contradicts reported text changes. Cannot establish text coverage.")
        else:
            require((adds, deletes) == (item["additions"], item["deletions"]),
                    "Text diff counts disagree with file metadata. Content may be missing.")
        reasons = []
        if binary:
            reasons.append("Binary content is not inspectable as text.")
        if "160000" in modes:
            reasons.append("Submodule contents require manual review at the referenced commits.")
        if "120000" in modes:
            reasons.append("Symbolic link target and filesystem effects require manual review.")
        if not record["hunk_ids"] and not binary:
            reasons.append("No text hunks: inspect file metadata, mode, rename or empty-file change manually.")
        if reasons:
            manual.append({"file_id": fid, "path": name, "reasons": reasons})
        record["header"] = "\n".join(header_lines) + "\n"
        records.append(record)
    require(len({h["id"] for h in hunks}) == len(hunks), "Hunk ID collision.")
    return {"files": records, "hunks": hunks, "manual_review": manual,
            "coverage": {"files": len(records), "text_hunks": len(hunks),
                         "manual_files": len(manual), "excluded_text_hunks": 0}}
