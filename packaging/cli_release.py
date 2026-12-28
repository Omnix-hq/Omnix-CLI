"""Plan CLI drafts from merged PRs and stamp disposable build checkouts."""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
from pathlib import Path

from check_cli_version_parity import read_cli_versions

ROOT = Path(__file__).resolve().parents[1]
REPOSITORY = "Omnix-hq/Omnix-CLI"
STABLE = re.compile(r"v(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}")


def version(tag: str) -> tuple[int, ...]:
    if not STABLE.fullmatch(tag):
        raise ValueError(f"Expected a stable CLI tag, got {tag!r}")
    return tuple(map(int, tag[1:].split(".")))


def source_tag(root: Path) -> str:
    engine, terminal = read_cli_versions(root)
    if engine != terminal:
        raise ValueError("Engine and terminal versions differ")
    return f"v{engine}"


def stamp(root: Path, tag: str) -> None:
    """Change only the CLI's own version entries, never dependency versions."""
    source = source_tag(root)
    if version(tag) < version(source):
        raise ValueError("Cannot stamp a version below the source version")
    entries = {
        "cli/engine/pyproject.toml": '[project]\nname = "omnix-cli"\nversion',
        "cli/engine/omnix_cli/__init__.py": "__version__",
        "cli/engine/uv.lock": '[[package]]\nname = "omnix-cli"\nversion',
        "cli/terminal/Cargo.toml": '[package]\nname = "omnix-tui"\nversion',
        "cli/terminal/Cargo.lock": '[[package]]\nname = "omnix-tui"\nversion',
    }
    updates = {}
    for relative, prefix in entries.items():
        path = root / relative
        text = path.read_text(encoding="utf-8")
        old = f'{prefix} = "{source[1:]}"'
        if text.count(old) != 1:
            raise ValueError(f"Missing or inconsistent CLI version in {relative}")
        updates[path] = text.replace(old, f'{prefix} = "{tag[1:]}"')
    for path, text in updates.items():
        path.write_text(text, encoding="utf-8", newline="\n")


def next_tag(source: str, reserved: list[str], labels: set[str]) -> str:
    highest = max(
        [version(source)] + [version(t) for t in reserved if STABLE.fullmatch(t)]
    )
    major, minor, patch = highest
    if "breaking-change" in labels:
        return f"v{major + 1}.0.0"
    if labels & {"feature", "enhancement"}:
        return f"v{major}.{minor + 1}.0"
    return f"v{major}.{minor}.{patch + 1}"


def output(*args: str) -> str:
    return subprocess.check_output(args, text=True, cwd=ROOT).strip()


def api(path: str) -> list[dict]:
    pages = json.loads(
        output("gh", "api", "--paginate", "--slurp", f"repos/{REPOSITORY}/{path}")
    )
    return [item for page in pages for item in page]


def plan(sha: str) -> str | None:
    if (
        os.environ["GITHUB_REPOSITORY"] != REPOSITORY
        or os.environ["GITHUB_REF"] != "refs/heads/main"
        or os.environ["GITHUB_EVENT_NAME"] != "push"
        or output("git", "rev-parse", "HEAD") != sha
    ):
        raise ValueError("Expected the exact main push checkout")
    pr = next(
        (
            p
            for p in api(f"commits/{sha}/pulls")
            if p["merged_at"]
            and p["base"]["ref"] == "main"
            and p["merge_commit_sha"] == sha
        ),
        None,
    )
    if pr is None:
        print("No merged pull request for this commit.")
        return None
    labels = {label["name"].lower() for label in pr["labels"]}
    if "skip-release" in labels:
        print("Release skipped by label.")
        return None
    files = api(f"pulls/{pr['number']}/files?per_page=100")
    if not files:
        raise ValueError("Could not determine changed files")
    paths = [f[k] for f in files for k in ("filename", "previous_filename") if k in f]
    if all(p.startswith("docs/") or p.lower().endswith((".md", ".rst")) for p in paths):
        print("Documentation only.")
        return None

    containing = output("git", "tag", "--contains", sha, "--list", "v*").splitlines()
    if any(STABLE.fullmatch(t) for t in containing):
        print("Already covered by a stable tag.")
        return None
    releases = api("releases?per_page=100")
    for release in releases:
        if release["draft"] and STABLE.fullmatch(release["tag_name"]):
            target = release["target_commitish"]
            if target == sha or (
                re.fullmatch("[a-f0-9]{40}", target)
                and output("git", "merge-base", sha, target) == sha
            ):
                print("Already covered by a release draft.")
                return None
    tags = output("git", "tag", "--list", "v*").splitlines()
    tag = next_tag(source_tag(ROOT), tags + [r["tag_name"] for r in releases], labels)
    print(f"PR #{pr['number']} at {sha} -> {tag}")
    return tag


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("command", choices=["plan", "stamp", "rehearse", "recheck"])
    args = parser.parse_args()
    if args.command == "stamp":
        stamp(ROOT, os.environ["RELEASE_TAG"])
        return
    if args.command == "rehearse":
        tag = next_tag(source_tag(ROOT), [], set())
    else:
        tag = plan(os.environ["GITHUB_SHA"])
    if args.command == "recheck":
        if tag != os.environ["RELEASE_TAG"]:
            raise ValueError(
                "Release plan changed. Review existing tags and drafts before retrying."
            )
    elif tag:
        with open(os.environ["GITHUB_OUTPUT"], "a", encoding="utf-8") as stream:
            print(f"tag={tag}", file=stream)


if __name__ == "__main__":
    main()
