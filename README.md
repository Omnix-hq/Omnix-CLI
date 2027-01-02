<div align="center">
  <img src="docs/assets/omnix-logo.png" width="200" height="100" alt="Omnix" />

# Omnix CLI

**Discuss a change, run a project locally, or turn a goal into a plan and reviewable code.**

[![Latest release](https://img.shields.io/github/v/release/Omnix-hq/Omnix-CLI)](https://github.com/Omnix-hq/Omnix-CLI/releases/latest) [![CLI checks](https://github.com/Omnix-hq/Omnix-CLI/actions/workflows/cli-checks.yml/badge.svg?branch=main)](https://github.com/Omnix-hq/Omnix-CLI/actions/workflows/cli-checks.yml) [![MIT license](https://img.shields.io/badge/license-MIT-blue)](LICENSE)

[Install](#install) · [First preview](#start-a-workspace) · [Model setup](#set-up-a-provider) · [Build](#how-omnix-handles-work) · [Commands](#command-guide) · [Help](#troubleshooting) · [Website](https://omnix-cli.site)

<img src="docs/assets/omnix-welcome.png" width="760" alt="The native Omnix terminal in a new workspace, ready for a message or slash command" />

</div>

Omnix keeps a local record of your project, decisions and conversations. Your configured
model uses that context to interpret follow-ups. You can also use the same commands
from a shell, a script or the interactive terminal.

## Install

| Platform | What to use |
| --- | --- |
| macOS on Apple silicon | Native installer below |
| Linux x86-64, Ubuntu 22.04 baseline | Native installer below |
| Windows | [Build from source](#build-from-source) with Rust and Python |

Install **Python 3.12+**, `curl` and either `shasum` or `sha256sum`. In Bash or Zsh,
download the [installer](packaging/install.sh), inspect it, then run it.

```sh
curl -fL https://github.com/Omnix-hq/Omnix-CLI/releases/latest/download/install.sh -o omnix-install.sh
sh omnix-install.sh
export PATH="$HOME/.local/bin:$PATH"
omnix --version
```

The installer checks the platform archive's checksum and installs dependencies
in an isolated environment. Run it again to upgrade. Your project data stays
in each workspace. See [package verification and removal](packaging/README.md)
for manual downloads, Python distributions and uninstall instructions.
The Mac archive keeps the `macos-aarch64` filename and includes a
[universal launcher](packaging/README.md#verifying-the-mac-launcher) for testing
the same executable on both Mac architectures.

## Start a workspace

**Try this without an API key.** The following creates a disposable Calculator
project and starts a real HTTP server. Run the block together so the sample page
is only written inside the new directory.

```sh
demo="$(mktemp -d)" &&
  cd "$demo" &&
  omnix init --project-name Calculator &&
  printf '%s\n' '<h1>Calculator</h1><p>Omnix is serving this page.</p>' > index.html &&
  omnix chat --start-preview
```

Open the printed `http://127.0.0.1:…/` URL. You should see **Calculator**.
Edit `index.html`, refresh your browser, then check the URL and stop the server.

```sh
omnix chat --preview-status
omnix chat --stop-preview
omnix
```

![Omnix starting a local site and returning the same address when asked for its status](docs/assets/omnix-preview.png)

### Find your way around

In `omnix`, type `/` to browse commands. Select with the arrow keys, press
Tab or Enter to insert a command, then Enter to run it. Use `/context` to
check which project you're in. Type `/exit` to return to your shell.

| Discover commands | Inspect project context |
| --- | --- |
| [![The slash menu with keyboard hints](docs/assets/omnix-commands.png)](docs/assets/omnix-commands.png) | [![The context panel showing workspace, agent and memory counts](docs/assets/omnix-context.png)](docs/assets/omnix-context.png) |

<details>
<summary>Initialize a real project or reopen an existing one</summary>

Run `omnix init` once in the project root, or open `omnix` there and run
`/init --project-name Calculator`. Omnix writes its records under `.project/`.
Keep these records private. They can include conversations and generated code.

![The terminal confirming where init saved project state](docs/assets/omnix-init.png)

From a parent folder, put `--workspace` after the subcommand or directly
after `omnix` to open the UI.

```sh
omnix blueprint --workspace "my app"
omnix memory --workspace "my app"
omnix --workspace "my app"
```

Reopening a project does not require another initialization.
[Back up your work before using `init --force`](docs/reset-workspace.md).

</details>

### Preview a project

Use `omnix chat --start-preview` in the project root. The same options work
with `/chat` in the terminal. Previews continue after you exit.

| Project | What Omnix looks for |
| --- | --- |
| Running server | A matching preview, or a supported loopback dev server running as your user in this directory |
| Vite, Next.js or Astro | A simple `dev` script (or `start` if `dev` is absent) such as `vite`, `next dev` or `astro dev`, with Node.js and project dependencies installed |
| Static website | The first `index.html` in `dist/`, `build/` or the project root. The static server skips hidden paths and symlinks |

Use trusted projects. Framework servers run local project code. Omnix launches
the installed entry point directly and binds new previews to `127.0.0.1`.
Static previews use that address directly and start without a hostname lookup.
For a custom script, start it yourself.

```sh
omnix chat --start-preview --port 4100
omnix chat --preview-status
omnix chat --stop-preview --port 4100
```

Choose a port from 1024 to 65535 or omit it for automatic selection.
**Stopping without a port stops every matching server in this workspace.**
This can include Vite, Next.js, Astro and Python `http.server` processes
started outside Omnix. Inspect status first to select just one.

## Set up a provider

In an initialized workspace, set `OPENAI_API_KEY` in your environment or
a private `.env` file in the directory where you launch Omnix. Keep keys
out of Git. Replace `YOUR_MODEL_ID` with a model your account can use.

```sh
omnix config --set "master=openai:YOUR_MODEL_ID"
omnix models
omnix ping master
omnix chat "How could we add a history panel to this calculator?"
```

`config` and `models` work locally. `ping` and model-backed chat contact your
provider and may incur charges. Master receives your message, recent conversation,
goals, decisions, known issues and a blueprint summary. Without a Master model,
chat saves your message and explains setup.

OpenAI is the live adapter in this release. The four other registered provider
names are placeholders. See the [provider guide](docs/providers.md) for
credentials, model assignments and troubleshooting. An Omnix account is optional.

### Talk to Master

Type naturally in `omnix`. The model decides what the latest request means
in context. Words such as “build” and “create” have no special meaning in chat.

| What you say | What to expect |
| --- | --- |
| “My build is failing. Where should I look?” | Discuss the failure. |
| “Show me a design for history. Don't implement it yet.” | Explain the design and wait. |
| “Let's go ahead with that approach.” | Resolve the earlier proposal and start a build if all roles are ready. |
| “Let's run a localhost.” | Start or reuse a preview and show the address. |
| “Which port is it on?” | Check the workspace's previews. |
| “Kill all the localhost.” | Stop matching previews in this workspace. |

Before starting a build or changing running servers, Master makes a second
model request to check intent. If the answers disagree it asks for clarification.
Models can still misunderstand. Use explicit commands for scripts.
Use `//` to start a message with a literal slash. In a shell, pass a leading dash
after `--`, for example `omnix chat -- "--help is confusing. Explain it."`.

## How Omnix handles work

A full build uses ten roles. For a first run you can assign one model to all
of them. Replace `YOUR_MODEL_ID` before running this example. It updates existing
assignments in the current workspace. Each phase can make multiple paid requests.

```sh
model="openai:YOUR_MODEL_ID"
omnix config --set "master=$model" --set "architect=$model" --set "planner=$model" \
  --set "frontend=$model" --set "backend=$model" --set "database=$model" \
  --set "routing=$model" --set "integration=$model" --set "qa=$model" --set "repair=$model"
omnix build "Add a keyboard-accessible history panel to the calculator"
omnix build-status
omnix artifacts
```

```mermaid
flowchart LR
    Goal --> Blueprint --> Plan --> Workers --> Integration --> QA
    QA -->|Gaps and retries left| Repair --> QA
    QA -->|Complete or limit reached| Report
```

Independent tasks can run in parallel. Omnix saves generated artifacts and a
model-assisted quality report. Review the code with `omnix artifact ARTIFACT_ID`,
apply the changes you want and run your project's tests. A successful quality
report does not mean the application has been installed, tested or deployed.

## Command guide

| Task | Commands |
| --- | --- |
| Start and configure a workspace | `omnix init`, `omnix config`, `omnix models`, `omnix ping ROLE` |
| Discuss or inspect project context | `omnix chat "message"`, `omnix memory`, `omnix goals`, `omnix decisions` |
| Create and inspect architecture | `omnix architect`, `omnix blueprint` |
| Plan and run engineering tasks | `omnix plan`, `omnix tasks [--json]`, `omnix execute TASK_ID`, `omnix execute-all`, `omnix execution` |
| Integrate and inspect outputs | `omnix integrate`, `omnix integration`, `omnix artifacts`, [`omnix artifacts --json`](docs/artifact-json.md), `omnix artifact ARTIFACT_ID` |
| Check quality and repair issues | `omnix qa`, `omnix quality`, `omnix repair`, `omnix repairs` |
| Run the complete pipeline | `omnix build "goal"`, `omnix build-status`, `omnix builds` |
| Use a linked Omnix workspace | `omnix login`, `omnix link`, `omnix status`, `omnix issues list`, `omnix sessions history` |
| Manage a terminal conversation | `/new`, `/resume`, `/context`, `/changes`, `/exit` |

Copy a task ID from `omnix tasks` to run it with `omnix execute TASK_ID`.
Run `omnix COMMAND --help` for flags and examples. The
[terminal reference](cli/engine/docs/TUI.md) covers shortcuts and the
[Omnix integration contract](cli/engine/docs/omnix-integration-v1.md) covers linked
workspaces, GitHub issues, and publishing tasks and decisions.
Scripts can use `omnix tasks --json` and check `web_tasks_status` for
`fetched`, `skipped`, or `failed`.

## GitHub issues in a linked workspace

Run `omnix login` and `omnix link`, then have a workspace manager connect GitHub in Omnix. Replace the placeholders below with your repository and Omnix record IDs.

```sh
omnix issues sync OWNER/REPOSITORY
omnix issues list --repository OWNER/REPOSITORY
omnix issues link ISSUE_ID --type task --target-id TASK_ID
```

Use the synced issue ID from the list. Sync and link require `workspace:write`. See the [integration guide](cli/engine/docs/omnix-integration-v1.md) for device access and linking.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| Shell cannot find `omnix` | Add `$HOME/.local/bin` to PATH in your shell profile and reopen the terminal. |
| Chat records a message without acting | Inspect `omnix models`, configure Master and run `omnix ping master`. |
| A preview cannot start | Check the workspace path, installed dependencies and `package.json`, or supply an existing static site. Try omitting `--port`. |
| A server is missing from status | Check the directory, user, process and bind address. Manage unsupported or network-facing servers with their own tools. |
| A script needs to stop on errors | Pipe commands to `omnix tui --plain --fail-on-error` and check the exit status. |

If `omnix tasks` or `omnix decisions` reports malformed local records, the
error names `.project/cli_records.json` and leaves it unchanged for recovery.
If `omnix build` or `omnix builds` reports a history error, check the permissions
on `.project/build/build_history.json` or restore a valid copy before retrying.
Per-run reports remain under `.project/build/build_runs/`.

## Part of the Omnix ecosystem

Omnix CLI runs AI-assisted engineering workflows locally. Link it to the [hosted Omnix workspace](https://www.omni-x.co.in/) to publish selected tasks and decisions. You can also launch it from [Omnix App](https://github.com/bibek200620/Omnix-App) in a paired [Omux](https://omux.site) terminal on your Mac. [Explore the Omnix ecosystem](https://www.omni-x.co.in/ecosystem).

## Repository and support

The CLI has one command, `omnix`. For contributions, choose the area that owns the behavior.

| Path | Contents |
| --- | --- |
| [cli/engine](cli/engine/) | Python engine, provider adapters, bridge, project state, and tests |
| [cli/terminal](cli/terminal/) | Native Rust terminal UI and unified launcher |
| [packaging/](packaging/) | Platform archives, installer, and install verification |

### Release drafts

After an eligible pull request merges into `main` and passes CI, GitHub Actions
prepares a versioned draft with release notes, Linux and macOS packages, Python
distributions, the installer, and checksums. A maintainer reviews and publishes
the draft. Until then, the installer continues to use the latest public release.
See the [release checklist](CONTRIBUTING.md#maintainer-release-checklist).

### Build from source

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and
[stable Rust](https://www.rust-lang.org/tools/install). From a shell, run

```sh
git clone https://github.com/Omnix-hq/Omnix-CLI.git
cd Omnix-CLI
uv sync --project cli/engine --frozen
cargo build --locked --release --manifest-path cli/terminal/Cargo.toml
./cli/terminal/target/release/omnix --version
```

On Windows the executable is `cli/terminal/target/release/omnix.exe`.
[Reproduce the screenshots](docs/assets/README.md) from a native build.

Read the [architecture notes](docs/architecture.md) and
[contribution guide](CONTRIBUTING.md). Choose one [change type](CONTRIBUTING.md#label-issues-and-pull-requests)
in the PR template. Contributor pull requests to `main` require maintainer approval. Thank you to the
[contributors](https://github.com/Omnix-hq/Omnix-CLI/blob/contributor-credits/CONTRIBUTORS.md)
who have helped improve Omnix CLI. Report problems in
[GitHub Issues](https://github.com/Omnix-hq/Omnix-CLI/issues) or follow the
[security policy](SECURITY.md) for private reports. The project uses the
[MIT license](LICENSE).

[macOS engine checks](CONTRIBUTING.md#macos-engine-checks) run on Intel by default.
Maintainers can select Apple silicon for a manual run.

See [Engineering health](docs/engineering-health.md) for automated PR reviews, weekly reports and terminal screenshot checks.
