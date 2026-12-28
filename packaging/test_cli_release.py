"""Release eligibility and isolated version stamping, without a GitHub write token."""

import os
import shutil
import tempfile
import tomllib
import unittest
from pathlib import Path
from unittest.mock import patch

import cli_release as release


class VersionTests(unittest.TestCase):
    def test_numeric_order_and_label_priority(self):
        def bump(*labels):
            return release.next_tag(
                "v0.3.0", ["v0.3.9", "v0.3.10", "v2.0.0-rc1", "preview-12"], set(labels)
            )

        self.assertEqual(bump(), "v0.3.11")
        self.assertEqual(bump("bug"), "v0.3.11")
        self.assertEqual(bump("feature"), "v0.4.0")
        self.assertEqual(bump("enhancement", "fix"), "v0.4.0")
        self.assertEqual(bump("feature", "breaking-change"), "v1.0.0")

    def test_stamp_only_own_versions_and_reject_drift(self):
        with tempfile.TemporaryDirectory() as folder:
            root = Path(folder)
            paths = [
                "cli/engine/pyproject.toml",
                "cli/engine/uv.lock",
                "cli/engine/omnix_cli/__init__.py",
                "cli/terminal/Cargo.toml",
                "cli/terminal/Cargo.lock",
            ]
            for relative in paths:
                target = root / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(release.ROOT / relative, target)
            original = release.source_tag(root)
            tag = release.next_tag(original, [], set())
            with self.assertRaises(ValueError):
                release.stamp(root, "v1.0.0\nbad=value")
            with self.assertRaises(ValueError):
                release.stamp(root, "v0.0.0")
            release.stamp(root, tag)
            self.assertEqual(release.source_tag(root), tag)
            self.assertIn(f'__version__ = "{tag[1:]}"', (root / paths[2]).read_text())
            for relative, name in ((paths[1], "omnix-cli"), (paths[4], "omnix-tui")):
                before = tomllib.loads((release.ROOT / relative).read_text())
                after = tomllib.loads((root / relative).read_text())
                package = next(p for p in before["package"] if p["name"] == name)
                package["version"] = tag[1:]
                self.assertEqual(before, after)
            (root / paths[4]).write_text("stale")
            with self.assertRaisesRegex(ValueError, "Cargo.lock"):
                release.stamp(root, release.next_tag(tag, [], set()))
            self.assertEqual(release.source_tag(root), tag)


@patch.dict(
    os.environ,
    GITHUB_REPOSITORY=release.REPOSITORY,
    GITHUB_REF="refs/heads/main",
    GITHUB_EVENT_NAME="push",
)
class PlanTests(unittest.TestCase):
    sha = "a" * 40

    def setUp(self):
        self.pr = dict(
            number=91,
            base={"ref": "main"},
            merged_at="today",
            merge_commit_sha=self.sha,
            labels=[],
        )
        self.responses = {
            f"commits/{self.sha}/pulls": [self.pr],
            "pulls/91/files?per_page=100": [{"filename": "cli/engine/app.py"}],
            "releases?per_page=100": [],
        }
        self.git = {
            ("git", "rev-parse", "HEAD"): self.sha,
            ("git", "tag", "--contains", self.sha, "--list", "v*"): "",
            ("git", "tag", "--list", "v*"): "v0.3.0",
        }

    def plan(self):
        with (
            patch.object(release, "api", side_effect=self.responses.__getitem__),
            patch.object(release, "output", side_effect=lambda *args: self.git[args]),
            patch.object(release, "source_tag", return_value="v0.3.0"),
        ):
            return release.plan(self.sha)

    def test_only_exact_main_merges(self):
        self.assertEqual(self.plan(), "v0.3.1")
        for change in (
            dict(merged_at=None),
            dict(merge_commit_sha="other"),
            dict(base={"ref": "next"}),
        ):
            self.responses[f"commits/{self.sha}/pulls"] = [self.pr | change]
            self.assertIsNone(self.plan())
        self.responses[f"commits/{self.sha}/pulls"] = []
        self.assertIsNone(self.plan())
        with patch.dict(os.environ, GITHUB_REF="refs/heads/feature"):
            with self.assertRaises(ValueError):
                self.plan()

    def test_docs_renames_and_skip(self):
        file = self.responses["pulls/91/files?per_page=100"][0]
        file["filename"] = "cli/engine/README.md"
        self.assertIsNone(self.plan())
        file["previous_filename"] = "cli/engine/old.py"
        self.pr["labels"] = [{"name": "Enhancement"}]
        self.assertEqual(self.plan(), "v0.4.0")
        self.pr["labels"].append({"name": "skip-release"})
        self.assertIsNone(self.plan())

    def test_drafts_reserve_versions_and_retries_skip(self):
        draft = dict(tag_name="v0.3.1", target_commitish="b" * 40, draft=True)
        self.responses["releases?per_page=100"].append(draft)
        merge_base = ("git", "merge-base", self.sha, draft["target_commitish"])
        self.git[merge_base] = draft["target_commitish"]
        self.assertEqual(self.plan(), "v0.3.2")
        self.git[merge_base] = self.sha
        self.assertIsNone(self.plan())
        draft["target_commitish"] = self.sha
        self.assertIsNone(self.plan())
        self.responses["releases?per_page=100"] = []
        self.git[("git", "tag", "--contains", self.sha, "--list", "v*")] = "v0.4.0"
        self.assertIsNone(self.plan())
