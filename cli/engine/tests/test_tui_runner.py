"""The terminal's UTF-8 decoder must receive UTF-8 subprocess output."""

from __future__ import annotations

import os
import subprocess
import sys
import unittest
from unittest.mock import Mock, patch

from omnix_cli.tui import runner


class CommandEncodingTests(unittest.TestCase):
    def test_environment_overrides_legacy_encoding_without_mutating_parent(self) -> None:
        with patch.dict(os.environ, {"PYTHONIOENCODING": "cp1252"}):
            environment = runner.command_environment()

            self.assertEqual(environment["PYTHONIOENCODING"], "utf-8")
            self.assertEqual(os.environ["PYTHONIOENCODING"], "cp1252")

    def test_child_streams_round_trip_unicode_with_legacy_parent_encoding(self) -> None:
        text = "Café — বাংলা 中文 🚀"
        script = f"import sys; print({text!r}); print({text!r}, file=sys.stderr)"
        with patch.dict(os.environ, {"PYTHONIOENCODING": "cp1252", "PYTHONUTF8": "0"}):
            result = subprocess.run(
                [sys.executable, "-c", script],
                env=runner.command_environment(),
                capture_output=True,
                check=False,
                timeout=10,
            )

        self.assertEqual(result.returncode, 0, repr(result.stderr))
        self.assertEqual(result.stdout.decode("utf-8").splitlines(), [text])
        self.assertEqual(result.stderr.decode("utf-8").splitlines(), [text])


class WindowsCancellationTests(unittest.TestCase):
    def test_force_stop_tolerates_a_process_that_exits_during_cleanup(self) -> None:
        command = runner.CommandRunner()
        process = Mock(returncode=None)
        process.kill.side_effect = ProcessLookupError
        command.process = process
        with patch.object(sys, "platform", "win32"):
            command._kill()
        process.kill.assert_called_once_with()


if __name__ == "__main__":
    unittest.main()
