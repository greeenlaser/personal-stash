import contextlib
import io
import os
import re
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_name(test):
	group = type(test).__name__.replace("Tests", "").lower()
	return f"{group}.{test._testMethodName}"


class CompactResult(unittest.TestResult):
	def __init__(self, stream, descriptions, verbosity):
		super().__init__(stream, descriptions, verbosity)
		self.stream = stream
		self.passed = 0
		self.failed = 0
		self.excluded = 0
		self.incomplete = 0

	def startTest(self, test):
		super().startTest(test)
		self.started = time.monotonic()
		self.failure_start = len(self.failures)
		self.error_start = len(self.errors)
		self.skip_start = len(self.skipped)
		self.unexpected_start = len(self.unexpectedSuccesses)
		self.expected_start = len(self.expectedFailures)
		self.success = False
		test.command_log = []
		self.output = io.StringIO()
		self.capture = contextlib.ExitStack()
		self.capture.enter_context(contextlib.redirect_stdout(self.output))
		self.capture.enter_context(contextlib.redirect_stderr(self.output))

	def addSuccess(self, test):
		super().addSuccess(test)
		self.success = True

	def stopTest(self, test):
		self.capture.close()
		super().stopTest(test)
		elapsed = time.monotonic() - self.started
		failures = self.failures[self.failure_start:] + self.errors[self.error_start:]
		unexpected = self.unexpectedSuccesses[self.unexpected_start:]
		skips = self.skipped[self.skip_start:]
		expected = self.expectedFailures[self.expected_start:]
		if failures or unexpected:
			label = "FAIL"
			self.failed += 1
		elif skips or expected:
			label = "SKIP"
			self.excluded += 1
		elif self.success:
			label = "PASS"
			self.passed += 1
		else:
			label = "NOT RUN"
			self.incomplete += 1

		name = test_name(test)
		reason = f": {skips[0][1]}" if skips else ""
		self.stream.write(f"[{label}] {name} ({elapsed:.2f}s){reason}\n")
		if label == "FAIL":
			self.stream.write("=== Captured command logs ===\n")
			for command in test.command_log:
				self.stream.write(command)
				if not command.endswith("\n"):
					self.stream.write("\n")
			printed = self.output.getvalue()
			if printed:
				self.stream.write("=== Captured test output ===\n")
				self.stream.write(printed)
				if not printed.endswith("\n"):
					self.stream.write("\n")
			self.stream.write("=== Failure details ===\n")
			for failed_test, traceback in failures:
				self.stream.write(f"{failed_test}\n{traceback}")
			if unexpected:
				self.stream.write("Unexpected success.\n")
		self.stream.flush()


class CompactRunner(unittest.TextTestRunner):
	resultclass = CompactResult

	def run(self, test):
		result = self._makeResult()
		result.failfast = self.failfast
		total = test.countTestCases()
		started = time.monotonic()
		self.stream.write(f"Git tools regression suite: {total} tests.\n")
		self.stream.flush()
		result.startTestRun()
		try:
			test(result)
		finally:
			result.stopTestRun()
		not_run = total - result.passed - result.failed - result.excluded
		applicable = total - result.excluded
		self.stream.write(
			f"\n{result.passed}/{applicable} applicable tests passed; "
			f"{result.failed} failed; {not_run} not run; {result.excluded} skipped.\n"
		)
		self.stream.write(f"Total time: {time.monotonic() - started:.2f}s.\n")
		self.stream.flush()
		return result


