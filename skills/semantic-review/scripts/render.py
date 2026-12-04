"""Static HTML only: untrusted strings never become markup, CSS or URLs."""

import base64
import hashlib
from html import escape
from pathlib import Path
import unicodedata

from validate import DIMENSIONS, NOT_CHECKED, POINT_FIELDS, VERDICTS


# What each dimension judges, shown when the reader hovers its verdict.
DIMENSION_HINTS = {"trade_offs": "What the change gains and what it gives up",
                   "readability": "How easily people and coding agents can understand and safely change the code",
                   "docs": "Whether code comments and public docs match the change"}
# A verdict's position in VERDICTS sets its style and icon: no concern, a point to weigh, a concern.
VERDICT_STYLES = (("good", "\u2713"), ("minor", "!"), ("major", "\u2715"))
FIELD_TAGS = {"risks": "Risk", "uncertainties": "Uncertain", "questions": "Ask", "checks": "Check, not run"}
# Sorts unranked items after every ranked one.
UNRANKED = 99


def hidden_character(char):
    category = unicodedata.category(char)
    return ((category in {"Cc", "Cf", "Zl", "Zp"} and char not in "\n\t")
            or (category == "Zs" and char != " "))


def character_label(char):
    return f"U+{ord(char):04X} {unicodedata.name(char, 'CONTROL CHARACTER')}"


def hidden_characters(value):
    if isinstance(value, str):
        return {char for char in value if hidden_character(char)}
    found = set()
    if isinstance(value, dict):
        children = value.values()
    elif isinstance(value, list):
        children = value
    else:
        children = ()
    for child in children:
        found.update(hidden_characters(child))
    return found


def text(value):
    visible = "".join(f"[{character_label(char)}]" if hidden_character(char) else char for char in str(value))
    return escape(visible, quote=True)


def paragraph(value):
    return f"<p>{text(value)}</p>"


def listing(values):
    return "<ul>" + "".join(f"<li>{text(v)}</li>" for v in values) + "</ul>"


def pill(attention, label):
    # A validated layer attention (high, medium or low), so it is safe as a class name.
    return f'<span class="pill {attention}">{text(label)}</span>'


def verdict_pill(key, rating, labelled=True):
    """A dimension's verdict with its icon. Hovering shows what the dimension judges and the agent's reason."""
    verdict = rating["verdict"]
    style, icon = ("unchecked", "\u2013") if verdict == NOT_CHECKED else VERDICT_STYLES[VERDICTS[key].index(verdict)]
    label = f'{DIMENSIONS[key]}: {verdict.capitalize()}' if labelled else verdict.capitalize()
    hint = f'{DIMENSION_HINTS[key]}. {rating["reason"]}'
    return (f'<span class="verdict {style}" title="{text(hint)}"><span class="icon" aria-hidden="true">{icon}</span> '
            f'{text(label)}</span>')


def line_anchor(hunk_id, side, line):
    # Built from a validated hunk ID, side and integer line, so it is safe as an id and a link target.
    return f"{hunk_id}-{side}-{line}"


def pr_file_link(pr_url, path):
    """GitHub's anchor for a file in the PR's changes: the SHA-256 of its path. Hex digits only, so a path can't inject."""
    return f"{pr_url}/files#diff-{hashlib.sha256(path.encode()).hexdigest()}"


def pr_line_link(pr_url, path, side, line):
    return f'{pr_file_link(pr_url, path)}{"R" if side == "new" else "L"}{line}'


def cited_lines(layer):
    """Explanations for each line the layer cites, tagged with the dimension that cites it, if any."""
    cited = {}
    for evidence in layer["evidence"]:
        cited.setdefault((evidence["hunk_id"], evidence["side"], evidence["line"]), []).append(("", evidence["explanation"]))
    for key, rating in layer["dimensions"].items():
        for evidence in rating["evidence"]:
            cited.setdefault((evidence["hunk_id"], evidence["side"], evidence["line"]), []).append(
                (DIMENSIONS[key], evidence["explanation"]))
    return cited


def note_tags(tags):
    return f'<span class="tag">{" · ".join(tags)}</span>' if tags else ""


