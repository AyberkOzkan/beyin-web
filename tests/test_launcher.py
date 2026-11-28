# SPDX-License-Identifier: MIT
# Copyright (c) 2026 Ayberk Özkan, beyin-web (original author)
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


class LauncherTests(unittest.TestCase):
    def setUp(self) -> None:
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.tmp = Path(temporary.name)
        self.cwd = self.tmp / "outside"
        self.cwd.mkdir()
        self.env = os.environ.copy()
        self.env["PYTHONUTF8"] = "1"
        self.env["PYTHONDONTWRITEBYTECODE"] = "1"
        self.env["PATH"] = str(Path(sys.executable).parent) + os.pathsep + self.env.get("PATH", "")

    def run_launcher(self, launcher: Path, args: list[str]) -> subprocess.CompletedProcess[str]:
        if launcher.suffix == ".cmd":
            if os.name != "nt":
                self.skipTest("Windows cmd launcher requires Windows")
            command_line = subprocess.list2cmdline([str(launcher), *args])
            command = f'{subprocess.list2cmdline([os.environ.get("COMSPEC", "cmd.exe")])} /d /s /c "{command_line}"'
        else:
            # Git Bash has an sh on Windows, but a Windows Python cannot read the launcher's POSIX PYTHONPATH.
            if os.name == "nt":
                self.skipTest("POSIX launcher is tested on Linux")
            shell = shutil.which("sh")
            if shell is None:
                self.skipTest("POSIX launcher requires sh; sh was not found")
            command = [shell, str(launcher), *args]
        return subprocess.run(command, cwd=self.cwd, env=self.env, capture_output=True,
                              encoding="utf-8", timeout=20, check=False)

    def assert_version(self, launcher: Path) -> None:
        result = self.run_launcher(launcher, ["--version"])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "beyin-web 0.2.2\n")
        self.assertEqual(result.stderr, "")

    def test_posix_version_outside_repository(self) -> None:
        self.assert_version(ROOT / "scripts" / "beyin-web")

    def test_windows_version_outside_repository(self) -> None:
        self.assert_version(ROOT / "scripts" / "beyin-web.cmd")

    def test_windows_disables_current_directory_executable_lookup(self) -> None:
        content = (ROOT / "scripts" / "beyin-web.cmd").read_text(encoding="utf-8")
        setting = 'set "NoDefaultCurrentDirectoryInExePath=1"'
        self.assertIn(setting, content)
        self.assertLess(content.index("setlocal"), content.index(setting))
        self.assertLess(content.index(setting), content.index("    py "))
        self.assertEqual(content.splitlines()[4], setting)

    @unittest.skipUnless(os.name == "nt", "Windows cmd launcher requires Windows")
    def test_windows_skips_py_default_3_10_and_selects_3_11(self) -> None:
        bin_dir = self.tmp / "fake interpreters"
        bin_dir.mkdir()
        log = self.tmp / "interpreter-calls.txt"
        self.env["LAUNCHER_FAKE_EXE"] = str(bin_dir / "py.exe")
        self.env["LAUNCHER_FAKE_LOG"] = str(log)
        source = r'''
public static class FakePython {
    public static int Main(string[] args) {
        System.IO.File.AppendAllText(System.Environment.GetEnvironmentVariable("LAUNCHER_FAKE_LOG"),
                                     string.Join("|", args) + "\n");
        if (System.Array.IndexOf(args, "-c") >= 0) {
            return args.Length > 0 && args[0] == "-3.11" ? 0 : 1;
        }
        if (args.Length > 3 && args[0] == "-3.11" && args[1] == "-P"
                && args[2] == "-m" && args[3] == "beyin_web") {
            System.Console.WriteLine("selected Python 3.11");
            return 23;
        }
        System.Console.Error.WriteLine("selected Python 3.10");
        return 99;
    }
}
'''
        compile_script = ("Add-Type -TypeDefinition @'\n" + source +
                          "\n'@ -OutputAssembly $env:LAUNCHER_FAKE_EXE -OutputType ConsoleApplication")
        compiler = Path(os.environ["SystemRoot"]) / "System32/WindowsPowerShell/v1.0/powershell.exe"
        result = subprocess.run([str(compiler), "-NoProfile", "-NonInteractive", "-Command", compile_script],
                                env=self.env, capture_output=True, encoding="utf-8", timeout=30, check=False)
        self.assertEqual(result.returncode, 0, result.stderr)
        shutil.copyfile(bin_dir / "py.exe", bin_dir / "python.exe")
        self.env["PATH"] = str(bin_dir) + os.pathsep + str(Path(os.environ["SystemRoot"]) / "System32")
        result = self.run_launcher(ROOT / "scripts" / "beyin-web.cmd", ["--version"])
        self.assertEqual(result.returncode, 23, result.stderr)
        self.assertEqual(result.stdout, "selected Python 3.11\n")
        calls = log.read_text(encoding="utf-8").splitlines()
        self.assertEqual([line.split("|", 1)[0] for line in calls],
                         ["-3.14", "-3.13", "-3.12", "-3.11", "-3.11"])
        self.assertTrue(all("sys.version_info < (3, 11)" in line for line in calls[:-1]))
        self.assertEqual(calls[-1], "-3.11|-P|-m|beyin_web|--version")

    def assert_missing_vault(self, launcher: Path) -> None:
        result = self.run_launcher(launcher, ["--vault", "olmayan klasör ğü"])
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertEqual(result.stderr,
                         "Vault bulunamadı. --vault ile var olan bir vault klasörü belirtin.\n")

    def test_posix_unicode_argument(self) -> None:
        self.assert_missing_vault(ROOT / "scripts" / "beyin-web")

    def test_windows_unicode_argument(self) -> None:
        self.assert_missing_vault(ROOT / "scripts" / "beyin-web.cmd")

    def test_posix_symlink_chain(self) -> None:
        links = self.tmp / "links ğü"
        links.mkdir()
        first = links / "first"
        second = links / "beyin-web"
        try:
            first.symlink_to(ROOT / "scripts" / "beyin-web")
            second.symlink_to("first")
        except (OSError, NotImplementedError) as error:
            self.skipTest(f"Symbolic links unavailable: {error}")
        self.assert_version(second)

    def test_posix_skips_a_python3_older_than_3_11(self) -> None:
        # Ubuntu 22.04: python3 is 3.10 and 3.11 sits beside it as python3.11.
        if os.name == "nt":
            self.skipTest("POSIX launcher is tested on Linux")
        bin_dir = self.tmp / "bin"
        bin_dir.mkdir()
        old = bin_dir / "python3"
        old.write_text("#!/bin/sh\necho 'old python3 was used' >&2\nexit 1\n", encoding="utf-8")
        old.chmod(0o755)
        (bin_dir / "python3.11").symlink_to(sys.executable)
        self.env["PATH"] = str(bin_dir) + os.pathsep + os.environ.get("PATH", "")
        result = self.run_launcher(ROOT / "scripts" / "beyin-web", ["--version"])
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual(result.stdout, "beyin-web 0.2.2\n")
        self.assertNotIn("old python3", result.stderr)

    def assert_fake_package(self, filename: str) -> None:
        repo = self.tmp / "depo klasörü ğü"
        scripts = repo / "scripts"
        scripts.mkdir(parents=True)
        launcher = scripts / filename
        shutil.copyfile(ROOT / "scripts" / filename, launcher)
        package = repo / "beyin_web"
        package.mkdir()
        (package / "__init__.py").write_text("", encoding="utf-8")
        (package / "__main__.py").write_text(
            "import json, os, sys\n"
            "from pathlib import Path\n"
            "import launcher_marker\n"
            "print(json.dumps({'argv': sys.argv[1:], 'cwd': str(Path.cwd()),\n"
            "    'package': str(Path(__file__).resolve().parent),\n"
            "    'marker': launcher_marker.VALUE, 'path': sys.path}))\n"
            "raise SystemExit(23)\n", encoding="utf-8",
        )
        original_path = self.tmp / "existing path ğü"
        original_path.mkdir()
        (original_path / "launcher_marker.py").write_text("VALUE = 'preserved'\n", encoding="utf-8")
        self.env["PYTHONPATH"] = str(original_path)
        shadow = self.cwd / "beyin_web"
        shadow.mkdir()
        (shadow / "__init__.py").write_text("", encoding="utf-8")
        (shadow / "__main__.py").write_text("raise SystemExit(99)\n", encoding="utf-8")
        args = ["--vault", "olmayan klasör ğü", "--port", "7400"]
        result = self.run_launcher(launcher, args)
        self.assertEqual(result.returncode, 23, result.stderr)
        output = json.loads(result.stdout)
        self.assertEqual(output["argv"], args)
        self.assertEqual(Path(output["cwd"]), self.cwd)
        self.assertEqual(Path(output["package"]), package)
        self.assertEqual(output["marker"], "preserved")
        paths = [Path(value).resolve() for value in output["path"] if value]
        self.assertLess(paths.index(repo.resolve()), paths.index(original_path.resolve()))

    def test_posix_copy_preserves_pythonpath_arguments_and_cwd(self) -> None:
        self.assert_fake_package("beyin-web")

    def test_windows_copy_preserves_pythonpath_arguments_and_cwd(self) -> None:
        self.assert_fake_package("beyin-web.cmd")


