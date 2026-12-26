"""Label issues and PRs using only trusted definitions and GitHub metadata."""

import json
import os
from pathlib import Path
import re
import subprocess
import time
from urllib.parse import quote

CONTEXT = "PR change type"
TYPES = {
    "bug": ("d73a4a", "Correct unexpected behavior"),
    "enhancement": ("a2eeef", "Add a feature or improve existing behavior"),
    "documentation": ("0075ca", "Improve instructions, examples or reference material"),
    "accessibility": ("7057ff", "Improve accessibility or assistive technology support"),
    "performance": ("0e8a16", "Improve speed or resource usage"),
    "refactor": ("5319e7", "Restructure code while keeping behavior unchanged"),
    "type: testing": ("bfdadc", "Add tests or verify behavior"),
    "maintenance": ("c5def5", "Maintain dependencies, tooling or CI"),
}
COMPONENTS = {
    "Commands": "area: commands",
    "Python engine": "area: engine",
    "Terminal UI": "area: terminal",
    "Providers": "area: providers",
    "Configuration": "area: configuration",
    "Integrations": "area: integrations",
    "Agents": "area: agents",
    "Workspace": "area: workspace",
    "Installation and updates": "area: packaging",
    "CI": "area: ci",
}
PLATFORMS = ("macOS", "Linux", "Windows")
CATALOG = {
    **TYPES,
    "needs-triage": ("fbca04", "Review and classify this issue"),
    "type: tracking": ("d4c5f9", "Coordinate related issues"),
    "question": ("d876e3", "Answer a usage or project question"),
    "good first issue": ("7057ff", "Suitable for a first contribution"),
    "help wanted": ("008672", "Additional help is welcome"),
    **{label: ("1d76db", name) for name, label in COMPONENTS.items()},
    **{f"platform: {name}": ("006b75", f"Affects {name}") for name in PLATFORMS},
    **{f"priority: {level}": (color, description)
       for level, color, description in (("P1", "b60205", "Critical blocker"),
                                         ("P2", "fbca04", "Important improvement"),
                                         ("P3", "c2e0c6", "Lower priority"))},
    **{f"difficulty: {level}": ("d4c5f9", f"Estimated difficulty is {level}")
       for level in ("beginner-friendly", "moderate", "hard")},
}
ISSUE_KINDS = set(TYPES) | {"type: tracking", "question", "invalid", "duplicate", "wontfix"}
TITLE_HINTS = {
    "platform: macOS": r"mac|macos|darwin|macbook",
    "platform: Windows": r"windows|win32|powershell",
    "platform: Linux": r"linux|ubuntu|debian|fedora",
    "area: commands": r"commands?|subcommands?|flags?|arguments?",
    "area: engine": r"python|engine",
    "area: terminal": r"terminal|tui|keybindings?|scrollback",
    "area: providers": r"providers?|openai|anthropic|deepseek|gemini|openrouter",
    "area: configuration": r"config(?:uration)?|settings?|environment variables?",
    "area: integrations": r"integrations?|github issues?|oauth",
    "area: agents": r"agents?|orchestrat(?:or|ion)",
    "area: workspace": r"workspaces?|tasks?|decisions?|sessions?|sign[ -]?in",
    "area: ci": r"ci|github actions",
    "area: packaging": r"install(?:er|ation)?|uninstall|updates?|upgrades?|releases?",
}


def answer(body, heading):
    match = re.search(rf"^### {heading}[ \t]*\r?\n\s*([^\r\n]+)", body, re.MULTILINE)
    return match[1].strip() if match else ""


def issue_labels(title, body, existing):
    result = {label for label, pattern in TITLE_HINTS.items()
              if re.search(rf"\b(?:{pattern})\b", title, re.IGNORECASE)}
    # Only form options can become labels. Ignore arbitrary text and release overrides.
    component = COMPONENTS.get(answer(body, "CLI component"))
    if component:
        result.add(component)
    for name in answer(body, "Affected platforms").split(","):
        if name.strip() in PLATFORMS:
            result.add(f"platform: {name.strip()}")
    if not existing & ISSUE_KINDS:
        if body.lstrip().startswith("### Bug summary") or re.match(r"^\[?bug\b", title, re.I):
            result.add("bug")
        elif body.lstrip().startswith("### Feature summary") or re.match(r"^\[?(?:feature|enhancement)\b", title, re.I):
            result.add("enhancement")
        else:
            result.add("needs-triage")
    return result


def pr_type(body):
    # Only parse the template section. Free text cannot request other labels.
    visible = re.sub(r"<!--.*?-->", "", body, flags=re.DOTALL)
    visible = re.sub(r"(?ms)^[ \t]*(```|~~~).*?^\s*\1[ \t]*\r?$", "", visible)
    sections = re.split(r"(?im)^##[ \t]+change type[ \t]*\r?$", visible)
    if len(sections) != 2:
        return None
    section = re.split(r"(?m)^#{1,6}\s+", sections[1], maxsplit=1)[0]
    checked = re.findall(r"(?im)^\s*[-*] \[x\][ \t]+([^\r\n]+)", section)
    if len(checked) != 1:
        return None
    match = re.fullmatch(r"`([^`]+)`(?:[ \t]+.*)?", checked[0])
    return match[1] if match and match[1] in TYPES else None