class GitFixture(unittest.TestCase):
	def setUp(self):
		self.temp = tempfile.TemporaryDirectory(prefix="git-tools-test-")
		self.addCleanup(self.temp.cleanup)
		self.base = Path(self.temp.name)
		self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
		config = self.base / "empty.gitconfig"
		config.write_text("")
		self.env.update(
			GIT_CONFIG_NOSYSTEM="1",
			GIT_CONFIG_GLOBAL=str(config),
			GIT_ALLOW_PROTOCOL="file",
			GIT_TERMINAL_PROMPT="0",
			GIT_AUTHOR_NAME="Regression Test",
			GIT_AUTHOR_EMAIL="test@example.invalid",
			GIT_COMMITTER_NAME="Regression Test",
			GIT_COMMITTER_EMAIL="test@example.invalid"
		)
		self.remote = self.base / "origin.git"
		self.source = self.base / "source"
		self.scan = self.base / "scan root"
		self.scan.mkdir()
		self.git(self.base, "init", "--bare", "-b", "main", str(self.remote))
		self.git(self.base, "clone", str(self.remote), str(self.source))
		self.commit(self.source, "base", "initial")
		self.commit(self.source, ".gitignore", "cache\n")
		self.git(self.source, "push", "-u", "origin", "main")
		self.remote_branch("indev")
		self.repo = self.scan / "repo space"
		self.clone(self.repo)
		self.git(self.repo, "branch", "--track", "indev", "origin/indev")

	def command(self, cwd, *args, answer=None, expected=0):
		command = [str(arg) for arg in args]
		self.command_log = getattr(self, "command_log", [])
		header = f"Command: {subprocess.list2cmdline(command)}\nDirectory: {cwd}\n"
		try:
			result = subprocess.run(
				command, cwd=cwd, env=self.env, input=answer,
				capture_output=True, text=True, encoding="utf-8", errors="replace",
				timeout=30
			)
		except subprocess.TimeoutExpired as error:
			def decode(value):
				return value.decode("utf-8", errors="replace") if isinstance(value, bytes) else value or ""
			self.command_log.append(
				header + f"Timed out after {error.timeout}s.\n"
				+ "stdout:\n" + decode(error.stdout) + "\nstderr:\n" + decode(error.stderr) + "\n"
			)
			raise
		except OSError as error:
			self.command_log.append(header + f"Unable to start: {error}\n")
			raise
		self.command_log.append(
			header + f"Exit status: {result.returncode} (expected {expected})\n"
			+ "stdout:\n" + result.stdout + "\nstderr:\n" + result.stderr + "\n"
		)
		self.assertEqual(result.returncode, expected, f"Unexpected exit status from {command[0]}")
		return result.stdout

	def git(self, cwd, *args):
		return self.command(cwd, "git", *args).strip()

	def assert_tool_labels(self, output):
		allowed = {"CHANGED", "UNCHANGED", "INFO", "SKIP", "WARNING", "ERROR", "CANCELLED"}
		labels = set(re.findall(r"^ {4}\[([^\]\n]+)\]", output, re.MULTILINE))
		self.assertFalse(labels - allowed, f"Unexpected labels: {labels - allowed}")
		self.assertNotIn("Current branch:", output)

	def tool(self, name, cwd=None, answer=None, expected=0, launcher="bash", verbose=False):
		args = ("--v",) if verbose else ()
		out = self.command(cwd or self.scan, launcher, ROOT / name / name, *args, answer=answer, expected=expected)
		self.assert_tool_labels(out)
		return out

	def commit(self, repo, name, content="test"):
		path = repo / name
		path.parent.mkdir(parents=True, exist_ok=True)
		path.write_text(content, encoding="utf-8")
		self.git(repo, "add", "--", name)
		self.git(repo, "commit", "-m", f"Update {name}")

	def remote_branch(self, name):
		self.git(self.source, "branch", name)
		self.git(self.source, "push", "origin", name)

	def advance_remote(self, branch, name, content="remote"):
		self.git(self.source, "switch", branch)
		self.commit(self.source, name, content)
		self.git(self.source, "push", "origin", branch)

	def clone(self, path):
		path.parent.mkdir(parents=True, exist_ok=True)
		self.git(self.base, "clone", str(self.remote), str(path))

	def branch_names(self, repo=None):
		return set(self.git(repo or self.repo, "branch", "--format=%(refname:short)").splitlines())

	def snapshot(self, path=None):
		path = path or self.repo
		return {str(p.relative_to(path)): p.read_bytes() for p in path.rglob("*") if p.is_file()}

	def stash(self):
		(self.repo / "base").write_text("stashed")
		self.git(self.repo, "stash", "push", "-m", "existing")
		return self.git(self.repo, "rev-parse", "refs/stash")