def excerpt(hunk, cited, points, pr_url):
    """The hunk as numbered rows. Cited rows are highlighted and followed by their notes and a link to the PR."""
    rows = hunk["diff"].split("\n")[:-1]
    old, new = hunk["old_start"], hunk["new_start"]
    # Rows are block elements, so they are joined without newlines. A newline in <pre> would add a blank row.
    out = [f'<span class="row hunk-header">{text(rows[0])}</span>']
    for row in rows[1:]:
        if row.startswith("\\"):
            out.append(f'<span class="row marker">{text(row)}</span>')
            continue
        old_line = old if row[0] in " -" else None
        new_line = new if row[0] in " +" else None
        keys = [(hunk["id"], side, line) for side, line in (("old", old_line), ("new", new_line)) if line is not None]
        # One note per distinct text, tagged with every dimension that cites it.
        notes = {}
        for tag, note in (entry for key in keys for entry in cited.get(key, [])):
            tags = notes.setdefault(note, [])
            if tag and tag not in tags:
                tags.append(tag)
        marks = [mark for key in keys for mark in points.get(key, [])]
        out.extend(f'<span id="{line_anchor(*key)}"></span>' for key in keys if key in cited or key in points)
        kind = {"+": "add", "-": "del"}.get(row[0], "context")
        state = " point" if marks else " cited" if notes else ""
        badge = f'<span class="badge">{marks[0][0]}</span>' if marks else ""
        out.append(f'<span class="row {kind}{state}"><span class="gut">{badge}</span><span class="ln">{old_line or ""}</span>'
                   f'<span class="ln">{new_line or ""}</span>{text(row)}</span>')
        rendered = ([f'<span class="row note point-note"><span class="badge">{n}</span> {text(item)}' for n, item in marks]
                    + [f'<span class="row note">{note_tags(tags)}{text(note)}' for note, tags in notes.items()])
        if rendered:
            # The last note carries the link, so a cited line gets one link however many notes it has.
            side, line = keys[-1][1:]
            link = (f' <a class="pr" href="{text(pr_line_link(pr_url, hunk["path"], side, line))}" rel="noreferrer" '
                    'target="_blank">View in PR</a>')
            rendered[-1] += link
            out.extend(note + "</span>" for note in rendered)
        old += old_line is not None
        new += new_line is not None
    return "".join(out)


