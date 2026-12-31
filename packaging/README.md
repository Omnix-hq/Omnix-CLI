# Omnix CLI packaging

The release workflow builds a Rust `omnix` frontend and a Python engine wheel into
one archive for each supported target. Downloads are attached to the
[GitHub release](https://github.com/Omnix-hq/Omnix-CLI/releases).

## Supported release targets

| Target | Frontend | Engine runtime |
| --- | --- | --- |
| macOS arm64 | Rust release binary | Python 3.12+ in an isolated venv |
| Linux x86_64 (Ubuntu 22.04 baseline) | Rust release binary | Python 3.12+ in an isolated venv |

Intel macOS, Linux arm64, and Windows are not release targets yet. Add a target only
after its clean-machine CI and terminal-interaction checks pass.

### Verifying the Mac launcher

Run `sh packaging/build-launcher.sh` from the checkout root on macOS with
rustup, stable Rust and Xcode command line tools. The script builds and checks
both slices of one ad-hoc signed universal executable. The public archive keeps
its existing name, `omnix-macos-aarch64.tar.gz`. Intel CI runs native terminal
and install checks using local `file://` fixtures. Public installs still target
Apple silicon. Before publishing, download the draft archive and verify the
installed launcher and native terminal tests on Apple silicon as well.

## Install and upgrade

The installer selects the matching release archive, verifies its SHA-256 checksum,
creates an isolated Python virtual environment, installs the engine wheel with the
dependency versions and hashes exported from `cli/engine/uv.lock`, and puts a small
`omnix` launcher in `~/.local/bin`. Python 3.12 or newer, `curl`, and a SHA-256 utility
must be available. Add `~/.local/bin` to `PATH` if the installer reports it is missing.

Install or upgrade with:

```sh
curl -fL https://github.com/Omnix-hq/Omnix-CLI/releases/latest/download/install.sh -o omnix-install.sh
sh omnix-install.sh
```

Running the same command again upgrades the application runtime in place. The CLI
keeps project state in each workspace's `.project/` directory and credentials in the
operating system keyring; installation does not modify either.

### Install a Windows x64 test package

Run `packaging/install.ps1` from Windows PowerShell 5.1 or PowerShell 7 as a
regular user. The installer needs Python 3.12 or newer and a release directory
containing `omnix-windows-x86_64.zip` and its `SHA256SUMS`. For local test assets,
run these commands from the repository root.

```powershell
$assets = (Resolve-Path -LiteralPath '.\test-assets').Path
.\packaging\install.ps1 -ReleaseBaseUrl ([uri]$assets).AbsoluteUri
```

`-ReleaseBaseUrl` also accepts a tagged GitHub release URL. Without it, the script
uses the latest release. Windows release attachment is tracked in
[#36](https://github.com/Omnix-hq/Omnix-CLI/issues/36).

The installer checks the ZIP digest before extraction, then installs the locked
dependencies and engine wheel in an isolated environment under
`%LOCALAPPDATA%\Omnix CLI`. Open a new PowerShell session and run
`omnix --version` to check the user PATH entry. Use `-InstallRoot` to choose
another directory or `-Python` to select a specific Python executable.

## Uninstall

After installation, remove the CLI runtime and launcher with:

```sh
sh "${XDG_DATA_HOME:-$HOME/.local/share}/omnix/uninstall.sh"
```

Uninstall removes the app runtime only. It leaves project folders, `.project/` data,
and account credentials unchanged.

## Release verification

Download the archive and `SHA256SUMS` from the same published release. These
commands use `gh release view` to resolve one release tag, then download both
files from that tag so a new release published between requests cannot mix the
archive and checksum list.

Sign in with `gh auth login` before looking up the tag or checking the build
attestation with GitHub CLI. To verify the checksum for a known public release
without signing in, replace the `tag=$(gh release view ...)` line with the
release tag, such as `tag=v0.2.0 && \`.

For a Mac with Apple silicon, run this in a shell with `gh`, `curl`, and
`shasum` installed:

```sh
repo=Omnix-hq/Omnix-CLI && \
tag=$(gh release view --repo "$repo" --json tagName --jq .tagName) && \
release="https://github.com/$repo/releases/download/$tag" && \
archive=omnix-macos-aarch64.tar.gz && \
curl -fLO "$release/$archive" && \
curl -fLO "$release/SHA256SUMS" && \
awk -v archive="$archive" '$2 == archive { print }' SHA256SUMS > "$archive.checksum" && \
test -s "$archive.checksum" && \
shasum -a 256 -c "$archive.checksum"
```

For Linux x86_64, use `sha256sum` instead:

```sh
repo=Omnix-hq/Omnix-CLI && \
tag=$(gh release view --repo "$repo" --json tagName --jq .tagName) && \
release="https://github.com/$repo/releases/download/$tag" && \
archive=omnix-linux-x86_64.tar.gz && \
curl -fLO "$release/$archive" && \
curl -fLO "$release/SHA256SUMS" && \
awk -v archive="$archive" '$2 == archive { print }' SHA256SUMS > "$archive.checksum" && \
test -s "$archive.checksum" && \
sha256sum -c "$archive.checksum"
```

On success, the checksum utility prints `<archive>: OK` and exits with status
zero. A changed or corrupted archive prints `FAILED` and returns a nonzero
status; stop and download both files again from the same release tag. A matching
checksum confirms the archive matches the checksum file. It does not identify
who built the archive or prove its source.

For provenance, verify the archive's GitHub build attestation when that release
has one (the release workflow publishes attestations for its archive assets):

```sh
gh attestation verify "$archive" --repo "$repo"
```

Attestation verification checks the build provenance against the repository;
it complements the checksum check and answers a different question.

Maintainers can follow the [release checklist](../CONTRIBUTING.md#maintainer-release-checklist).
For eligible merges, **CLI checks** calls **CLI release artifacts** after the
required checks pass. The release workflow packages the exact archives exercised
by the install and upgrade tests, assembles both Python distributions and the
installer, and verifies the checksums before creating a draft.

Pushing changes to `cli-release-artifacts.yml`, `packaging/cli_release.py` or
`packaging/test_cli_release.py` on a non-main branch in this repository runs a
read-only rehearsal with a sample patch version. Inspect the `cli-release-bundle`
artifact in Actions. Rehearsals skip attestations and release writes.
Run the planning tests locally with
`python3 -B -m unittest discover -s packaging -p test_cli_release.py`.

## Build a Windows x64 test ZIP

On Windows x64, use PowerShell with Python 3.12+, uv, and stable Rust. From the
repository root in a clean checkout, build the release inputs and create the ZIP.
Use the same version for the Python wheel and native launcher.

```powershell
uv build --wheel --out-dir dist cli/engine
uv export --directory cli/engine --locked --no-dev --no-emit-project --format requirements.txt --output-file ../../dist/requirements.txt
cargo build --locked --release --manifest-path cli/terminal/Cargo.toml
$archive = 'omnix-windows-x86_64.zip'
python packaging/create-bundle.py --binary cli/terminal/target/release/omnix.exe --wheel-dir dist --requirements dist/requirements.txt --target windows-x86_64 --output "dist/$archive"
$digest = (Get-FileHash -LiteralPath "dist/$archive" -Algorithm SHA256).Hash.ToLowerInvariant()
"$digest  $archive" | Set-Content -Encoding ascii dist/SHA256SUMS
```

The ZIP has a flat layout. `omnix.exe`, the engine wheel,
`requirements.txt`, `LICENSE`, and an internal `SHA256SUMS` are all at its
root. The separate `dist/SHA256SUMS` records the ZIP's digest using the same
two-space separator as the existing release assets. A release can use that entry
alongside those for its other assets.

Compare the downloaded ZIP's SHA-256 digest with the entry in the external
checksum file before running `Expand-Archive`. The internal checksum list
covers the extracted files. The [PowerShell installer](https://github.com/bibek200620/Omnix-CLI/issues/29)
and [release attachment](https://github.com/bibek200620/Omnix-CLI/issues/36) are
tracked separately.