class SharedTests(GitFixture):
	def test_launchers(self):
		for name in ("gup", "grs", "gst"):
			for launcher in ("bash", "sh", sys.executable):
				with self.subTest(tool=name, launcher=launcher):
					self.assertIn("usage:", self.command(self.base, launcher, ROOT / name / name, "--help"))

	def test_path_launchers(self):
		for name in ("gup", "grs", "gst"):
			with self.subTest(tool=name):
				install = self.base / "installed tools" / name
				install.mkdir(parents=True)
				import shutil
				shutil.copy2(ROOT / name / name, install / name)
				old_path = self.env["PATH"]
				try:
					self.env["PATH"] = str(install) + os.pathsep + old_path
					self.assertIn("usage:", self.command(self.scan, "bash", name, "--help"))
					answer = "n\n" if name == "grs" else None
					out = self.command(self.scan, "bash", name, answer=answer)
					self.assertIn("repo space" if name != "grs" else "CANCELLED", out)
					self.assert_tool_labels(out)
				finally:
					self.env["PATH"] = old_path

	def test_verbose_logging_labels(self):
		for name in ("gup", "grs", "gst"):
			with self.subTest(tool=name):
				out = self.tool(name, answer="n\n", verbose=True)
				self.assertIn("[INFO] Scan . (depth 0)", out)

	def test_depth_boundary_all_tools(self):
		five = self.scan / "d1" / "d2" / "d3" / "d4" / "d5"
		six = five / "d6"
		self.clone(five)
		self.clone(six)
		self.remote_branch("new")
		before = self.snapshot(six)
		out = self.tool("gst").replace("\\", "/")
		self.assertIn("d1/d2/d3/d4/d5 ===", out)
		self.assertNotIn("d1/d2/d3/d4/d5/d6 ===", out)
		self.tool("gup")
		self.assertIn("new", self.branch_names(five))
		self.assertEqual(before, self.snapshot(six))
		self.remote_branch("reset-new")
		self.tool("grs", answer="y\n")
		self.assertIn("reset-new", self.branch_names(five))
		self.assertEqual(before, self.snapshot(six))

	def test_current_directory_itself_is_repository(self):
		self.remote_branch("new")
		self.tool("gup", cwd=self.repo)
		self.assertIn("new", self.branch_names())
		self.assertIn("=== . ===", self.tool("gst", cwd=self.repo))
		self.tool("grs", cwd=self.repo, answer="y\n")
		self.assertEqual(self.git(self.repo, "branch", "--show-current"), "main")


	def test_detached_head_mutators_skip_without_fetch(self):
		self.git(self.repo, "switch", "--detach")
		(self.repo / "base").write_text("detached edit")
		self.remote_branch("unfetched")
		before = self.snapshot()
		for name in ("gup", "grs"):
			with self.subTest(tool=name):
				out = self.tool(name, answer="y\n")
				self.assertIn("Detached HEAD", out)
				self.assertNotIn("Remote refs", out)
				self.assertEqual(before, self.snapshot())
		self.assertIn("Detached HEAD", self.tool("gst"))
		self.assertEqual(before, self.snapshot())

	def test_no_repositories(self):
		empty = self.base / "empty directory"
		empty.mkdir()
		for name in ("gup", "grs", "gst"):
			with self.subTest(tool=name):
				out = self.tool(name, cwd=empty, answer="y\n")
				self.assertIn("Repositories processed: 0", out)
				self.assertNotIn("Remote refs", out)
				self.assertEqual(list(empty.iterdir()), [])


	def test_reporter_only_prints_failed_command_logs(self):
		class ReporterProbe(GitFixture):
			def test_pass(self):
				self.command(self.base, sys.executable, "-c", "print('HIDDEN_SUCCESS_LOG')")
				print("HIDDEN_TEST_OUTPUT")

			def test_fail(self):
				self.command(self.base, sys.executable, "-c", "import sys; print('VISIBLE_STDOUT'); print('VISIBLE_STDERR', file=sys.stderr)")
				print("VISIBLE_TEST_OUTPUT")
				with self.subTest(case="late assertion"):
					self.fail("VISIBLE_ASSERTION")

			def test_skip(self):
				self.skipTest("probe excluded")

		stream = io.StringIO()
		suite = unittest.defaultTestLoader.loadTestsFromTestCase(ReporterProbe)
		result = CompactRunner(stream=stream).run(suite)
		output = stream.getvalue()
		self.assertFalse(result.wasSuccessful())
		self.assertIn("[PASS] reporterprobe.test_pass", output)
		self.assertIn("[FAIL] reporterprobe.test_fail", output)
		self.assertIn("[SKIP] reporterprobe.test_skip", output)
		for marker in ("VISIBLE_STDOUT", "VISIBLE_STDERR", "VISIBLE_TEST_OUTPUT", "VISIBLE_ASSERTION", "Exit status: 0"):
			self.assertIn(marker, output)
		self.assertNotIn("HIDDEN_SUCCESS_LOG", output)
		self.assertNotIn("HIDDEN_TEST_OUTPUT", output)
		self.assertEqual(output.count("=== Captured command logs ==="), 1)
		self.assertIn("1/2 applicable tests passed; 1 failed; 0 not run; 1 skipped.", output)


if __name__ == "__main__":
	suite = unittest.TestSuite()
	loader = unittest.TestLoader()
	suite.addTests(loader.loadTestsFromTestCase(SharedTests))
	for module in ("test_gup", "test_grs", "test_gst"):
		suite.addTests(loader.loadTestsFromName(module))
	sys.exit(0 if CompactRunner().run(suite).wasSuccessful() else 1)
