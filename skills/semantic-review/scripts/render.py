"""Static HTML only: untrusted strings never become markup, CSS or URLs."""

import base64
import hashlib
from html import escape
from pathlib import Path
import unicodedata

from validate import DIMENSIONS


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


def level_class(attention):
    # Validated levels only. "not assessed" contains a space, which a class name cannot.
    return attention.replace(" ", "-")


def line_anchor(hunk_id, side, line):
    # Built from a validated hunk ID, side and integer line, so it is safe as an id and a link target.
    return f"{hunk_id}-{side}-{line}"


def evidence_list(items, hmap):
    return "<ul>" + "".join(
        f'<li><a href="#{line_anchor(e["hunk_id"], e["side"], e["line"])}">{text(hmap[e["hunk_id"]]["path"])} '
        f'({e["side"]} line {e["line"]})</a>: {text(e["explanation"])}</li>' for e in items) + "</ul>"


def cited_lines(layer):
    """Explanations for each line the layer cites, from its evidence and its dimension ratings."""
    cited = {}
    for evidence in layer["evidence"] + [e for rating in layer["dimensions"].values() for e in rating["evidence"]]:
        key = (evidence["hunk_id"], evidence["side"], evidence["line"])
        cited.setdefault(key, []).append(evidence["explanation"])
    return cited


