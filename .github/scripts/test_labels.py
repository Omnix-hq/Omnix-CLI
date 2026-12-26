from pathlib import Path
import unittest
from unittest.mock import call, patch

import labels


TEMPLATE = (Path(__file__).resolve().parents[1] / "pull_request_template.md").read_text()


def choose(name):
    return TEMPLATE.replace(f"[ ] `{name}`", f"[x] `{name}`")


class LabelTests(unittest.TestCase):
    def test_template_choices(self):
        self.assertIsNone(labels.pr_type(TEMPLATE))
        for name in labels.TYPES:
            self.assertEqual(labels.pr_type(choose(name).replace("\n", "\r\n")), name)
        self.assertIsNone(labels.pr_type(TEMPLATE.replace("[ ]", "[X]")))

    def test_reject_non_choices(self):
        for name in ("breaking-change", "skip-release", "priority: P1", "unrecognized"):
            self.assertIsNone(labels.pr_type(f"## Change type\n- [x] `{name}`"))
        for body in ("", f"<!-- {choose('bug')} -->", f"```\n{choose('bug')}\n```",
                     "## Other\n- [x] `bug`", choose("bug") + choose("refactor")):
            self.assertIsNone(labels.pr_type(body))

    def test_issue_forms_and_platform(self):
        text = ("### Bug summary\r\n\r\nProblem\r\n\r\n### CLI component\r\n\r\nTerminal UI\r\n"
                "\r\n### Affected platforms\r\n\r\nLinux, macOS")
        self.assertEqual(labels.issue_labels("Slow redraw", text, set()),
                         {"bug", "platform: Linux", "platform: macOS", "area: terminal"})
        self.assertEqual(labels.issue_labels("Windows installer", "### Feature summary\n", set()),
                         {"enhancement", "platform: Windows", "area: packaging"})
        self.assertEqual(labels.issue_labels("[Bug] Regression", "", set()), {"bug"})
        self.assertEqual(labels.issue_labels("New report", "", set()), {"needs-triage"})

    def test_untrusted_form_values(self):
        text = "### CLI component\n\nskip-release\n\n### Affected platforms\n\nLinux, priority: P1"
        self.assertEqual(labels.issue_labels("Report", text, {"bug"}), {"platform: Linux"})

    def test_catalog_includes_form_options(self):
        self.assertTrue(labels.TITLE_HINTS.keys() <= labels.CATALOG.keys())
        self.assertTrue(labels.PATH_HINTS.keys() <= labels.CATALOG.keys())
        forms = Path(__file__).resolve().parents[1] / "ISSUE_TEMPLATE"
        for name in ("bug", "enhancement"):
            form = (forms / f"{name}.yml").read_text()
            self.assertIn(f"labels: [{name}]", form)
            for choice in (*labels.COMPONENTS, *labels.PLATFORMS):
                self.assertIn(f"        - {choice}\n", form)

    def test_respect_existing_classification(self):
        for kind in ("accessibility", "type: tracking", "documentation"):
            self.assertEqual(labels.issue_labels("Report", "### Bug summary", {kind}), set())

    def test_cli_areas(self):
        for path, expected in {
            "cli/engine/omnix_cli/providers/openai.py": {"area: engine", "area: providers"},
            "cli/engine/omnix_cli/cli/commands/reset.py": {"area: engine", "area: commands"},
            "cli/engine/omnix_cli/agents/qa/agent.py": {"area: engine", "area: agents"},
            "cli/engine/tests/test_provider_config.py": {"area: engine", "area: configuration", "area: providers"},
            "cli/terminal/src/main.rs": {"area: terminal"},
            "packaging/install.sh": {"area: packaging"},
            "docs/linux-arm64-qualification.md": {"platform: Linux"},
            ".github/workflows/cli-package-check.yml": {"area: ci", "area: packaging"},
        }.items():
            self.assertEqual(labels.file_labels([{"filename": path}]), expected, path)

    @patch("labels.api")
    def test_sync_missing_only(self, api):
        api.return_value = [{"name": "BUG", "color": "000000"}]
        labels.ensure_labels({"bug", "enhancement"})
        self.assertEqual(api.call_count, 2)
        self.assertEqual(api.call_args.kwargs["method"], "POST")
        self.assertEqual(api.call_args.kwargs["data"]["name"], "enhancement")

    @patch("labels.status")
    @patch("labels.api")
    def test_missing_choice_fails_without_label_mutations(self, api, status):
        api.return_value = {"state": "open", "head": {"sha": "fork-head"}, "body": TEMPLATE}
        with self.assertRaises(SystemExit):
            labels.label_pr(7)
        api.assert_called_once_with("pulls/7")
        self.assertEqual(status.call_args.args[:2], ("fork-head", "failure"))

    @patch("labels.status")
    @patch("labels.api")
    def test_change_selection_preserves_maintainer_labels(self, api, status):
        pr = dict(state="open", head={"sha": "fork-head"}, body=choose("bug"),
                  labels=[{"name": "type: testing"}, {"name": "skip-release"}, {"name": "other"}])
        api.side_effect = [pr, [], [{"name": "bug"}], [], [], [{"name": "bug"}]]
        labels.label_pr(42)
        self.assertEqual(api.call_args_list[3:5], [
            call("issues/42/labels", method="POST", data={"labels": ["bug"]}),
            call("issues/42/labels/type%3A%20testing", method="DELETE"),
        ])
        self.assertEqual(status.call_args.args[:2], ("fork-head", "success"))

    @patch("labels.status")
    @patch("labels.api")
    def test_failed_label_update_never_passes(self, api, status):
        pr = dict(state="open", head={"sha": "head"}, body=choose("bug"), labels=[])
        api.side_effect = [pr, [], [{"name": "bug"}], [], []]
        with self.assertRaises(RuntimeError):
            labels.label_pr(12)
        self.assertEqual(status.call_args.args[:2], ("head", "error"))

    @patch("labels.api")
    def test_catalog_second_run_is_read_only(self, api):
        api.return_value = [{"name": name} for name in labels.CATALOG]
        labels.ensure_labels(labels.CATALOG)
        api.assert_called_once_with("labels?per_page=100", pages=True)

    @patch("labels.api")
    def test_access_denied_stops_creation(self, api):
        denied = labels.subprocess.CalledProcessError(1, "gh", output='{"status":403}')
        api.side_effect = [[], denied]
        with self.assertRaises(labels.subprocess.CalledProcessError):
            labels.ensure_labels(labels.CATALOG)
        self.assertEqual(api.call_count, 2)

    @patch("labels.status")
    @patch("labels.api")
    def test_existing_selection_needs_no_label_writes(self, api, status):
        existing = [{"name": name} for name in ("priority: P1", "breaking-change", "enhancement")]
        pr = dict(state="open", head={"sha": "new-head"}, body=choose("enhancement"), labels=existing)
        api.side_effect = [pr, [], existing]
        labels.label_pr(5)
        self.assertTrue(all(c.kwargs.get("method", "GET") == "GET" for c in api.call_args_list))
        self.assertEqual(status.call_args.args[:2], ("new-head", "success"))
