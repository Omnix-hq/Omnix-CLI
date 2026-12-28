# Contributing to Omnix

Review the [Code of Conduct](CODE_OF_CONDUCT.md) and use the
[issue tracker](https://github.com/Omnix-hq/Omnix-CLI/issues) for bugs and ideas.
For vulnerabilities, follow the [security policy](SECURITY.md).

## Find your area

- Change commands, providers, project state, or orchestration in [the Python engine](cli/engine/).
- Change the terminal layout, keyboard shortcuts, or native launcher in [the Rust terminal](cli/terminal/).
- Change installs, upgrades, or release bundles in [packaging](packaging/).
- Update the README and [docs](docs/) when user-facing behavior changes.

The website lives in the separate `omnix_extra_pages` checkout.

## Set up a checkout

Install Python 3.12+, [uv](https://docs.astral.sh/uv/getting-started/installation/),
and [Rust](https://www.rust-lang.org/tools/install). Fork the repository, clone
your fork, and create a branch from current `main`.

```sh
uv sync --project cli/engine --frozen --extra dev
(cd cli/engine && uv run --frozen ruff check omnix_cli tests)
(cd cli/engine && uv run --frozen mypy omnix_cli)
(cd cli/engine && uv run --frozen pytest -q)
cargo fmt --manifest-path cli/terminal/Cargo.toml --check
cargo test --locked --manifest-path cli/terminal/Cargo.toml
```

The test suite uses fake providers and temporary workspaces. Add focused coverage
for behavior changes. For terminal changes, include the terminal, platform, size,
and screenshots or a transcript when relevant. For installer or packaging
changes, use the [packaging guide](packaging/README.md).

### macOS engine checks

**CLI checks** runs Python 3.12 and 3.14 on Intel macOS for pull requests
and pushes to `main`. This avoids the Apple silicon queue when capacity is
limited. The installer fixtures simulate Apple silicon for archive selection
and verify that public installs on Intel are rejected.

For a native check, wait for the automatic run on that branch to finish.
Open **Actions → CLI checks → Run workflow**, select the branch, and enable
**Run the macOS engine tests on Apple silicon**. Confirm
both macOS jobs passed for the intended commit. A cancelled job gives no
test result. Verify the [draft launcher on Apple silicon](packaging/README.md#verifying-the-mac-launcher)
before publishing.

## Your first PR and your next one

For a first contribution, choose one small issue, read the related code or documentation, and keep the change focused. A short proposal in the issue is useful when the intended behaviour is unclear. After your first PR, use the review to understand the project's conventions, then pick a narrowly scoped follow-up rather than combining unrelated changes.

### Run one focused test

For an engine change, run one relevant test before the full suite. For example:

```sh
(cd cli/engine && uv run --frozen pytest -q tests/test_provider_config.py)
```

For a terminal change, select a Rust test by name:

```sh
cargo test --locked --manifest-path cli/terminal/Cargo.toml <test_filter>
```

Use the filter that matches the test you changed. Then run the full validation commands above before requesting review.

### Validate documentation changes

For documentation-only PRs, check whitespace and links before opening the PR:

```sh
git diff --check

test -e docs/reset-workspace.md
```

Also inspect every relative Markdown link from the file that contains it, and copy each changed command into a scratch checkout or shell to confirm it works. Replace the example path above with the page your documentation links to.

### Pick a follow-up issue

Start with the project overviews in [#1](https://github.com/Omnix-hq/Omnix-CLI/issues/1) and [#25](https://github.com/Omnix-hq/Omnix-CLI/issues/25). If you want a terminal-focused task, review [#63](https://github.com/Omnix-hq/Omnix-CLI/issues/63) and its related [#62](https://github.com/Omnix-hq/Omnix-CLI/issues/62). For workspace-path work, read [#67](https://github.com/Omnix-hq/Omnix-CLI/issues/67) alongside [#66](https://github.com/Omnix-hq/Omnix-CLI/issues/66) so the related behaviour stays consistent.

After your first PR, ask for a focused review of the next issue's proposed approach if you are unsure how it fits the existing design.
On Linux and macOS, build the native executable to run the pseudo-terminal
tests for command insertion, execution, cancellation, and recovery:

```sh
cargo build --locked --release --manifest-path cli/terminal/Cargo.toml
(cd cli/engine && OMNIX_NATIVE_BINARY=../terminal/target/release/omnix \
  uv run --frozen pytest -q tests/test_tui_terminal.py -k native)
```

The tests use the development Python environment by default. Set
`OMNIX_PYTHON` to the Python executable of a separately installed engine to
exercise that environment, as the CLI package checks do.

## Label issues and pull requests

Bug and feature forms set the issue type. Select the CLI component and affected platforms if known. The workflow also recognizes titles such as “Windows terminal freezes” and marks unclassified reports with `needs-triage`. Maintainers assign priority and difficulty.

In the [PR template](.github/pull_request_template.md), check exactly one box under **Change type**. Choose the main purpose. Use `bug` for a fix with a regression test and `type: testing` for tests alone. Contributors from forks can make this choice without label permissions. If the check fails, restore the section and edit the selection in the description. No new commit is required.

The workflow replaces the previous managed type, adds area and platform hints from filenames, and preserves unrelated labels. Hints are additive so maintainers can refine them. The workflow reads PR metadata without executing code from the contributor branch.

Maintainers can run **Actions → Issue and PR labels → Run workflow** on `main` to create missing labels without changing existing colors or descriptions. After the first PR run, require the **PR change type** status from GitHub Actions in the `main` ruleset to block merges with missing or ambiguous choices. Keep the existing approval requirement.

## Open a pull request

Keep each PR focused, link the issue, summarize user-facing changes, and record
the checks you ran. Describe any effect on stored workspace data, provider calls,
or credentials. Push to your topic branch and open the PR against `main`.
GitHub automatically requests a review from the maintainer when the PR is ready
for review. Contributor PRs require one approving review before merge. Address
review feedback and check the results of any GitHub Actions runs on your PR.

The CLI package workflow exercises the native terminal on Linux and macOS on
pull requests, including command execution and recovery after Ctrl+C. Failed
terminal tests show recent screen snapshots in the pytest output. Full package
smoke tests run on Linux for pull requests and on both platforms for matching
updates to `main` and manual runs. The release workflow verifies both native
packages before upload.

## Contributor credits

The [contributor credits](https://github.com/Omnix-hq/Omnix-CLI/blob/contributor-credits/CONTRIBUTORS.md)
thank contributors for their first and later merged PRs and show each person's
total. The workflow recounts PRs merged into `main`, excluding the designated
maintainer accounts, bots, and earlier automated credit updates.

When `main` updates, GitHub Actions publishes the list to the `contributor-credits`
branch using its built-in `GITHUB_TOKEN`. To refresh it manually, run **Update
contributor credits** from the repository's **Actions** tab with `main` selected.

## Maintainer release checklist

Before merging, check the PR labels. The first matching rule applies.

| Label | Result |
| --- | --- |
| `skip-release` | Skip this draft |
| `breaking-change` | Increase the major version |
| `feature` or `enhancement` | Increase the minor version |
| Anything else | Increase the patch version |

1. Merge a reviewed PR into `main`. Changes to `cli/engine/`, `cli/terminal/`,
   `packaging/`, `LICENSE` or `.github/workflows/cli-*.yml` trigger **CLI checks**.
   Direct pushes, documentation-only changes and commits already covered by a
   stable tag or versioned draft do not create another draft.
2. Wait for the engine, Windows launcher and package checks. The workflow selects
   the next version above the highest stable source, tag or release version,
   including drafts. It updates the Python and Rust versions and lockfiles in
   build checkouts only. The generated notes and assets go into a draft targeting
   the tested merge commit.
3. Review the target commit, version, notes, checksums and attestations. Run the
   [Mac verification](packaging/README.md#verifying-the-mac-launcher) on Apple
   silicon with the downloaded draft. Publish it manually when ready.

If a build fails, inspect existing drafts and tags before retrying the full
**CLI checks** run. A changed release plan stops attachment. Check for incomplete
asset uploads before retrying. Existing assets are never overwritten automatically.

The manual **CLI release artifacts** workflow still accepts an existing draft
targeting the exact current `main` SHA with a tag matching the checked-in
version. For an automatic draft, retry the original **CLI checks** run if no
draft was created. For a partially uploaded draft, reconcile the missing files
against that run's verified `cli-release-bundle` before publication.

See the [architecture](docs/architecture.md), [packaging guide](packaging/README.md),
and [GitHub release documentation](https://docs.github.com/en/repositories/releasing-projects-on-github/managing-releases-in-a-repository).