def excerpt(hunk, cited):
    """The hunk as numbered rows. Cited rows are highlighted and followed by their explanations."""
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
        notes = list(dict.fromkeys(note for key in keys for note in cited.get(key, [])))
        out.extend(f'<span id="{line_anchor(*key)}"></span>' for key in keys if key in cited)
        kind = {"+": "add", "-": "del"}.get(row[0], "context")
        out.append(f'<span class="row {kind}{" cited" if notes else ""}">'
                   f'<span class="ln">{old_line or ""}</span><span class="ln">{new_line or ""}</span>{text(row)}</span>')
        out.extend(f'<span class="row note">{text(note)}</span>' for note in notes)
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
    # The URL uses validated identifiers rather than any URL supplied by the PR.
    url = f"https://github.com/{repo}/pull/{number}"
    inv = snapshot["inventory"]
    hmap = {h["id"]: h for h in inv["hunks"]}
    fmap = {f["id"]: f for f in inv["files"]}
    layers = {layer["id"]: layer for layer in plan["layers"]}
    hidden = hidden_characters(snapshot) | hidden_characters(plan)
    unicode_notice = ""
    if hidden:
        unicode_notice = ('<div class="notice"><p>Unicode warning: hidden characters are displayed as [U+XXXX NAME] markers. '
                          'Read snapshot.json for the original source text.</p>'
                          + listing(character_label(char) for char in sorted(hidden, key=ord)) + '</div>')
    out = ["<!doctype html><html lang=\"en\"><head><meta charset=\"utf-8\">",
           f'<meta http-equiv="Content-Security-Policy" content="{text(csp)}">',
           '<meta name="referrer" content="no-referrer">',
           '<meta name="viewport" content="width=device-width, initial-scale=1">',
           f"<title>Review guide: {text(repo)} #{number}</title><style>{css}</style></head><body>",
           '<header><h1>Layered review guide</h1>',
           '<p class="notice">Guidance only. This is not an approval or security certification. '
           'Review every layer, including low-attention changes. Hunk accounting does not prove the guidance is correct.</p>',
           notice_slot,
           unicode_notice,
           f'<h2>{text(snapshot["title"])}</h2><p><a href="{text(url)}" rel="noreferrer">{text(repo)} #{number}</a></p>',
           '<div class="meta">',
           paragraph("Base SHA: " + snapshot["base_sha"]), paragraph("Head SHA: " + snapshot["head_sha"]),
           paragraph("Old-side context SHA: " + snapshot.get("diff_base_sha", snapshot["base_sha"])),
           paragraph("Fetched: " + snapshot["fetched_at"]),
           checked_slot,
           paragraph("Snapshot: " + snapshot["snapshot_id"]), '</div></header>',
           '<section><h2>Coverage and boundaries</h2>',
           paragraph(f'{len(inv["files"])} files; {len(inv["hunks"])} text hunks assigned exactly once; '
                     f'{len(inv["manual_review"])} files require manual review; 0 text hunks excluded.'),
           paragraph("The retrieved GitHub PR diff reconciles with the file inventory. Unsupported content remains outside text review."),
           paragraph("This is a snapshot. Verify the current PR base and head before approving. Rerun after either changes."),
           paragraph("GitHub received read requests. The selected agent provider processes review context under your existing account policies."),
           '<h3>Manual review required</h3>']
    if not inv["manual_review"]:
        out.append(paragraph("No unsupported content was identified in this snapshot."))
    for manual in inv["manual_review"]:
        out.extend([f'<h4 class="path">{text(manual["path"])}</h4>', listing(manual["reasons"])])
    out.extend(['</section><section><h2>Change overview</h2>', paragraph(plan["overview"]),
                '</section><div class="layout"><nav aria-label="Review layers"><h2>Review order</h2><ol>'])
    for lid in plan["review_order"]:
        layer = layers[lid]
        levels = "".join(f'<li>{label}: <span class="{level_class(layer["dimensions"][key]["attention"])}">'
                         f'{layer["dimensions"][key]["attention"]}</span></li>' for key, label in DIMENSIONS.items())
        out.append(f'<li><a href="#{lid}">{lid}: {text(layer["title"])}</a> ({layer["attention"]})'
                   f'<ul class="levels">{levels}</ul></li>')
    out.append('</ol><p>Ask the terminal agent: “Walk me through L3.”</p></nav><main>')
    for lid in plan["review_order"]:
        layer = layers[lid]
        out.extend([f'<article id="{lid}"><h2>{lid}: {text(layer["title"])}</h2>',
                    f'<p class="attention {layer["attention"]}">{layer["attention"]} attention</p>',
                    paragraph(layer["attention_reason"]), '<h3>Why these changes belong together</h3>',
                    paragraph(layer["why"]), '<h3>Change and affected behavior</h3>',
                    paragraph(layer["summary"]), paragraph(layer["affected_behavior"])])
        for label, field in (("Risks", "risks"), ("Uncertainty", "uncertainties"),
                             ("Reviewer questions", "questions"), ("Suggested checks", "checks")):
            if layer[field]:
                out.extend([f"<h3>{label}</h3>", listing(layer[field])])
        out.append('<h3>Review dimensions</h3>')
        for key, label in DIMENSIONS.items():
            rating = layer["dimensions"][key]
            out.extend([f'<h4>{label}: <span class="attention {level_class(rating["attention"])}">'
                        f'{rating["attention"]}</span></h4>', paragraph(rating["reason"])])
            if rating["question"]:
                out.append(paragraph("Question: " + rating["question"]))
            if rating["evidence"]:
                out.append(evidence_list(rating["evidence"], hmap))
        out.extend(['<h3>Evidence</h3>', evidence_list(layer["evidence"], hmap),
                    '<h3>Tests visible in the diff</h3>', paragraph(layer["test_note"])])
        for test in layer["tests"]:
            out.append(paragraph(f'{test["description"]} [{test["hunk_id"]}] : not run'))
        out.append(paragraph("Suggested checks and tests: not run by this skill."))
        if layer["depends_on"]:
            out.append(paragraph("Review first: " + ", ".join(layer["depends_on"])))
        out.extend(['<h3>Diff excerpts</h3>',
                    paragraph("Highlighted lines are where this layer's evidence points. Review the other lines too.")])
        cited = cited_lines(layer)
        for hid in layer["hunk_ids"]:
            hunk = hmap[hid]
            out.extend([f'<details open id="{hid}"><summary>{text(hunk["path"])} '
                        f'| old {hunk["old_start"]},{hunk["old_count"]} '
                        f'| new {hunk["new_start"]},{hunk["new_count"]} | {hid}</summary>',
                        f'<pre class="diff"><code>{excerpt(hunk, cited)}</code></pre></details>'])
        out.append('</article>')
    out.append('</main></div><section><h2>Changed-file inventory</h2>')
    for file in fmap.values():
        out.extend([f'<details><summary>{text(file["filename"])} ({text(file["status"])})</summary>',
                    paragraph(f'{file["additions"]} additions; {file["deletions"]} deletions; {len(file["hunk_ids"])} text hunks.'),
                    f'<pre><code>{text(file["header"])}</code></pre></details>'])
    out.append('</section></body></html>')
    # A callback performs the final network check after constructing all diff excerpts.
    state = freshness() if callable(freshness) else freshness
    notice = f'<p class="notice {"stale" if state["status"] != "current" else ""}">{text(state["message"])}</p>'
    return "\n".join(notice if part is notice_slot else
                     paragraph("State checked: " + state["checked_at"]) if part is checked_slot else part
                     for part in out)