PATH_HINTS = {
    "area: ci": r"^\.github/(workflows|scripts)/",
    "area: packaging": r"^packaging/|^\.github/workflows/cli-(package|release)|/test_posix_installer",
    "area: terminal": r"^cli/terminal/|/tui/|/bridge\.py|/test_tui|^docs/terminal-",
    "area: engine": r"^cli/engine/",
    "area: commands": r"/omnix_cli/cli/|/test_\w+_commands?\.py",
    "area: providers": r"/providers/|/test_provider|^docs/providers\.md",
    "area: configuration": r"/(settings|test_settings|test_provider_config)\.py",
    "area: integrations": r"/integrations/|/test_(integration|github_|omnix_)|/github_issues",
    "area: agents": r"/(agents|orchestrator)/|/test_\w+_(agent|orchestrator)\.py",
    "area: workspace": r"/(memory|integrations)/|/test_(workspace|omnix_|memory)|^docs/reset-workspace",
    "platform: Windows": r"\.ps1$|(?:^|[/_.-])(windows|win32)(?:[/_.-]|$)",
    "platform: macOS": r"(?:^|[/_.-])(macos|darwin)(?:[/_.-]|$)",
    "platform: Linux": r"(?:^|[/_.-])linux(?:[/_.-]|$)",
}


def file_labels(files):
    return {label for item in files for label, pattern in PATH_HINTS.items()
            if re.search(pattern, item["filename"], re.IGNORECASE)}


def api(path, *, method="GET", data=None, pages=False):
    args = ["gh", "api", "--method", method, f"repos/{os.environ['GITHUB_REPOSITORY']}/{path}"]
    if pages:
        args.extend(["--paginate", "--slurp"])
    if data is not None:
        args.extend(["--input", "-"])
    raw = subprocess.check_output(args, text=True, input=json.dumps(data) if data is not None else None)
    result = json.loads(raw) if raw.strip() else None
    return [item for page in result for item in page] if pages else result


def names(labels):
    return {label["name"].lower() for label in labels}


def ensure_labels(wanted):
    existing = names(api("labels?per_page=100", pages=True))
    missing = sorted(name for name in wanted if name.lower() not in existing)
    for index, name in enumerate(missing):
        if index:
            time.sleep(1)  # Pace first-time catalog creation.
        color, description = CATALOG[name]
        try:
            api("labels", method="POST", data=dict(name=name, color=color, description=description))
        except subprocess.CalledProcessError as error:
            # Ignore only a concurrent creation. Never retry a rate limit or access denial.
            try:
                details = json.loads(error.output or "{}")
            except ValueError:
                raise error
            if not any(isinstance(item, dict) and item.get("code") == "already_exists"
                       for item in details.get("errors", [])):
                raise


def apply(number, current, wanted, obsolete):
    missing = {name for name in wanted if name.lower() not in current}
    if missing:
        ensure_labels(missing)
        api(f"issues/{number}/labels", method="POST", data={"labels": sorted(missing)})
    for name in sorted(current & obsolete):
        api(f"issues/{number}/labels/{quote(name, safe='')}", method="DELETE")


def status(sha, state, description):
    url = f"{os.environ['GITHUB_SERVER_URL']}/{os.environ['GITHUB_REPOSITORY']}/actions/runs/{os.environ['GITHUB_RUN_ID']}"
    api(f"statuses/{sha}", method="POST", data=dict(
        context=CONTEXT, state=state, description=description, target_url=url))


def label_pr(number):
    pr = api(f"pulls/{number}")
    if pr["state"] != "open":
        return
    sha = pr["head"]["sha"]
    status(sha, "pending", "Checking the Change type section")
    try:
        selected = pr_type(pr["body"] or "")
        if not selected:
            message = "Edit the PR description and check exactly one option under Change type."
            status(sha, "failure", message)
            raise SystemExit("::error::" + message)
        files = api(f"pulls/{number}/files?per_page=100", pages=True)
        current = names(pr["labels"])
        apply(number, current, file_labels(files) | {selected}, set(TYPES) - {selected})
        actual = names(api(f"issues/{number}/labels?per_page=100", pages=True))
        if actual & set(TYPES) != {selected}:
            raise RuntimeError("Could not confirm the selected label")
    except subprocess.CalledProcessError:
        # Leave the gate pending instead of making another request after an API failure.
        raise
    except Exception:
        status(sha, "error", "Could not verify labels. Check workflow permissions and retry.")
        raise
    status(sha, "success", f"Change type is {selected}")


def main():
    event = os.environ["GITHUB_EVENT_NAME"]
    payload = json.loads(Path(os.environ["GITHUB_EVENT_PATH"]).read_text())
    if event in {"push", "workflow_dispatch"}:
        ensure_labels(CATALOG)
    elif event == "issues":
        number = int(payload["issue"]["number"])
        issue = api(f"issues/{number}")
        current = names(issue["labels"])
        wanted = issue_labels(issue["title"], issue["body"] or "", current)
        apply(number, current, wanted, {"needs-triage"} - wanted)
    elif event == "pull_request_target":
        label_pr(int(payload["number"]))


if __name__ == "__main__":
    main()
