use std::process::{Command, Stdio};

#[test]
fn bare_launch_with_redirected_io_prints_help() {
    let output = Command::new(env!("CARGO_BIN_EXE_omnix"))
        .env("TERM", "xterm-256color")
        .stdin(Stdio::null())
        .output()
        .expect("run the native launcher");

    assert!(
        output.status.success(),
        "launcher failed: {}",
        String::from_utf8_lossy(&output.stderr)
    );
    assert!(String::from_utf8_lossy(&output.stdout).contains("Usage: omnix"));
}

#[test]
fn explicit_tui_help_shows_usage_and_example() {
    for flag in ["-h", "--help"] {
        let output = Command::new(env!("CARGO_BIN_EXE_omnix"))
            .args(["tui", flag])
            .output()
            .expect("run the native launcher");

        assert!(
            output.status.success(),
            "launcher failed for {flag}: {}",
            String::from_utf8_lossy(&output.stderr)
        );
        let stdout = String::from_utf8_lossy(&output.stdout);
        assert!(
            stdout.contains("omnix tui [--workspace PATH] [--plain [--fail-on-error]]"),
            "{stdout}"
        );
        assert!(
            stdout.contains("omnix tui --workspace \".\" --plain --fail-on-error"),
            "{stdout}"
        );
    }
}

#[test]
fn invalid_workspace_prints_the_supplied_path() {
    let temp = tempfile::tempdir().unwrap();
    let missing = temp.path().join(r"Missing\Café");
    let output = Command::new(env!("CARGO_BIN_EXE_omnix"))
        .args(["tui", "--plain", "--workspace"])
        .arg(&missing)
        .output()
        .expect("run the native launcher");

    assert!(!output.status.success());
    let error = String::from_utf8_lossy(&output.stderr);
    assert!(
        error.contains(&format!("Could not open workspace '{}'", missing.display())),
        "{error}"
    );
}

#[test]
fn empty_workspace_values_print_the_missing_path_error() {
    for args in [
        vec!["--workspace="],
        vec!["--workspace", ""],
        vec!["-w", ""],
        vec!["tui", "--workspace="],
        vec!["tui", "--workspace", ""],
        vec!["tui", "-w", ""],
    ] {
        let output = Command::new(env!("CARGO_BIN_EXE_omnix"))
            .args(&args)
            .stdin(Stdio::null())
            .output()
            .expect("run the native launcher");

        assert!(
            !output.status.success(),
            "args {args:?} unexpectedly succeeded"
        );
        assert_eq!(
            String::from_utf8_lossy(&output.stderr).trim(),
            "Error: --workspace requires a path",
            "args {args:?}"
        );
    }
}