if __name__ == "__main__":
    unittest.main()


class EnglishLauncherCoverageTests(unittest.TestCase):
    def test_missing_python_reports_both_languages_on_posix(self) -> None:
        import os
        import shutil
        import subprocess
        import tempfile
        from pathlib import Path

        if os.name == "nt":
            self.skipTest("POSIX launcher is tested on Linux / WSL")
        root = Path(__file__).resolve().parents[1]
        shell = shutil.which("sh")
        self.assertIsNotNone(shell)
        with tempfile.TemporaryDirectory() as temporary:
            bin_dir = Path(temporary)
            for command in ("dirname", "basename"):
                executable = shutil.which(command)
                self.assertIsNotNone(executable)
                (bin_dir / command).symlink_to(executable)
            result = subprocess.run(
                [shell, str(root / "scripts" / "beyin-web"), "--version"],
                env={**os.environ, "PATH": str(bin_dir)},
                capture_output=True, text=True, encoding="utf-8", check=False,
            )
        self.assertEqual(result.returncode, 127, result.stderr)
        self.assertEqual(result.stdout, "")
        self.assertEqual(result.stderr.splitlines(), [
            "Python 3.11 ya da üstü bulunamadı. Python 3.11 ya da üstünü kurun.",
            "Python 3.11 or newer was not found. Please install Python 3.11 or newer.",
        ])

    def test_missing_python_reports_both_languages_on_windows(self) -> None:
        import os
        import shutil
        import subprocess
        import tempfile
        from pathlib import Path

        if os.name != "nt":
            self.skipTest("CMD launcher is tested on Windows")
        root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as temporary:
            bin_dir = Path(temporary)
            shutil.copyfile(
                Path(os.environ["SystemRoot"]) / "System32" / "chcp.com",
                bin_dir / "chcp.com",
            )
            launcher = bin_dir / "beyin-web.cmd"
            shutil.copyfile(root / "scripts" / "beyin-web.cmd", launcher)
            wrapper = bin_dir / "check.cmd"
            wrapper.write_text(
                '@echo off\n'
                'for /f "tokens=2 delims=:" %%C in (\'chcp\') do set "original_codepage=%%C"\n'
                'chcp 437 >nul\n'
                'call "%~dp0beyin-web.cmd" --version\n'
                'set "launcher_status=%errorlevel%"\n'
                'chcp\nchcp %original_codepage% >nul\n'
                'exit /b %launcher_status%\n', encoding="utf-8",
            )
            result = subprocess.run(
                [os.environ["COMSPEC"], "/d", "/c", str(wrapper)],
                cwd=bin_dir, env={**os.environ, "PATH": str(bin_dir)},
                capture_output=True, check=False,
            )
        self.assertEqual(result.returncode, 127, result.stderr)
        self.assertEqual(result.stderr.decode("utf-8").splitlines(), [
            "Python 3.11 ya da üstü bulunamadı. Python 3.11 ya da üstünü kurun.",
            "Python 3.11 or newer was not found. Please install Python 3.11 or newer.",
        ])
        self.assertIn(b"437", result.stdout)

    def test_help_uses_minutes_metavar(self) -> None:
        import subprocess
        import sys
        from pathlib import Path

        root = Path(__file__).resolve().parents[1]
        result = subprocess.run(
            [sys.executable, "-m", "beyin_web", "--help"], cwd=root,
            capture_output=True, text=True, encoding="utf-8", check=False,
        )
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("--idle-exit MINUTES", result.stdout)
        self.assertNotIn("DAKİKA", result.stdout)

    def test_english_installation_has_six_steps(self) -> None:
        import re
        from pathlib import Path

        root = Path(__file__).resolve().parents[1]
        guide = (root / "docs" / "INSTALL.md").read_text(encoding="utf-8")
        self.assertEqual(guide.count("## In English"), 1)
        english = guide.split("## In English", 1)[1]
        self.assertEqual(
            re.findall(r"^### (\d+)\. .+$", english, flags=re.MULTILINE),
            ["1", "2", "3", "4", "5", "6"],
        )