def render(snapshot, plan, freshness):
    notice_slot, checked_slot = object(), object()
    css = (Path(__file__).resolve().parent.parent / "assets" / "report.css").read_text()
    style_hash = base64.b64encode(hashlib.sha256(css.encode()).digest()).decode()
    csp = ("default-src 'none'; script-src 'none'; connect-src 'none'; img-src 'none'; "
           "font-src 'none'; media-src 'none'; object-src 'none'; frame-src 'none'; "
           "base-uri 'none'; form-action 'none'; style-src 'sha256-" + style_hash + "'")
    repo, number = snapshot["repository"], snapshot["pr"]
    # Every URL uses validated identifiers or a hash of a path, never a URL supplied by the PR.
    url = f"https://github.com/{repo}/pull/{number}"
    inv = snapshot["inventory"]
    hmap = {h["id"]: h for h in inv["hunks"]}
    fmap = {f["id"]: f for f in inv["files"]}
    layers = {layer["id"]: layer for layer in plan["layers"]}
    order = plan["review_order"]
    # Each attention point is numbered by its rank and shows the layer item it names.
    ranked = [(n, point, layers[point["layer"]][point["field"]][point["index"]])
              for n, point in enumerate(plan["attention_points"], 1)]
    hidden = hidden_characters(snapshot) | hidden_characters(plan)

    out = ["<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">",
           f'<meta http-equiv="Content-Security-Policy" content="{text(csp)}">',
           '<meta name="referrer" content="no-referrer">',
           '<meta name="viewport" content="width=device-width, initial-scale=1">',
           f"<title>Review guide: {text(repo)} #{number}</title><style>{css}</style></head><body>",
           '<header class="top"><div class="wrap"><p class="eyebrow">Layered review guide</p>',
           f'<h1>{text(snapshot["title"])}</h1><p class="meta"><a href="{text(url)}" rel="noreferrer">{text(repo)} #{number}</a>',
           f'<span>head <code>{text(snapshot["head_sha"][:12])}</code></span>', checked_slot,
           f'<span>{len(inv["files"])} files, {len(inv["hunks"])} hunks, each in one layer</span></p>',
           notice_slot]
    if hidden:
        out.append('<div class="notice"><p>Unicode warning: hidden characters are displayed as [U+XXXX NAME] markers. '
                   'Read snapshot.json for the original source text.</p>'
                   + listing(character_label(char) for char in sorted(hidden, key=ord)) + '</div>')
    if inv["manual_review"]:
        # U+FE0E asks for the text form of the sign, so it takes the warning color instead of rendering as an emoji.
        out.append('<div class="manual" role="note"><h2><span class="icon" aria-hidden="true">\u26a0\ufe0e</span> '
                   'Manual review required</h2><p>These files have no text diff, so no layer covers them.</p><ul>')
        for manual in inv["manual_review"]:
            out.append(f'<li><a class="path" href="{text(pr_file_link(url, manual["path"]))}" rel="noreferrer" target="_blank">'
                       f'{text(manual["path"])}</a>: {text(" ".join(manual["reasons"]))}</li>')
        out.append('</ul></div>')
    out.append('</div></header><div class="shell wrap"><nav class="rail" aria-label="Review layers"><h2>Layers</h2><ol>')
    for lid in order:
        layer = layers[lid]
        flagged = sum(len(layer[field]) for field in POINT_FIELDS)
        out.append(f'<li><a href="#{lid}"><span class="dot {layer["attention"]}"></span><b>{lid}</b> {text(layer["title"])}'
                   f'<small>{layer["attention"]} focus · {len(layer["hunk_ids"])} hunks · {flagged} flagged</small></a></li>')
    if order:
        out.append(f'</ol><p class="muted">Ask the terminal agent: “Walk me through {order[0]}.”</p></nav><main>')
    else:
        out.append('</ol></nav><main>')
    out.append(f'<section class="overview"><h2>Change overview</h2>{paragraph(plan["overview"])}</section>')
    if ranked:
        out.append('<section class="start" id="start"><h2>Start here</h2><ol>')
        for n, point, item in ranked:
            ref = point["line"]
            path = hmap[ref["hunk_id"]]["path"]
            out.append(f'<li><span class="badge">{n}</span><div><span class="tag">{FIELD_TAGS[point["field"]]} · {point["layer"]}</span>'
                       f'{text(item)}<br><a class="where" href="#{line_anchor(ref["hunk_id"], ref["side"], ref["line"])}">'
                       f'{text(path)}:{ref["line"]}{" (old side)" if ref["side"] == "old" else ""}</a></div></li>')
        out.append('</ol></section>')
    for position, lid in enumerate(order):
        layer = layers[lid]
        # Several points can share a line, so each line keeps every point on it in rank order.
        points = {}
        for n, p, item in ranked:
            if p["layer"] == lid:
                points.setdefault((p["line"]["hunk_id"], p["line"]["side"], p["line"]["line"]), []).append((n, item))
        numbered = {(p["field"], p["index"]): n for n, p, _ in ranked if p["layer"] == lid}
        dims = "".join(verdict_pill(key, layer["dimensions"][key]) for key in DIMENSIONS)
        # Open by default: low attention never means skip.
        out.extend([f'<details class="layer" id="{lid}" open><summary><h2>{lid}: {text(layer["title"])}</h2>',
                    pill(layer["attention"], "Focus: " + layer["attention"]), f'<span class="dims">{dims}</span></summary>',
                    f'<div class="brief"><p><strong>{text(layer["attention_reason"])}</strong> {text(layer["summary"])}</p>'])
        items = [(numbered.get((field, i)), field, item) for field in POINT_FIELDS for i, item in enumerate(layer[field])]
        items += [(None, key, rating["question"]) for key, rating in layer["dimensions"].items() if rating["question"]]
        if items:
            out.append('<ul class="look">')
            for n, field, item in sorted(items, key=lambda entry: entry[0] or UNRANKED):
                lead = f'<span class="badge">{n}</span> ' if n else ""
                tag = FIELD_TAGS.get(field) or f"Ask, {DIMENSIONS[field]}"
                out.append(f'<li>{lead}<span class="tag">{tag}</span>{text(item)}</li>')
            out.append('</ul>')
        else:
            out.append('<p class="muted">Nothing flagged. Read the diff below.</p>')
        out.extend(['<details class="more"><summary>Behavior, grouping, tests and ratings</summary>',
                    '<h3>Affected behavior</h3>', paragraph(layer["affected_behavior"]),
                    '<h3>Why these changes belong together</h3>', paragraph(layer["why"]), '<h3>Review dimensions</h3><dl>'])
        for key, label in DIMENSIONS.items():
            rating = layer["dimensions"][key]
            out.append(f'<dt>{label} {verdict_pill(key, rating, labelled=False)}</dt>'
                       f'<dd><span class="muted">{DIMENSION_HINTS[key]}.</span> {text(rating["reason"])}</dd>')
        out.extend(['</dl><h3>Tests visible in the diff</h3>', paragraph(layer["test_note"])])
        if layer["tests"]:
            out.append(listing(f'{test["description"]}: not run' for test in layer["tests"]))
        out.append(paragraph("Suggested checks and tests: not run by this skill."))
        if layer["depends_on"]:
            out.append(paragraph("Review first: " + ", ".join(layer["depends_on"])))
        out.append('</details></div>')
        cited = cited_lines(layer)
        files = {}
        for hid in layer["hunk_ids"]:
            files.setdefault(hmap[hid]["path"], []).append(hmap[hid])
        for path, hunks in files.items():
            noted = any(key[0] == hunk["id"] for hunk in hunks for key in list(cited) + list(points))
            label = "" if noted else '<span class="muted"> no notes, still review</span>'
            out.append(f'<details class="file"{" open" if noted else ""}><summary><span class="path">{text(path)}</span>{label}'
                       f'<a class="pr" href="{text(pr_file_link(url, path))}" rel="noreferrer" target="_blank">Open in PR</a></summary>')
            out.extend(f'<pre class="diff" id="{hunk["id"]}"><code>{excerpt(hunk, cited, points, url)}</code></pre>' for hunk in hunks)
            out.append('</details>')
        if position + 1 < len(order):
            following = order[position + 1]
            out.append(f'<p class="next"><a href="#{following}">Next: {following} {text(layers[following]["title"])}</a></p>')
        else:
            out.append('<p class="next muted">Last layer. Verify base and head before approving.</p>')
        out.append('</details>')
    out.extend(['<details class="foot"><summary>Snapshot details and boundaries</summary><div class="meta-list">',
                paragraph("Base SHA: " + snapshot["base_sha"]), paragraph("Head SHA: " + snapshot["head_sha"]),
                paragraph("Old-side context SHA: " + snapshot.get("diff_base_sha", snapshot["base_sha"])),
                paragraph("Fetched: " + snapshot["fetched_at"]), paragraph("Snapshot: " + snapshot["snapshot_id"]), '</div>',
                paragraph(f'{len(inv["files"])} files; {len(inv["hunks"])} text hunks assigned exactly once; '
                          f'{len(inv["manual_review"])} files require manual review; 0 text hunks excluded.'),
                paragraph("The retrieved GitHub PR diff reconciles with the file inventory. Unsupported content remains outside text review."),
                paragraph("This is a snapshot. Verify the current PR base and head before approving. Rerun after either changes."),
                paragraph("GitHub received read requests. The selected agent provider processes review context under your existing account policies."),
                paragraph("Links to the PR open its current state, which can differ from this snapshot."),
                '<h3>Changed files</h3><ul class="files">'])
    for file in fmap.values():
        out.append(f'<li><span class="path">{text(file["filename"])}</span> ({text(file["status"])}): '
                   f'{file["additions"]} additions, {file["deletions"]} deletions, {len(file["hunk_ids"])} text hunks</li>')
    out.append('</ul></details></main></div></body></html>')
    # A callback performs the final network check after constructing all diff excerpts.
    state = freshness() if callable(freshness) else freshness
    notice = f'<p class="notice {"current" if state["status"] == "current" else "stale"}">{text(state["message"])}</p>'
    checked = f'<span>checked {text(state["checked_at"])}</span>'
    return "\n".join(notice if part is notice_slot else checked if part is checked_slot else part for part in out)

