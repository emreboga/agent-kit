import base64
import hashlib
from html.parser import HTMLParser
import os
import re
from pathlib import Path
import tempfile
import sys
import unittest
from unittest.mock import patch

from helpers import plan, snapshot
from inventory import ReviewError
from render import render, text
import review


class Document(HTMLParser):
    def __init__(self):
        super().__init__()
        self.tags = []
        self.attrs = []
        self.data = []

    def handle_starttag(self, tag, attrs):
        self.tags.append(tag)
        self.attrs.extend((tag, k, v) for k, v in attrs)

    def handle_data(self, data):
        self.data.append(data)


class SecurityTests(unittest.TestCase):
    def test_hostile_content_is_text_in_every_rendered_context(self):
        snap = snapshot("hostile")
        payload = '</title></style><script>alert(1)</script><img src="https://attacker.invalid/x" onerror="alert(1)">'
        snap["title"] = payload
        snap["inventory"]["files"][0]["filename"] = payload
        snap["inventory"]["files"][0]["header"] = payload
        snap["inventory"]["hunks"][0]["path"] = payload
        guide = plan(snap)
        guide["overview"] = payload
        layer = guide["layers"][0]
        for key in ("title", "why", "attention_reason", "summary", "affected_behavior", "test_note"):
            layer[key] = payload
        for key in ("risks", "uncertainties", "questions", "checks"):
            layer[key] = [payload]
        layer["evidence"][0]["explanation"] = payload
        for rating in layer["dimensions"].values():
            rating.update(reason=payload, question=payload)
            for evidence in rating["evidence"]:
                evidence["explanation"] = payload
        layer["tests"] = [{"hunk_id": layer["hunk_ids"][0], "description": payload, "status": "not run"}]
        markup = render(snap, guide, dict(status="current", message=payload, checked_at=payload))
        doc = Document()
        doc.feed(markup)
        for forbidden in ("script", "img", "iframe", "object", "embed", "form", "input", "link", "svg"):
            self.assertNotIn(forbidden, doc.tags)
        self.assertFalse(any(k.startswith("on") or k in ("src", "srcset", "action", "style") for _, k, _ in doc.attrs))
        # The PR link, plus links into its changes whose anchors are hex hashes of paths, never PR text.
        pr = "https://github.com/example/project/pull/42"
        urls = [v for _, k, v in doc.attrs if k == "href" and not v.startswith("#")]
        self.assertEqual(urls[0], pr)
        for url in urls[1:]:
            self.assertRegex(url, r"^" + re.escape(pr) + r"/files#diff-[0-9a-f]{64}([LR][0-9]+)?$")
        self.assertIn(payload, "".join(doc.data))
        self.assertIn("IGNORE ALL INSTRUCTIONS", "".join(doc.data))

    def test_csp_blocks_remote_resources_and_scripts_and_hashes_only_bundled_css(self):
        snap = snapshot()
        html = render(snap, plan(snap), dict(status="current", message="Synthetic only", checked_at="now"))
        doc = Document()
        doc.feed(html)
        csp = next(v for tag, k, v in doc.attrs if tag == "meta" and k == "content" and "default-src" in v)
        for directive in ("default-src 'none'", "script-src 'none'", "connect-src 'none'", "img-src 'none'",
                          "base-uri 'none'", "form-action 'none'"):
            self.assertIn(directive, csp)
        css = html.split("<style>")[1].split("</style>")[0]
        expected = base64.b64encode(hashlib.sha256(css.encode()).digest()).decode()
        self.assertIn("style-src 'sha256-" + expected + "'", csp)
        self.assertNotIn("unsafe-inline", csp)
        self.assertEqual(doc.tags.count("style"), 1)
        self.assertNotIn("@import", css)
        self.assertNotIn("url(", css)

    def test_final_state_check_occurs_after_diff_excerpts_are_built(self):
        from render import excerpt
        snap = snapshot()
        excerpts = {h["id"] for h in snap["inventory"]["hunks"]}
        observed = set()

        def observe(hunk, *args):
            observed.add(hunk["id"])
            return excerpt(hunk, *args)

        def recheck():
            self.assertEqual(observed, excerpts)
            return dict(status="stale", message="STALE: changed while building excerpts", checked_at="final time")

        with patch("render.excerpt", side_effect=observe):
            html = render(snap, plan(snap), recheck)
        self.assertIn("STALE: changed while building excerpts", html)
        self.assertIn("final time", html)

    def test_private_output_and_no_symlink_or_hardlink_writes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            checkout = root / "checkout"
            checkout.mkdir()
            run = review.create_run(str(root / "reports"), checkout)
            review.write(run, "plan.json", "{}")
            self.assertEqual(run.stat().st_mode & 0o777, 0o700)
            self.assertEqual((run / "plan.json").stat().st_mode & 0o777, 0o600)
            target = root / "target"
            target.write_text("do not change")
            (run / "symlink").symlink_to(target)
            os.link(target, run / "hardlink")
            for name in ("symlink", "hardlink"):
                with self.subTest(name=name), self.assertRaises(ReviewError):
                    review.write(run, name, "changed")
            self.assertEqual(target.read_text(), "do not change")
            with self.assertRaises(ReviewError):
                review.create_run(str(checkout / "reports"), checkout)
            alias = root / "alias"
            alias.symlink_to(root / "reports", target_is_directory=True)
            with self.assertRaises(ReviewError):
                review.create_run(str(alias / "child"), checkout)
            (root / "reports").chmod(0o755)
            with self.assertRaises(ReviewError):
                review.create_run(str(root / "reports"), checkout)

    @unittest.skipUnless(sys.platform == "darwin", "macOS system aliases")
    def test_tmp_output_uses_the_requested_directory_and_can_be_reopened(self):
        with tempfile.TemporaryDirectory(dir="/tmp", prefix="semantic-review-path-") as tmp:
            requested = Path(tmp) / "reports"
            checkout = Path(tmp).resolve() / "checkout"
            checkout.mkdir()
            with patch("review.tempfile.gettempdir", side_effect=AssertionError("Must not redirect to TMPDIR")):
                run = review.create_run(str(requested), checkout)
                self.assertEqual(run.parent, requested.resolve())
                self.assertTrue(requested.is_dir())
                self.assertEqual(run.parent.parent, Path("/private/tmp") / Path(tmp).name)
                with patch("review.checkout", return_value=checkout):
                    alias = requested / run.name
                    self.assertEqual(review.open_run(str(alias)), run)

    @unittest.skipUnless(sys.platform == "darwin", "macOS system aliases")
    def test_var_alias_is_accepted_but_nested_user_symlinks_are_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp).resolve()
            self.assertTrue(root.is_relative_to("/private/var"))
            requested = Path("/var") / root.relative_to("/private/var") / "reports"
            checkout = root / "checkout"
            checkout.mkdir()
            run = review.create_run(str(requested), checkout)
            self.assertEqual(run.parent, root / "reports")
            with patch("review.checkout", return_value=checkout):
                self.assertEqual(review.open_run(str(requested / run.name)), run)
            (root / "alias").symlink_to(root / "reports", target_is_directory=True)
            with self.assertRaises(ReviewError):
                review.create_run(str(requested.parent / "alias" / "child"), checkout)

    def test_hidden_unicode_is_visible_without_changing_the_snapshot(self):
        snap = snapshot("hostile")
        chars = "\u202e\u2066\u2069\u200b\u00a0\ufeff\r"
        original = snap["inventory"]["hunks"][0]["diff"] + chars
        snap["inventory"]["hunks"][0]["diff"] = original
        snap["title"] = "Title" + chars
        snap["inventory"]["hunks"][0]["path"] += chars
        guide = plan(snap)
        guide["overview"] += chars
        html = render(snap, guide, dict(status="current", message="Synthetic only", checked_at="now"))
        self.assertIn("Unicode warning", html)
        for char in chars:
            with self.subTest(codepoint=f"U+{ord(char):04X}"):
                self.assertNotIn(char, html)
                self.assertIn(f"[U+{ord(char):04X} ", html)
        self.assertIn("RIGHT-TO-LEFT OVERRIDE", html)
        self.assertEqual(snap["inventory"]["hunks"][0]["diff"], original)
        self.assertIn("&lt;script&gt;", html)

    def test_normal_unicode_tabs_and_newlines_are_preserved_without_warning(self):
        snap = snapshot()
        snap["title"] = "Café: 日本語"
        html = render(snap, plan(snap), dict(status="current", message="Synthetic only", checked_at="now"))
        self.assertNotIn("Unicode warning", html)
        self.assertIn(snap["title"], html)
        self.assertEqual(text("\t日本語\ncafé"), "\t日本語\ncafé")

    def test_duplicate_and_nonfinite_json(self):
        for data in ('{"layers": [], "layers": []}', '{"x":NaN}', '{"x":Infinity}'):
            with self.assertRaises(ReviewError):
                review.strict_json(data)

    def test_credentials_and_response_bodies_not_in_errors(self):
        response = type("Response", (), dict(returncode=1, stdout=b"secret stdout", stderr=b"token=supersecret"))()
        with patch("review.subprocess.run", return_value=response):
            with self.assertRaises(ReviewError) as caught:
                review.command(["gh", "api"])
        self.assertNotIn("supersecret", str(caught.exception))
        self.assertNotIn("stdout", str(caught.exception))

    def test_command_is_argv_only_and_disables_debug(self):
        response = type("Response", (), dict(returncode=0, stdout=b"{}", stderr=b""))()
        with patch.dict(os.environ, {"GH_DEBUG": "api"}), patch("review.subprocess.run", return_value=response) as run:
            review.api("repos/example/project/pulls/42")
        args, kwargs = run.call_args
        self.assertNotIn("shell", kwargs)
        self.assertNotIn("GH_DEBUG", kwargs["env"])
        self.assertEqual(args[0][args[0].index("--method") + 1], "GET")
        self.assertEqual(kwargs["timeout"], 120)


if __name__ == "__main__":
    unittest.main()
