import contextlib
import hashlib
import io
import json
import signal
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]


def test_name(test):
	group = getattr(test, "test_group", type(test).__name__.replace("Tests", "").lower())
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
		self.stream.write(f"GMan regression suite: {total} tests.\n")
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


class CommandFixture(unittest.TestCase):
	def setUp(self):
		self.temp = tempfile.TemporaryDirectory(prefix="git-tools-test-")
		self.addCleanup(self.temp.cleanup)
		self.base = Path(self.temp.name)
		self.env = {k: v for k, v in os.environ.items() if not k.startswith("GIT_")}
		config = self.base / "empty.gitconfig"
		config.write_text("")
		self.env.update(
			GIT_CONFIG_NOSYSTEM="1",
			GIT_DEFAULT_HASH="sha1",
			GIT_DEFAULT_REF_FORMAT="files",
			GIT_DEFAULT_REF_STORAGE_FORMAT="files",
			GIT_CONFIG_GLOBAL=str(config),
			GIT_ALLOW_PROTOCOL="file",
			GIT_TERMINAL_PROMPT="0",
			GIT_AUTHOR_NAME="Regression Test",
			GIT_AUTHOR_EMAIL="test@example.invalid",
			GIT_COMMITTER_NAME="Regression Test",
			GIT_COMMITTER_EMAIL="test@example.invalid"
		)
		self.env["GMAN_CACHE_DIR"] = str(self.base / "gman-cache")
		self.scan = self.base / "scan root"
		self.scan.mkdir()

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

	def tool(self, name, cwd=None, answer=None, expected=0, launcher="bash", verbose=False, fresh=True):
		# Legacy behavior tests require a new upstream fetch each invocation.
		# Cache tests explicitly opt into the actual five-minute reuse window.
		if fresh:
			for record in Path(self.env["GMAN_CACHE_DIR"]).glob("*.json"):
				record.unlink()
		args = ("--v",) if verbose else ()
		out = self.command(cwd or self.scan, launcher, ROOT / "gman", "--" + name, *args, answer=answer, expected=expected)
		self.assert_tool_labels(out)
		return out




def cache_directory():
	override = os.environ.get("GIT_TOOLS_TEST_CACHE")
	if override:
		return Path(override).expanduser().resolve()
	if os.name == "nt":
		root = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
	else:
		root = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")
	return root / "git-tools-tests"


@contextlib.contextmanager
def cache_lock(directory):
	# OS locks release automatically even if the test process crashes.
	directory.mkdir(parents=True, exist_ok=True)
	with (directory / "seed.lock").open("a+b") as lock:
		lock.seek(0, os.SEEK_END)
		if not lock.tell():
			lock.write(b"0")
			lock.flush()
		lock.seek(0)
		if os.name == "nt":
			import msvcrt
			deadline = time.monotonic() + 60
			while True:
				try:
					msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
					break
				except OSError:
					if time.monotonic() >= deadline:
						raise
					time.sleep(0.1)
			try:
				yield
			finally:
				lock.seek(0)
				msvcrt.locking(lock.fileno(), msvcrt.LK_UNLCK, 1)
		else:
			import fcntl
			fcntl.flock(lock.fileno(), fcntl.LOCK_EX)
			try:
				yield
			finally:
				fcntl.flock(lock.fileno(), fcntl.LOCK_UN)


def seed_digest(root):
	# Verify the immutable seed without running Git for each test.
	digest = hashlib.sha256()
	for path in sorted(root.rglob("*")):
		if path == root / "manifest.sha256":
			continue
		if path.is_symlink():
			raise OSError(f"Unexpected symlink in test cache: {path}")
		relative = path.relative_to(root).as_posix().encode("utf-8")
		digest.update(len(relative).to_bytes(4, "big") + relative)
		if path.is_file():
			contents = path.read_bytes()
			digest.update(b"F" + len(contents).to_bytes(8, "big") + contents)
		elif path.is_dir():
			digest.update(b"D")
		else:
			raise OSError(f"Unexpected file in test cache: {path}")
	return digest.hexdigest()


def valid_seed(root):
	try:
		return not root.is_symlink() and (root / "manifest.sha256").read_text().strip() == seed_digest(root)
	except (OSError, UnicodeError):
		return False


class GitFixture(CommandFixture):
	_seed = None

	def setUp(self):
		super().setUp()
		self.remote = self.base / "origin.git"
		self.source = self.base / "source"
		self.repo = self.scan / "repo space"
		seed = self.seed()
		# Copy real repositories, never reuse live refs, objects, index or files.
		# Repoint both remotes to this test's own bare repository.
		for name, destination in (("origin.git", self.remote), ("source", self.source), ("checkout", self.repo)):
			shutil.copytree(seed / name, destination)
		for repository in (self.source, self.repo):
			self.git(repository, "remote", "set-url", "origin", str(self.remote))

	def seed(self):
		if GitFixture._seed is not None:
			return GitFixture._seed
		cache = cache_directory()
		# Bump the schema when the seed recipe changes. Git version is part
		# of the key so a different Git installation can build its own seed.
		git_version = self.git(self.base, "--version")
		key = hashlib.sha256(f"v3:{os.name}:{git_version}".encode()).hexdigest()[:16]
		root = cache / f"seed-{key}"
		with cache_lock(cache):
			if not valid_seed(root):
				# Publish only a complete seed, never a partially built cache.
				with tempfile.TemporaryDirectory(prefix="building-", dir=cache) as staging:
					build = Path(staging) / "seed"
					build.mkdir()
					remote = build / "origin.git"
					source = build / "source"
					checkout = build / "checkout"
					self.git(build, "init", "--bare", "-b", "main", str(remote))
					self.git(build, "clone", str(remote), str(source))
					self.commit(source, "base", "initial")
					self.commit(source, ".gitignore", "cache\n")
					self.git(source, "branch", "indev")
					self.git(source, "push", "-u", "origin", "main", "indev")
					self.git(build, "clone", str(remote), str(checkout))
					self.git(checkout, "branch", "--track", "indev", "origin/indev")
					(build / "manifest.sha256").write_text(seed_digest(build) + "\n")
					if root.is_symlink():
						root.unlink()
					elif root.exists():
						# Let TemporaryDirectory clean invalid seeds, including
						# any read-only Git object files on Windows.
						root.rename(Path(staging) / "old")
					build.rename(root)
		GitFixture._seed = root
		return root

	def commit(self, repo, name, content="test"):
		path = repo / name
		path.parent.mkdir(parents=True, exist_ok=True)
		path.write_text(content, encoding="utf-8")
		self.git(repo, "add", "--", name)
		self.git(repo, "commit", "-m", f"Update {name}")

	def remote_branch(self, name):
		self.remote_branches(name)

	def remote_branches(self, *names):
		for name in names:
			self.git(self.source, "branch", name)
		self.git(self.source, "push", "origin", *names)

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

	def local_state(self, repo=None):
		path = repo or self.repo
		files = {}
		for root, dirs, names in os.walk(path):
			if ".git" in dirs:
				dirs.remove(".git")
			for name in names:
				if name != ".git":
					file = Path(root) / name
					if file.is_file():
						files[str(file.relative_to(path))] = file.read_bytes()
		# Ignore fetch metadata. File bytes and semantic index
		# entries cover staged/unstaged changes; refs cover packed/loose branches.
		refs = self.git(path, "for-each-ref", "--format=%(refname) %(objectname)", "refs/heads/", "refs/stash")
		index = self.git(path, "ls-files", "--stage")
		metadata = {}
		for name in ("HEAD", "config", "logs/HEAD", "logs/refs/stash"):
			file = path / ".git" / name
			metadata[name] = file.read_bytes() if file.is_file() else None
		return files, refs, index, metadata

	def stash(self):
		(self.repo / "base").write_text("stashed")
		self.git(self.repo, "stash", "push", "-m", "existing")
		return self.git(self.repo, "rev-parse", "refs/stash")


class SharedCommandTests(CommandFixture):
	test_group = "shared"

	def test_launchers(self):
		for launcher in ("sh", sys.executable):
			with self.subTest(launcher=launcher):
				out = self.command(self.base, launcher, ROOT / "gman", "--help")
				self.assertEqual(out, self.command(self.base, launcher, ROOT / "gman", "--h"))
				self.assertIn("--help, --h", out)
				self.assertNotIn("-h, --help", out)
				self.assertNotIn("--update", out)
				self.assertNotIn("--up,", out)
				for flag in ("--status", "--st", "--reset", "--rs", "--clear-cache", "--cc", "--v"):
					self.assertIn(flag, out)
				for term in ("Git Manager", "five directory levels", "5-minute", "60 seconds", "staged (index)",
					"M  Modified", "A  Added", "D  Deleted", "R  Renamed", "C  Copied",
					"T  Type changed", "U  Unmerged", "?? Untracked", "UU = merge conflict",
					"confirmation", "stashes", "ahead / behind", "diverged"):
					self.assertIn(term, out)
		for args in ((), ("-h",), ("--status", "--reset"), ("--update",), ("--up",), ("--st", "--up"), ("--cc", "--rs"), ("--stat",)):
			with self.subTest(args=args):
				self.command(self.base, sys.executable, ROOT / "gman", *args, expected=2)


	def test_no_repositories(self):
		empty = self.base / "empty directory"
		empty.mkdir()
		for name in ("reset", "status", "rs", "st"):
			with self.subTest(tool=name):
				for verbose in (False, True):
					out = self.tool(name, cwd=empty, answer="y\n", verbose=verbose)
					self.assertEqual(out.strip(), "[INFO] No Git repositories found.")
					self.assertEqual(list(empty.iterdir()), [])
					self.assertFalse(Path(self.env["GMAN_CACHE_DIR"]).exists())

	def test_missing_git(self):
		bin_dir = self.base / "empty path"
		bin_dir.mkdir()
		self.env["PATH"] = str(bin_dir)
		out = self.command(self.base, sys.executable, ROOT / "gman", "--status", expected=1)
		self.assertIn("Git not found in PATH", out)
		self.assertIn("install Git", out)
		self.assertNotIn("Traceback", out)

	def test_silent_failure_and_timeout_diagnostics(self):
		import runpy
		from unittest.mock import patch
		module = runpy.run_path(str(ROOT / "gman"))
		completed = subprocess.CompletedProcess(["git"], 17, "", "")
		output = io.StringIO()
		with contextlib.redirect_stdout(output):
			module["report_error"](module["GitError"]("Fetch failed", completed))
			with patch("subprocess.run", side_effect=subprocess.TimeoutExpired(["git", "fetch"], 120, stderr=b"connection stalled")):
				with self.assertRaises(module["GitError"]) as failure:
					module["git"](".", "fetch", timeout=120)
				module["report_error"](failure.exception)
		text = output.getvalue()
		self.assertIn("Git exited with code 17 without diagnostics", text)
		self.assertIn("Git fetch timed out after 120 seconds", text)
		self.assertIn("connection stalled", text)
		self.assertNotIn("Traceback", text)


	def test_reporter_only_prints_failed_command_logs(self):
		class ReporterProbe(CommandFixture):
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


class SharedTests(GitFixture):
	def test_path_launchers_verbose_and_exported_git_paths(self):
		before_source = self.snapshot(self.source)
		self.env["GIT_DIR"] = str(self.source / ".git")
		self.env["GIT_WORK_TREE"] = str(self.source)
		for name in ("reset", "status"):
			with self.subTest(tool=name):
				install = self.base / "installed tools" / name
				install.mkdir(parents=True)
				shutil.copy2(ROOT / "gman", install / "gman")
				old_path = self.env["PATH"]
				try:
					self.env["PATH"] = str(install) + os.pathsep + old_path
					out = self.command(self.scan, "bash", "gman", "--" + name, "--v", answer="n\n")
					self.assertIn("[INFO] Scan . (depth 0)", out)
					self.assertIn("repo space", out)
					self.assertIn("Repositories processed: 1", out)
					self.assertNotIn("Repository path mismatch", out)
					if name == "reset":
						self.assertIn("Nothing to reset", out)
					self.assert_tool_labels(out)
					self.assertEqual(before_source, self.snapshot(self.source))
				finally:
					self.env["PATH"] = old_path

	def test_root_repository_and_depth_boundary(self):
		# The scan root itself is a repo; a nested repo at depth 5 is eligible,
		# while the repo at depth 6 must never be scanned or changed.
		five = self.repo / "d1" / "d2" / "d3" / "d4" / "d5"
		six = five / "d6"
		self.clone(five)
		self.clone(six)
		self.remote_branch("new")
		before = self.snapshot(six)
		out = self.tool("status", cwd=self.repo).replace("\\", "/")
		self.assertIn("=== . ===", out)
		self.assertIn("d1/d2/d3/d4/d5 ===", out)
		self.assertNotIn("d1/d2/d3/d4/d5/d6 ===", out)
		self.assertEqual(before, self.snapshot(six))
		self.remote_branch("reset-new")
		self.tool("reset", cwd=self.repo, answer="y\n")
		self.assertIn("new", self.branch_names())
		self.assertIn("new", self.branch_names(five))
		self.assertIn("reset-new", self.branch_names())
		self.assertIn("reset-new", self.branch_names(five))
		self.assertEqual(self.git(self.repo, "branch", "--show-current"), "main")
		self.assertEqual(before, self.snapshot(six))

	def test_enclosing_repository_and_descendants_only(self):
		sub = self.repo / "subdirectory"
		sub.mkdir()
		nested = sub / "child"
		sibling = self.repo / "sibling"
		self.clone(nested)
		self.clone(sibling)
		self.advance_remote("main", "incoming")
		before = self.snapshot(sibling)
		out = self.tool("status", cwd=sub).replace("\\", "/")
		self.assertIn("=== .. ===", out)
		self.assertIn("=== ./child ===", out)
		self.assertNotIn("sibling ===", out)
		self.assertIn("Repositories processed: 2", out)
		self.assertEqual(self.snapshot(sibling), before)
		out = self.tool("reset", cwd=sub, answer="y\n").replace("\\", "/")
		self.assertIn("Repositories processed: 2", out)
		self.assertTrue((self.repo / "incoming").exists())
		self.assertTrue((nested / "incoming").exists())
		self.assertEqual(self.snapshot(sibling), before)
		(self.repo / "base").write_text("dirty parent")
		out = self.tool("reset", cwd=sub, answer="n\n").replace("\\", "/")
		self.assertIn("=== .. ===", out)
		self.assertIn("=== ./child ===", out)
		self.assertIn("[CANCELLED]", out)
		self.assertEqual((self.repo / "base").read_text(), "dirty parent")
		self.assertEqual(self.snapshot(sibling), before)


	def test_detached_head_mutators_skip_without_fetch(self):
		self.git(self.repo, "switch", "--detach")
		(self.repo / "base").write_text("detached edit")
		self.remote_branch("unfetched")
		before = self.snapshot()
		for name in ("reset",):
			with self.subTest(tool=name):
				out = self.tool(name, answer="y\n")
				self.assertIn("Detached HEAD", out)
				self.assertNotIn("Remote refs", out)
				self.assertEqual(before, self.snapshot())
		local = self.local_state()
		self.assertIn("Detached HEAD", self.tool("status"))
		self.assertEqual(local, self.local_state())
		self.assertIn("unfetched", self.git(self.repo, "branch", "-r"))
		(self.repo / ".git" / "HEAD").write_text("broken\n")
		out = self.tool("status", expected=1)
		self.assertIn("Repositories failed:    1", out)


class ResetTests(GitFixture):
	def dirty_fixture(self):
		self.stash()
		self.git(self.repo, "switch", "indev")
		self.commit(self.repo, "local-only-commit")
		self.git(self.repo, "switch", "main")
		(self.repo / "base").write_text("staged")
		self.git(self.repo, "add", "base")
		(self.repo / "base").write_text("unstaged")
		(self.repo / "untracked").write_text("delete")
		(self.repo / "cache").write_text("keep")

	def test_local_only_deleted_and_ambiguous_names(self):
		self.remote_branches("deleted", "alias-source")
		self.git(self.repo, "fetch")
		self.git(self.repo, "branch", "--track", "deleted", "origin/deleted")
		self.git(self.repo, "branch", "--track", "alias", "origin/alias-source")
		self.git(self.repo, "branch", "collision")
		self.git(self.repo, "branch", "prefix")
		self.git(self.repo, "branch", "local-only")
		heads = {name: self.git(self.repo, "rev-parse", name) for name in ("deleted", "collision", "prefix", "local-only")}
		self.git(self.source, "push", "origin", "--delete", "deleted")
		self.remote_branches("collision", "prefix/child", "ambiguous")
		other = self.base / "other.git"
		self.git(self.base, "init", "--bare", "-b", "main", str(other))
		self.git(self.source, "push", str(other), "ambiguous")
		self.git(self.repo, "remote", "add", "other", str(other))
		out = self.tool("reset", answer="y\n")
		self.assertIn("upstream branch missing", out)
		self.assertIn("local-only (no configured upstream)", out)
		self.assertIn("collision already exists locally", out)
		self.assertIn("prefix/child conflicts", out)
		self.assertIn("ambiguous has multiple upstream candidates", out)
		for name, commit in heads.items():
			self.assertEqual(commit, self.git(self.repo, "rev-parse", name))
		self.assertFalse({"HEAD", "ambiguous", "alias-source", "prefix/child"} & self.branch_names())


	def test_changed_and_unchanged_output(self):
		before = self.local_state()
		out = self.tool("reset", answer="y\n")
		self.assertIn("[UNCHANGED] Remote refs", out)
		self.assertIn("[UNCHANGED] Nothing to reset", out)
		self.assertIn("[UNCHANGED] * main -> origin/main", out)
		self.assertIn("[UNCHANGED]   indev -> origin/indev", out)
		self.assertIn("[UNCHANGED] Working tree", out)
		self.assertNotIn("[CHANGED]", out)
		self.assertNotIn("Reset repositories?", out)
		self.assertNotIn("[WARNING]", out)
		self.assertEqual(before, self.local_state())
		self.advance_remote("main", "incoming-change")
		out = self.tool("reset", answer="y\n")
		self.assertIn("[CHANGED] Remote refs", out)
		self.assertIn("[CHANGED] * main -> origin/main (1 behind)", out)
		self.assertIn("[CHANGED] Reset * main -> origin/main", out)
		self.assertNotIn("[WARNING]", out)
		self.assertTrue((self.repo / "incoming-change").is_file())
		self.assertNotIn("Nothing to reset", out)
		out = self.tool("reset", answer="y\n")
		self.assertIn("[UNCHANGED] Remote refs", out)
		self.assertIn("[UNCHANGED] Nothing to reset", out)
		self.assertNotIn("Reset repositories?", out)

	def test_confirmation_fetches_but_preserves_local_state_on_decline(self):
		self.dirty_fixture()
		self.advance_remote("main", "incoming")
		before = self.local_state()
		remote = self.git(self.source, "rev-parse", "main")
		self.assertNotEqual(remote, self.git(self.repo, "rev-parse", "origin/main"))
		for i, answer in enumerate(("\n", "n\n", "", "Y\nyes\nN\n y\ny \nn\n")):
			with self.subTest(answer=answer):
				out = self.tool("reset", answer=answer)
				self.assertIn("1 out of 1 repositories need reset", out)
				self.assertIn("indev -> origin/indev (1 ahead)", out)
				self.assertIn("main -> origin/main (1 behind)", out)
				self.assertIn("[CHANGED] Stashes (1 to clear)", out)
				self.assertIn("[CHANGED] Working tree", out)
				self.assertIn("MM base", out)
				self.assertIn("?? untracked", out)
				self.assertNotIn("?? cache", out)
				self.assertIn("Repositories skipped:   1", out)
				self.assertIn("Reset repositories? [y/n]: ", out)
				self.assertNotIn("(default: n)", out)
				self.assertIn("[CANCELLED] Reset cancelled.", out)
				self.assertIn("[CHANGED] Remote refs" if i == 0 else "[UNCHANGED] Remote refs", out)
				self.assertNotIn("[CHANGED] Reset ", out)
				self.assertNotIn("[CHANGED] Cleared ", out)
				self.assertNotIn("[CHANGED] Removed ", out)
				if answer.startswith("Y"):
					self.assertEqual(out.count("[WARNING] Enter y or n."), 5)
				self.assertEqual(remote, self.git(self.repo, "rev-parse", "origin/main"))
				self.assertEqual(before, self.local_state())

	def test_remote_only_branch_requires_confirmation(self):
		self.remote_branch("remote-only")
		before = self.local_state()
		out = self.tool("reset", answer="n\n")
		self.assertIn("[INFO] Remote only: origin/remote-only (create remote-only)", out)
		self.assertIn("[CANCELLED]", out)
		self.assertNotIn("[WARNING]", out)
		self.assertEqual(before, self.local_state())
		out = self.tool("reset", answer="y\n")
		self.assertIn("[CHANGED] Created remote-only -> origin/remote-only", out)
		self.assertEqual(self.git(self.repo, "rev-parse", "remote-only"), self.git(self.repo, "rev-parse", "origin/remote-only"))
		self.assertEqual(self.git(self.repo, "rev-parse", "remote-only@{upstream}"), self.git(self.repo, "rev-parse", "origin/remote-only"))

	@unittest.skipUnless(os.name == "posix", "POSIX pseudo-terminal required")
	def test_underlined_default_and_interrupt(self):
		(self.repo / "base").write_text("interrupt me")
		import errno
		import pty
		import select
		import time
		before = self.local_state()
		master, slave = pty.openpty()
		proc = subprocess.Popen(
			["bash", str(ROOT / "gman"), "--reset"], cwd=self.scan, env=self.env,
			stdin=slave, stdout=slave, stderr=slave
		)
		os.close(slave)
		try:
			data = b""
			deadline = time.monotonic() + 10
			while b"[y/\x1b[4mn\x1b[0m]: " not in data and time.monotonic() < deadline:
				if select.select([master], [], [], 0.1)[0]:
					data += os.read(master, 65536)
			self.assertIn(b"[y/\x1b[4mn\x1b[0m]: ", data)
			self.assertNotIn(b"(default: n)", data)
			proc.send_signal(signal.SIGINT)
			self.assertEqual(proc.wait(timeout=5), 0)
			self.assertEqual(before, self.local_state())
		finally:
			if proc.poll() is None:
				proc.kill()
				proc.wait()
			try:
				while select.select([master], [], [], 0)[0]:
					chunk = os.read(master, 65536)
					if not chunk:
						break
					data += chunk
			except OSError as error:
				if error.errno != errno.EIO:
					raise
			finally:
				self.command_log.append(
					f"Interactive command: bash {ROOT / 'gman'} --reset\nDirectory: {self.scan}\n"
					f"Exit status: {proc.returncode}\nTerminal output:\n"
					+ data.decode("utf-8", errors="replace")
				)
				os.close(master)

	def test_approved_reset_branch_discovery_and_cleanup(self):
		(self.repo / "cache").write_text("ignored")
		nested = self.repo / "nested"
		self.git(self.repo, "init", "-b", "main", str(nested))
		self.commit(nested, "nested-data")
		before = self.local_state()
		nested_before = self.local_state(nested)
		out = self.tool("reset", cwd=self.repo, answer="y\n")
		self.assertIn("Nothing to reset", out)
		self.assertNotIn("Reset repositories?", out)
		self.assertNotIn("[CHANGED] Removed ", out)
		self.assertEqual(before, self.local_state())
		self.assertEqual(nested_before, self.local_state(nested))
		self.dirty_fixture()
		self.git(self.repo, "branch", "local-only")
		local = self.git(self.repo, "rev-parse", "local-only")
		self.remote_branch("deleted")
		self.git(self.repo, "fetch")
		self.git(self.repo, "branch", "--track", "deleted", "origin/deleted")
		deleted = self.git(self.repo, "rev-parse", "deleted")
		self.git(self.source, "push", "origin", "--delete", "deleted")
		self.advance_remote("main", "incoming")
		self.remote_branch("new/branch")
		out = self.tool("reset", answer="invalid\ny\n")
		self.assertIn("[WARNING] Enter y or n.", out)
		self.assertIn("[CHANGED] Reset working tree", out)
		self.assertIn("[CHANGED] Cleared 1 stash(es)", out)
		self.assertIn("[CHANGED] Removed non-ignored untracked files", out)
		self.assertIn("[CHANGED] Created new/branch", out)
		self.assertIn("upstream branch missing", out)
		self.assertIn("Local changes will be discarded.", out)
		self.assertNotIn("conflicting ignored files", out)
		self.assertIn("?? untracked", out)
		self.assertNotIn("?? nested", out)
		self.assertNotIn("?? cache", out)
		self.assertEqual(self.git(self.repo, "rev-parse", "indev"), self.git(self.repo, "rev-parse", "origin/indev"))
		self.assertEqual(self.git(self.repo, "rev-parse", "main"), self.git(self.repo, "rev-parse", "origin/main"))
		self.assertEqual(local, self.git(self.repo, "rev-parse", "local-only"))
		self.assertEqual(deleted, self.git(self.repo, "rev-parse", "deleted"))
		self.assertEqual(self.git(self.repo, "branch", "--show-current"), "main")
		self.assertFalse(self.git(self.repo, "stash", "list"))
		self.assertFalse((self.repo / "untracked").exists())
		self.assertEqual((self.repo / "cache").read_text(), "keep")
		self.assertTrue((nested / ".git").exists())
		self.assertEqual(nested_before, self.local_state(nested))

	def test_ignored_collision_only_when_upstream_needs_path(self):
		(self.repo / "cache").write_text("ignored")
		self.git(self.source, "switch", "indev")
		(self.source / "cache").write_text("inactive")
		self.git(self.source, "add", "-f", "cache")
		self.git(self.source, "commit", "-m", "inactive collision")
		self.git(self.source, "push", "origin", "indev")
		self.tool("reset", answer="y\n")
		self.assertEqual((self.repo / "cache").read_text(), "ignored")
		self.git(self.source, "switch", "main")
		(self.source / "cache").write_text("incoming")
		self.git(self.source, "add", "-f", "cache")
		self.git(self.source, "commit", "-m", "active collision")
		self.git(self.source, "push")
		out = self.tool("reset", answer="y\n")
		self.assertIn("Conflicting ignored files may be overwritten.", out)
		self.assertEqual((self.repo / "cache").read_text(), "incoming")
		(self.repo / "collision").write_text("untracked")
		self.advance_remote("main", "collision", "remote tracked")
		self.tool("reset", answer="y\n")
		self.assertEqual((self.repo / "collision").read_text(), "remote tracked")

	def test_invalid_and_unborn_repositories_abort_entire_preflight(self):
		self.dirty_fixture()
		broken = self.scan / "broken"
		(broken / ".git").mkdir(parents=True)
		before = self.snapshot()
		for kind in ("invalid", "unborn"):
			with self.subTest(kind=kind):
				if kind == "unborn":
					(broken / ".git").rmdir()
					self.git(broken, "init", "-b", "main")
				out = self.tool("reset", answer="y\n", expected=1)
				self.assertIn("Reset aborted", out)
				self.assertIn("Invalid Git repository" if kind == "invalid" else "HEAD does not reference a valid commit", out)
				self.assertNotIn("Remote refs", out)
				self.assertNotIn("Reset repositories?", out)
				self.assertEqual(before, self.snapshot())

	def test_stash_only_and_untracked_only_require_reset(self):
		self.git(self.repo, "config", "status.showUntrackedFiles", "no")
		for reason in ("stash", "untracked"):
			with self.subTest(reason=reason):
				if reason == "stash":
					self.stash()
				else:
					(self.repo / "new file").write_text("remove")
				before = self.local_state()
				out = self.tool("reset", answer="n\n")
				self.assertIn("[CANCELLED]", out)
				self.assertEqual(before, self.local_state())
				out = self.tool("reset", answer="y\n")
				self.assertIn("[CHANGED] Cleared 1 stash(es)" if reason == "stash" else "[CHANGED] Removed non-ignored untracked files", out)
				self.assertFalse(self.git(self.repo, "stash", "list"))
				self.assertFalse((self.repo / "new file").exists())

	def test_linked_worktrees_outside_and_inside_scan(self):
		external = self.base / "linked"
		self.git(self.repo, "worktree", "add", str(external), "indev")
		previous = self.git(external, "rev-parse", "HEAD")
		self.stash()
		(self.repo / "base").write_text("dirty main")
		before = self.local_state()
		self.advance_remote("indev", "indev-incoming")
		out = self.tool("reset", answer="y\n", expected=1)
		self.assertIn("checked out in another worktree", out)
		self.assertNotIn("Reset repositories?", out)
		self.assertEqual(before, self.local_state())
		self.assertEqual(previous, self.git(external, "rev-parse", "HEAD"))
		self.assertFalse((external / "indev-incoming").exists())
		linked = self.scan / "linked"
		self.git(self.repo, "worktree", "move", str(external), str(linked))
		(linked / "base").write_text("dirty indev")
		self.advance_remote("main", "main-incoming")
		self.remote_branch("feature")
		out = self.tool("reset", answer="y\n")
		self.assertIn("Repositories processed: 2", out)
		self.assertEqual(out.count("[CHANGED] Created feature"), 1)
		self.assertEqual(out.count("[CHANGED] Cleared 1 stash(es)"), 1)
		self.assertTrue((self.repo / "main-incoming").is_file())
		self.assertTrue((linked / "indev-incoming").is_file())
		self.assertEqual(self.git(self.repo, "branch", "--show-current"), "main")
		self.assertEqual(self.git(linked, "branch", "--show-current"), "indev")
		self.assertEqual((linked / "base").read_text(), "initial")

	def test_fetch_failure_aborts_all_pending_resets(self):
		self.dirty_fixture()
		second = self.scan / "second"
		self.clone(second)
		self.commit(second, "local-commit")
		(second / "base").write_text("stash in failing repo")
		self.git(second, "stash", "push", "-m", "preserve")
		(second / "base").write_text("tracked edit")
		(second / "untracked").write_text("keep")
		self.git(second, "remote", "set-url", "origin", str(self.base / "missing.git"))
		self.advance_remote("main", "incoming")
		before = self.local_state()
		second_before = self.local_state(second)
		out = self.tool("reset", answer="y\n", expected=1)
		self.assertIn("[ERROR] Fetch failed", out)
		self.assertIn("Reset aborted", out)
		self.assertNotIn("Reset repositories?", out)
		self.assertIn("[CHANGED] Remote refs", out)
		self.assertEqual(before, self.local_state())
		self.assertEqual(second_before, self.local_state(second))

	def test_unsafe_fetch_refspec_cannot_change_local_refs(self):
		self.advance_remote("indev", "incoming")
		self.git(self.repo, "config", "--add", "remote.origin.fetch", "+refs/heads/indev:refs/heads/indev")
		before = self.snapshot()
		for name in ("reset",):
			with self.subTest(tool=name):
				out = self.tool(name, answer="y\n", expected=1)
				self.assertIn("Unsafe fetch destination", out)
				self.assertNotIn("Reset repositories?", out)
				self.assertEqual(before, self.snapshot())

	def test_active_merge_is_reset_but_multistep_operation_is_skipped(self):
		head = self.git(self.repo, "rev-parse", "HEAD")
		git_dir = self.repo / ".git"
		(git_dir / "MERGE_HEAD").write_text(head + "\n")
		out = self.tool("reset", answer="y\n")
		self.assertIn("[CHANGED] Reset working tree", out)
		self.assertFalse((git_dir / "MERGE_HEAD").exists())
		(git_dir / "rebase-merge").mkdir()
		(self.repo / "base").write_text("work in progress")
		before = self.snapshot()
		out = self.tool("reset", answer="y\n")
		self.assertIn("[SKIP] Git operation in progress", out)
		self.assertNotIn("Reset repositories?", out)
		self.assertEqual(before, self.snapshot())

	def test_real_merge_conflict_and_diverged_branch_reset(self):
		self.git(self.repo, "switch", "-c", "side")
		self.commit(self.repo, "base", "side")
		side = self.git(self.repo, "rev-parse", "side")
		self.git(self.repo, "switch", "main")
		self.commit(self.repo, "base", "local")
		self.advance_remote("main", "base", "upstream")
		self.command(self.repo, "git", "merge", "--no-edit", "side", expected=1)
		out = self.tool("reset", answer="y\n")
		self.assertIn("(diverged: 1 ahead, 1 behind)", out)
		self.assertIn("[CHANGED] Reset working tree", out)
		self.assertEqual((self.repo / "base").read_text(), "upstream")
		self.assertEqual(self.git(self.repo, "rev-parse", "main"), self.git(self.repo, "rev-parse", "origin/main"))
		self.assertEqual(self.git(self.repo, "rev-parse", "side"), side)
		self.assertFalse((self.repo / ".git" / "MERGE_HEAD").exists())
		self.assertFalse(self.git(self.repo, "status", "--porcelain"))

	def test_plan_changed_while_waiting_aborts_before_reset(self):
		import threading
		(self.repo / "base").write_text("dirty")
		proc = subprocess.Popen(
			["bash", str(ROOT / "gman"), "--reset"], cwd=self.scan, env=self.env,
			stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT
		)
		data = bytearray()
		prompt = threading.Event()

		def read_output():
			while True:
				chunk = proc.stdout.read(1)
				if not chunk:
					break
				data.extend(chunk)
				if data.endswith(b"Reset repositories? [y/n]: "):
					prompt.set()

		reader = threading.Thread(target=read_output, daemon=True)
		reader.start()
		try:
			self.assertTrue(prompt.wait(10), "Reset prompt never appeared")
			(self.repo / "new after prompt").write_text("keep")
			before = self.local_state()
			proc.stdin.write(b"y\n")
			proc.stdin.flush()
			proc.stdin.close()
			self.assertEqual(proc.wait(timeout=10), 1)
			reader.join(timeout=5)
			self.assertIn(b"Reset plan changed", data)
			self.assertEqual(before, self.local_state())
		finally:
			if proc.poll() is None:
				proc.kill()
				proc.wait()
			reader.join(timeout=5)
			proc.stdout.close()
			if not proc.stdin.closed:
				proc.stdin.close()
			self.command_log.append("Interactive reset output:\n" + data.decode("utf-8", errors="replace"))

	def test_one_hard_reset_with_incoming_changes(self):
		(self.repo / "base").write_text("dirty")
		self.advance_remote("main", "incoming")
		before = self.git(self.repo, "reflog", "show", "--format=%gs").splitlines()
		out = self.tool("reset", answer="y\n")
		after = self.git(self.repo, "reflog", "show", "--format=%gs").splitlines()
		self.assertEqual(len(after), len(before) + 1)
		self.assertTrue(after[0].startswith("reset: moving to "))
		self.assertIn("Reset working tree and * main", out)
		self.assertEqual((self.repo / "base").read_text(), "initial")
		self.assertTrue((self.repo / "incoming").exists())

	def test_same_status_content_changes_aborted(self):
		import threading
		for kind in ("tracked", "staged", "untracked"):
			with self.subTest(kind=kind):
				self.git(self.repo, "reset", "--hard", "HEAD")
				self.git(self.repo, "clean", "-fd")
				path = self.repo / ("new file" if kind == "untracked" else "base")
				path.write_text("first")
				if kind == "staged":
					self.git(self.repo, "add", "base")
				proc = subprocess.Popen(["bash", str(ROOT / "gman"), "--rs"], cwd=self.scan, env=self.env,
					stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
				data = bytearray()
				prompt = threading.Event()
				def read_output():
					while True:
						chunk = proc.stdout.read(1)
						if not chunk:
							break
						data.extend(chunk)
						if data.endswith(b"Reset repositories? [y/n]: "):
							prompt.set()
				reader = threading.Thread(target=read_output, daemon=True)
				reader.start()
				try:
					self.assertTrue(prompt.wait(10))
					status_before = self.git(self.repo, "status", "--porcelain")
					path.write_text("other")
					if kind == "staged":
						self.git(self.repo, "add", "base")
					self.assertEqual(status_before, self.git(self.repo, "status", "--porcelain"))
					before = self.local_state()
					proc.stdin.write(b"y\n")
					proc.stdin.flush()
					proc.stdin.close()
					self.assertEqual(proc.wait(timeout=10), 1)
					reader.join(timeout=5)
					self.assertIn(b"Reset plan changed", data)
					self.assertEqual(before, self.local_state())
				finally:
					if proc.poll() is None:
						proc.kill()
						proc.wait()
					reader.join(timeout=5)
					proc.stdout.close()
					if not proc.stdin.closed:
						proc.stdin.close()
					self.command_log.append("Interactive reset output:\n" + data.decode("utf-8", errors="replace"))

	def test_new_untracked_file_during_reset_preserved(self):
		(self.repo / "base").write_text("dirty")
		(self.repo / "approved").write_text("delete only if safe")
		hook = self.repo / ".git" / "hooks" / "post-index-change"
		hook.write_text("#!/bin/sh\nprintf late > late-file\n")
		hook.chmod(0o755)
		out = self.tool("reset", answer="y\n", expected=1)
		self.assertIn("Untracked files changed during reset; cleanup skipped", out)
		self.assertEqual((self.repo / "late-file").read_text(), "late")
		self.assertEqual((self.repo / "approved").read_text(), "delete only if safe")




class StatusTests(GitFixture):
	def test_live_refs_stashes_worktrees_and_no_local_changes(self):
		self.remote_branches("feature/new", "alias-source", "collision", "deleted")
		self.git(self.repo, "fetch")
		self.git(self.repo, "branch", "--track", "alias", "origin/alias-source")
		self.git(self.repo, "branch", "--track", "deleted", "origin/deleted")
		self.git(self.repo, "branch", "collision")
		self.git(self.source, "push", "origin", "--delete", "deleted")
		self.git(self.repo, "fetch", "--prune")
		self.remote_branch("not-fetched")
		self.stash()
		self.git(self.repo, "config", "status.showUntrackedFiles", "no")
		(self.repo / "cache").write_text("ignored")
		(self.repo / "base").write_text("dirty")
		(self.repo / "untracked").write_text("new")
		before = self.local_state()
		out = self.tool("status")
		self.assertIn("[INFO] Remote only: origin/feature/new", out)
		self.assertIn("[INFO] Remote only: origin/collision", out)
		self.assertNotIn("[INFO] Remote only: origin/alias-source", out)
		self.assertNotIn("[INFO] Remote only: origin/HEAD", out)
		self.assertNotIn("[INFO] Remote only: origin/indev", out)
		self.assertIn("[INFO] Remote only: origin/not-fetched", out)
		self.assertIn("upstream branch missing", out)
		self.assertIn("[CHANGED] Working tree", out)
		self.assertIn("[INFO] 1 stash(es)", out)
		self.assertIn("?? untracked", out)
		self.assertIn(" M base", out)
		self.assertNotIn("?? cache", out)
		self.assertEqual(before, self.local_state())
		self.git(self.repo, "fetch")
		linked = self.scan / "linked"
		self.git(self.repo, "worktree", "add", str(linked), "indev")
		before = self.local_state(), self.local_state(linked)
		out = self.tool("status").replace("\\", "/")
		self.assertIn("[INFO] Remote only: origin/not-fetched", out)
		self.assertIn("=== ./linked ===", out)
		self.assertIn("* indev -> origin/indev", out)
		self.assertEqual(before, (self.local_state(), self.local_state(linked)))

	def test_ahead_behind_diverged_and_clean(self):
		self.remote_branches("behind", "diverged")
		self.git(self.repo, "fetch")
		for name in ("behind", "diverged"):
			self.git(self.repo, "branch", "--track", name, f"origin/{name}")
		self.commit(self.repo, "local-main")
		self.git(self.repo, "switch", "diverged")
		self.commit(self.repo, "local-diverged")
		self.git(self.repo, "switch", "main")
		self.advance_remote("behind", "remote-behind")
		self.advance_remote("diverged", "remote-diverged")
		self.git(self.repo, "fetch")
		out = self.tool("status")
		for label in (
			"[CHANGED] * main -> origin/main (1 ahead)",
			"[CHANGED]   behind -> origin/behind (1 behind)",
			"[CHANGED]   diverged -> origin/diverged (diverged: 1 ahead, 1 behind)",
			"[UNCHANGED]   indev -> origin/indev",
			"[UNCHANGED] Working tree"
		):
			self.assertIn(label, out)





class FailureTests(GitFixture):
	def test_fetch_failure_offline_status_and_safe_mutators(self):
		self.stash()
		(self.repo / "base").write_text("local edit")
		self.tool("status", fresh=False)
		self.remote.rename(self.base / "offline.git")
		before = self.local_state()
		for action in ("status", "reset"):
			with self.subTest(action=action):
				out = self.tool(action, answer="y\n", expected=1)
				self.assertIn("[ERROR] Fetch failed", out)
				self.assertIn("Fetching from remote", out)
				self.assertIn("Repositories failed:    1", out)
				self.assertNotIn("Reset repositories?", out)
				if action == "status":
					self.assertIn("Upstream refs may be stale; showing local status.", out)
					self.assertIn(" M base", out)
					self.assertIn("1 stash(es)", out)
				else:
					self.assertNotIn("[CHANGED] Reset", out)
				self.assertEqual(before, self.local_state())
				self.assertFalse(list(Path(self.env["GMAN_CACHE_DIR"]).glob("*.json")))

	def test_no_remotes_configured(self):
		self.git(self.repo, "remote", "remove", "origin")
		for action in ("status", "reset"):
			with self.subTest(action=action):
				out = self.tool(action, answer="y\n")
				self.assertIn("[INFO] No remotes configured", out)
				self.assertNotIn("Fetching from remote", out)
				self.assertNotIn("Reset repositories?", out)
				self.assertFalse(Path(self.env["GMAN_CACHE_DIR"]).exists())

	def test_corrupt_index_detected_before_fetch(self):
		index = self.repo / ".git" / "index"
		index.write_bytes(bytes(index.stat().st_size))
		before = self.snapshot()
		self.advance_remote("main", "incoming")
		out = self.tool("status", expected=1)
		self.assertIn("Cannot read Git index", out)
		self.assertIn("bad signature", out)
		self.assertNotIn("Fetching from remote", out)
		self.assertEqual(before, self.snapshot())
		out = self.tool("reset", answer="n\n")
		self.assertIn("Zero-filled Git metadata: index", out)
		self.assertIn("Repair and reset cancelled", out)
		self.assertNotIn("Fetching from remote", out)
		self.assertNotIn("Reset repositories?", out)
		self.assertEqual(before, self.snapshot())

	def test_zero_filled_branch_detected_before_fetch(self):
		ref = self.repo / ".git" / "refs" / "heads" / "main"
		ref.write_bytes(bytes(41))
		before = self.snapshot()
		out = self.tool("status", expected=1)
		self.assertIn("HEAD does not reference a valid commit", out)
		self.assertNotIn("Fetching from remote", out)
		self.assertEqual(before, self.snapshot())
		out = self.tool("reset", answer="n\n")
		self.assertIn("Zero-filled Git metadata: refs/heads/main", out)
		self.assertIn("Repair and reset cancelled", out)
		self.assertEqual(before, self.snapshot())

	def test_repair_index_and_orig_head_preserves_worktree(self):
		gitdir = self.repo / ".git"
		tip = self.git(self.repo, "rev-parse", "HEAD")
		self.git(self.repo, "reset", "--hard", tip)
		(self.repo / "base").write_text("local content")
		(self.repo / "untracked").write_text("keep")
		index = gitdir / "index"
		index.write_bytes(bytes(index.stat().st_size))
		(gitdir / "ORIG_HEAD").write_bytes(bytes(41))
		self.command(self.repo, "git", "hash-object", "-w", "--stdin", answer="dangling test blob")
		out = self.tool("rs", answer="y\nn\n")
		self.assertIn("Git metadata repaired; working files untouched", out)
		self.assertNotIn("dangling blob", out)
		self.assertIn("Reset cancelled", out)
		self.assertEqual(tip, self.git(self.repo, "rev-parse", "HEAD"))
		self.assertEqual(tip, self.git(self.repo, "rev-parse", "ORIG_HEAD"))
		self.assertEqual((self.repo / "base").read_text(), "local content")
		self.assertEqual((self.repo / "untracked").read_text(), "keep")
		self.git(self.repo, "fsck", "--full")
		backups = list(self.scan.glob(".gman-git-backup-*"))
		self.assertEqual(len(backups), 1)
		self.assertTrue(all(b == 0 for b in (backups[0] / "index").read_bytes()))
		self.assertEqual((backups[0] / "ORIG_HEAD").read_bytes(), bytes(41))
		self.assertFalse(list(self.scan.glob(".gman-git-repair-*")))
		# Retained metadata is not scanned as a working repository next time.
		out = self.tool("st", verbose=True)
		self.assertIn("Repositories processed: 1", out)
		self.assertNotIn(".gman-git-backup-", out)

	def test_repair_branch_index_orig_then_continue_reset(self):
		gitdir = self.repo / ".git"
		tip = self.git(self.repo, "rev-parse", "HEAD")
		self.git(self.repo, "reset", "--hard", tip)
		(self.repo / "base").write_text("local content")
		(gitdir / "index").write_bytes(bytes((gitdir / "index").stat().st_size))
		(gitdir / "refs/heads/main").write_bytes(bytes(41))
		(gitdir / "ORIG_HEAD").write_bytes(bytes(41))
		self.command(self.repo, "git", "hash-object", "-w", "--stdin", answer="dangling test blob")
		out = self.tool("rs", answer="y\ny\n", verbose=True)
		self.assertIn("Git metadata repaired; working files untouched", out)
		self.assertIn("dangling blob", out)
		self.assertIn("Reset working tree", out)
		self.assertEqual(tip, self.git(self.repo, "rev-parse", "HEAD"))
		self.assertEqual((self.repo / "base").read_text(), "initial")
		self.git(self.repo, "fsck", "--full")
		backup = next(self.scan.glob(".gman-git-backup-*"))
		self.assertEqual((backup / "refs/heads/main").read_bytes(), bytes(41))
		self.assertFalse(list(self.scan.glob(".gman-git-repair-*")))

	def test_repair_refuses_disagreeing_reflogs(self):
		gitdir = self.repo / ".git"
		log = gitdir / "logs/refs/heads/main"
		log.write_bytes(log.read_bytes() + b"malformed trailing log line\n")
		(gitdir / "refs/heads/main").write_bytes(bytes(41))
		before = self.snapshot()
		out = self.tool("rs", answer="y\n", expected=1)
		self.assertIn("reflogs do not establish the same latest commit", out)
		self.assertNotIn("Repair damaged Git metadata?", out)
		self.assertEqual(before, self.snapshot())
		self.assertFalse(list(self.scan.glob(".gman-git-*-*")))

	def test_repair_fails_on_unrecoverable_object_without_installing(self):
		gitdir = self.repo / ".git"
		self.commit(self.repo, "new-content", "unique blob content")
		blob = self.git(self.repo, "rev-parse", "HEAD:new-content")
		missing_object = gitdir / "objects" / blob[:2] / blob[2:]
		# Git writes loose objects read-only on Windows. The disposable
		# fixture must explicitly permit deletion to simulate corruption.
		missing_object.chmod(0o600)
		missing_object.unlink()
		(gitdir / "index").write_bytes(bytes((gitdir / "index").stat().st_size))
		before = self.snapshot()
		out = self.tool("rs", answer="y\n", expected=1)
		self.assertIn("repair verification failed; original preserved", out)
		self.assertNotIn("Fetching from remote", out)
		self.assertEqual(before, self.snapshot())
		self.assertFalse(list(self.scan.glob(".gman-git-*-*")))

	def test_repair_refuses_active_git_lock(self):
		gitdir = self.repo / ".git"
		(gitdir / "index").write_bytes(bytes((gitdir / "index").stat().st_size))
		(gitdir / "index.lock").write_bytes(b"pending")
		before = self.snapshot()
		out = self.tool("rs", answer="y\n", expected=1)
		self.assertIn("Git lock is present: index.lock", out)
		self.assertNotIn("Repair damaged Git metadata?", out)
		self.assertEqual(before, self.snapshot())

	def test_repair_orig_head_only_keeps_existing_index(self):
		gitdir = self.repo / ".git"
		# An unknown ORIG_HEAD is optional and can remain absent. A valid
		# index must not be reconstructed or lose its existing staged state.
		(self.repo / "base").write_text("staged")
		self.git(self.repo, "add", "base")
		index = (gitdir / "index").read_bytes()
		(gitdir / "ORIG_HEAD").write_bytes(bytes(41))
		out = self.tool("rs", answer="y\nn\n")
		self.assertIn("Zero-filled Git metadata: ORIG_HEAD", out)
		self.assertIn("Git metadata repaired", out)
		self.assertEqual(index, (gitdir / "index").read_bytes())
		self.assertEqual((self.repo / "base").read_text(), "staged")
		self.assertTrue(list(self.scan.glob(".gman-git-backup-*")))
		self.assertFalse(list(self.scan.glob(".gman-git-repair-*")))

	def test_repair_nested_repository_refuses_unsafe_backup_location(self):
		nested = self.repo / "nested"
		self.clone(nested)
		index = nested / ".git" / "index"
		index.write_bytes(bytes(index.stat().st_size))
		before = self.snapshot()
		out = self.tool("rs", answer="y\n", expected=1)
		self.assertIn("cannot keep a backup outside the enclosing working tree", out)
		self.assertNotIn("Repair damaged Git metadata?", out)
		self.assertEqual(before, self.snapshot())

	def test_fetch_preserves_index_fetch_head_and_local_refs(self):
		index = self.repo / ".git" / "index"
		fetch_head = self.repo / ".git" / "FETCH_HEAD"
		fetch_head.write_bytes(b"preserve existing fetch metadata\n")
		before = index.read_bytes(), fetch_head.read_bytes(), self.local_state()
		self.advance_remote("main", "incoming")
		out = self.tool("st", fresh=False)
		self.assertIn("[CHANGED] Remote refs", out)
		self.assertEqual(before, (index.read_bytes(), fetch_head.read_bytes(), self.local_state()))



class CacheTests(GitFixture):
	def records(self):
		return sorted(Path(self.env["GMAN_CACHE_DIR"]).glob("*.json"))

	def record(self):
		paths = self.records()
		self.assertEqual(len(paths), 1)
		return paths[0]

	def expire(self, record, age=301):
		data = json.loads(record.read_text())
		data["fetched_at"] = time.time() - age
		record.write_text(json.dumps(data))

	def test_shared_cache_and_fresh_local_state(self):
		self.advance_remote("main", "first")
		before = self.local_state()
		out = self.tool("status", fresh=False)
		self.assertIn("[INFO] Fetching from remote", out)
		self.assertIn("[CHANGED] Remote refs", out)
		self.assertIn("(1 behind)", out)
		self.assertEqual(before, self.local_state())
		record = self.record()
		metadata = json.loads(record.read_text())
		self.assertEqual(metadata["ttl_seconds"], 300)
		self.assertIn("repository", metadata)
		self.assertEqual(len(metadata["remote_refs_sha256"]), 64)
		original_record = record.read_bytes()
		self.advance_remote("main", "second")
		(self.repo / "base").write_text("dirty after status")
		before = self.local_state()
		out = self.tool("st", fresh=False)
		self.assertIn("[INFO] Using cached remote refs", out)
		self.assertIn(" M base", out)
		self.assertEqual(before, self.local_state())
		self.assertEqual(record.read_bytes(), original_record)
		out = self.tool("reset", answer="n\n", fresh=False)
		self.assertIn("[INFO] Fetching from remote", out)
		self.assertNotIn("Using cached remote refs", out)
		self.assertIn("(2 behind)", out)
		self.assertIn("[CANCELLED]", out)
		self.assertEqual(before, self.local_state())
		self.assertNotEqual(record.read_bytes(), original_record)
		self.git(self.repo, "restore", "base")
		out = self.tool("rs", answer="y\n", fresh=False)
		self.assertIn("[INFO] Fetching from remote", out)
		self.assertTrue((self.repo / "first").is_file())
		self.assertTrue((self.repo / "second").is_file())
		self.expire(record, age=30)
		self.assertIn("[INFO] Using cached remote refs", self.tool("st", fresh=False))
		self.expire(record)
		out = self.tool("status", fresh=False)
		self.assertIn("[INFO] Fetching from remote", out)
		self.assertIn("[UNCHANGED] Remote refs", out)
		self.assertGreater(json.loads(record.read_text())["fetched_at"], metadata["fetched_at"])

	def test_cache_invalidated_by_ref_and_config_changes(self):
		self.tool("status", fresh=False)
		record = self.record()
		self.advance_remote("main", "incoming")
		self.git(self.repo, "fetch")
		out = self.tool("status", fresh=False)
		self.assertIn("[UNCHANGED] Remote refs", out)
		self.assertNotIn("Using cached remote refs", out)
		self.git(self.repo, "merge", "--ff-only", "origin/main")
		self.commit(self.repo, "local-push")
		self.git(self.repo, "push", "origin", "main")
		out = self.tool("st", fresh=False)
		self.assertIn("[INFO] Fetching from remote", out)
		self.assertNotIn("Using cached remote refs", out)
		self.git(self.repo, "config", "remote.origin.tagOpt", "--no-tags")
		out = self.tool("status", fresh=False)
		self.assertIn("[UNCHANGED] Remote refs", out)
		self.git(self.repo, "config", "--add", "remote.origin.fetch", "+refs/heads/main:refs/heads/main")
		before = self.local_state()
		for action in ("status", "reset"):
			out = self.tool(action, answer="y\n", expected=1, fresh=False)
			self.assertIn("Unsafe fetch destination", out)
			self.assertNotIn("Using cached remote refs", out)
			self.assertEqual(before, self.local_state())
		self.assertTrue(record.is_file())

	def test_corrupt_expired_and_failed_cache_recovery(self):
		self.tool("status", fresh=False)
		record = self.record()
		for content in ("invalid json", "[]", '{"schema":1,"fetched_at":1e999}'):
			with self.subTest(content=content):
				record.write_text(content)
				out = self.tool("status", fresh=False)
				self.assertIn("[UNCHANGED] Remote refs", out)
				self.assertEqual(json.loads(record.read_text())["schema"], 1)
		self.expire(record, age=-60)
		self.assertIn("[UNCHANGED] Remote refs", self.tool("status", fresh=False))
		self.expire(record)
		self.remote.rename(self.base / "offline.git")
		before = self.local_state()
		out = self.tool("reset", answer="y\n", expected=1, fresh=False)
		self.assertIn("Fetch failed", out)
		self.assertNotIn("Reset repositories?", out)
		self.assertFalse(record.exists())
		self.assertEqual(before, self.local_state())
		(self.base / "offline.git").rename(self.remote)
		self.assertIn("[UNCHANGED] Remote refs", self.tool("status", fresh=False))
		self.assertTrue(record.exists())
		# A file instead of the cache directory must not break Git operations.
		unavailable = self.base / "not a directory"
		unavailable.write_text("not a cache")
		self.env["GMAN_CACHE_DIR"] = str(unavailable)
		out = self.tool("status", fresh=False)
		self.assertIn("[UNCHANGED] Remote refs", out)
		self.assertIn("Fetch cache could not be saved", out)
		self.assertEqual(unavailable.read_text(), "not a cache")

	def test_global_clear_cache_preserves_other_data(self):
		second = self.scan / "second"
		self.clone(second)
		self.tool("st", fresh=False)
		self.assertEqual(len(self.records()), 2)
		cache = Path(self.env["GMAN_CACHE_DIR"])
		corrupt = cache / ("a" * 64 + ".json")
		corrupt.write_text("invalid json")
		unrelated = cache / "unrelated.json"
		unrelated.write_text("preserve")
		nested = cache / ("b" * 64 + ".json")
		nested.mkdir()
		(nested / "data").write_text("preserve directory")
		regression = self.base / "git-tools-tests"
		regression.mkdir()
		(regression / "seed.json").write_text("preserve regression")
		self.env["GIT_TOOLS_TEST_CACHE"] = str(regression)
		before = self.snapshot(self.scan)
		empty = self.base / "outside repositories"
		empty.mkdir()
		# No Git executable on PATH: clearing still works from anywhere.
		old_path = self.env["PATH"]
		self.env["PATH"] = str(empty)
		try:
			out = self.command(empty, sys.executable, ROOT / "gman", "--cc")
			self.assertEqual(out.strip(), "[CHANGED] Cache cleared.")
			out = self.command(empty, sys.executable, ROOT / "gman", "--clear-cache")
			self.assertEqual(out.strip(), "[UNCHANGED] Cache is empty.")
		finally:
			self.env["PATH"] = old_path
		self.assertEqual(before, self.snapshot(self.scan))
		self.assertEqual(unrelated.read_text(), "preserve")
		self.assertEqual((nested / "data").read_text(), "preserve directory")
		self.assertEqual((regression / "seed.json").read_text(), "preserve regression")
		self.assertFalse(corrupt.exists())
		self.assertEqual(set(cache.iterdir()), {unrelated, nested})
		out = self.tool("st", fresh=False)
		self.assertEqual(out.count("[INFO] Fetching from remote"), 2)
		self.assertNotIn("Using cached remote refs", out)

	def test_clear_cache_missing_or_invalid_directory(self):
		out = self.tool("cc", fresh=False)
		self.assertEqual(out.strip(), "[UNCHANGED] Cache is empty.")
		path = Path(self.env["GMAN_CACHE_DIR"])
		self.assertFalse(path.exists())
		path.write_text("not a directory")
		out = self.tool("clear-cache", fresh=False, expected=1)
		self.assertIn("[ERROR] Cannot access cache:", out)
		self.assertEqual(path.read_text(), "not a directory")


	def test_cache_shared_by_worktrees_not_distinct_clones(self):
		linked = self.scan / "linked"
		self.git(self.repo, "worktree", "add", str(linked), "indev")
		second = self.scan / "second"
		self.clone(second)
		out = self.tool("status", fresh=False)
		self.assertEqual(out.count("[UNCHANGED] Remote refs"), 2)
		self.assertEqual(out.count("[INFO] Using cached remote refs"), 1)
		self.assertEqual(len(self.records()), 2)
		out = self.tool("reset", answer="y\n", fresh=False)
		self.assertEqual(out.count("[INFO] Fetching from remote"), 2)
		self.assertNotIn("Using cached remote refs", out)
		self.assertIn("Repositories processed: 3", out)
		self.assertEqual(len(self.records()), 2)


class FormatTests(CommandFixture):
	def repository(self, hash_format, ref_format):
		self.env.update(GIT_DEFAULT_HASH=hash_format, GIT_DEFAULT_REF_FORMAT=ref_format,
			GIT_DEFAULT_REF_STORAGE_FORMAT=ref_format)
		Path(self.env["GIT_CONFIG_GLOBAL"]).write_text("[safe]\n\tbareRepository = explicit\n")
		remote = self.base / "remote.git"
		source = self.base / "source"
		source.mkdir()
		self.git(self.base, "init", "--bare", "-b", "main", str(remote))
		self.git(source, "init", "-b", "main")
		if self.git(source, "rev-parse", "--show-object-format") != hash_format:
			self.skipTest("Git does not support requested object format")
		actual = self.git(source, "rev-parse", "--show-ref-format")
		if actual != ref_format and not (actual == "--show-ref-format" and ref_format == "files"):
			self.skipTest("Git does not support requested reference storage")
		(source / "tracked").write_text("initial")
		self.git(source, "add", "tracked")
		self.git(source, "commit", "-m", "Initial")
		self.git(source, "remote", "add", "origin", str(remote))
		self.git(source, "push", "-u", "origin", "main")
		repo = self.scan / "repo"
		self.git(self.scan, "clone", "--no-local", str(remote), str(repo))
		return repo, source, remote

	def verify_format(self, hash_format, ref_format):
		repo, source, remote = self.repository(hash_format, ref_format)
		tip = self.git(repo, "rev-parse", "HEAD")
		self.assertEqual(len(tip), 40 if hash_format == "sha1" else 64)
		# Status must ignore an implicitly discovered bare repository.
		out = self.tool("st", cwd=remote)
		self.assertIn("No Git repositories found", out)
		# Native root refs may not be represented by metadata files.
		for operation in ("CHERRY_PICK_HEAD", "REVERT_HEAD"):
			self.git(repo, "update-ref", operation, tip)
			if ref_format == "reftable":
				self.assertFalse((repo / ".git" / operation).exists())
			out = self.tool("st", cwd=repo)
			self.assertIn("operation", out.lower())
			out = self.tool("rs", cwd=repo, answer="y\n")
			self.command(repo, "git", "show-ref", "--exists", operation, expected=2)
			self.assertEqual(self.git(repo, "rev-parse", "HEAD"), tip)
		# Repair the damaged index without touching actual content; declining
		# the subsequent reset lets us examine the repaired repository.
		(repo / "tracked").write_text("preserved working content")
		index = repo / ".git" / "index"
		index.write_bytes(bytes(index.stat().st_size))
		out = self.tool("st", cwd=repo, expected=1)
		self.assertIn("Cannot read Git index", out)
		out = self.tool("rs", cwd=repo, answer="y\nn\n")
		self.assertIn("Git metadata repaired; working files untouched", out)
		self.assertEqual((repo / "tracked").read_text(), "preserved working content")
		self.assertEqual(self.git(repo, "rev-parse", "HEAD"), tip)
		self.assertEqual(self.git(repo, "symbolic-ref", "HEAD"), "refs/heads/main")
		self.git(repo, "fsck", "--full")
		self.assertEqual(len(list(repo.parent.glob(".gman-git-backup-*"))), 1)
		self.assertFalse(list(repo.parent.glob(".gman-git-repair-*")))
		# Normal upstream reset still works after repair.
		(source / "tracked").write_text("upstream change")
		self.git(source, "commit", "-am", "Update")
		self.git(source, "push")
		self.tool("rs", cwd=repo, answer="y\n")
		self.assertEqual((repo / "tracked").read_text(), "upstream change")

	def test_sha1_files(self):
		self.verify_format("sha1", "files")

	def test_sha256_files(self):
		self.verify_format("sha256", "files")

	def test_sha1_reftable(self):
		self.verify_format("sha1", "reftable")

	def test_sha256_reftable(self):
		self.verify_format("sha256", "reftable")

	def test_reftable_repair_refuses_active_operation(self):
		repo, _, _ = self.repository("sha256", "reftable")
		tip = self.git(repo, "rev-parse", "HEAD")
		self.git(repo, "update-ref", "CHERRY_PICK_HEAD", tip)
		index = repo / ".git" / "index"
		corrupt = bytes(index.stat().st_size)
		index.write_bytes(corrupt)
		out = self.tool("rs", cwd=repo, answer="y\n", expected=1)
		self.assertIn("unfinished Git operation", out)
		self.assertEqual(index.read_bytes(), corrupt)
		self.assertEqual(self.git(repo, "rev-parse", "CHERRY_PICK_HEAD"), tip)
		self.assertFalse(list(repo.parent.glob(".gman-git-backup-*")))

	def test_reftable_repair_refuses_corrupt_table(self):
		repo, _, _ = self.repository("sha1", "reftable")
		table = next((repo / ".git" / "reftable").glob("*.ref"))
		table.chmod(0o600)
		corrupt = bytes(table.stat().st_size)
		table.write_bytes(corrupt)
		index = repo / ".git" / "index"
		index_bytes = bytes(index.stat().st_size)
		index.write_bytes(index_bytes)
		out = self.tool("rs", cwd=repo, answer="y\n", expected=1)
		self.assertIn("automatic reference repair is not supported", out)
		self.assertEqual(table.read_bytes(), corrupt)
		self.assertEqual(index.read_bytes(), index_bytes)
		self.assertFalse(list(repo.parent.glob(".gman-git-backup-*")))

	def test_sha256_files_repair_zero_references(self):
		repo, _, _ = self.repository("sha256", "files")
		tip = self.git(repo, "rev-parse", "HEAD")
		self.git(repo, "reset", "--hard", tip)
		directory = repo / ".git"
		for name in ("index", "ORIG_HEAD", "refs/heads/main"):
			path = directory / name
			path.write_bytes(bytes(path.stat().st_size))
		(repo / "tracked").write_text("keep")
		out = self.tool("rs", cwd=repo, answer="y\nn\n")
		self.assertIn("Git metadata repaired; working files untouched", out)
		self.assertEqual(self.git(repo, "rev-parse", "HEAD"), tip)
		self.assertEqual(self.git(repo, "rev-parse", "ORIG_HEAD"), tip)
		self.assertEqual((repo / "tracked").read_text(), "keep")
		self.git(repo, "fsck", "--full")

	def test_reftable_logical_operation_change_aborts_reset(self):
		import threading
		repo, _, _ = self.repository("sha256", "reftable")
		first = self.git(repo, "rev-parse", "HEAD")
		self.git(repo, "commit", "--allow-empty", "-m", "New commit")
		second = self.git(repo, "rev-parse", "HEAD")
		self.git(repo, "update-ref", "CHERRY_PICK_HEAD", first)
		proc = subprocess.Popen(
			["bash", str(ROOT / "gman"), "--reset"], cwd=repo, env=self.env,
			stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.STDOUT
		)
		data = bytearray()
		prompt = threading.Event()
		def read_output():
			while True:
				chunk = proc.stdout.read(1)
				if not chunk:
					break
				data.extend(chunk)
				if data.endswith(b"Reset repositories? [y/n]: "):
					prompt.set()

		reader = threading.Thread(target=read_output, daemon=True)
		reader.start()
		try:
			self.assertTrue(prompt.wait(10), "Reset prompt never appeared")
			self.git(repo, "update-ref", "CHERRY_PICK_HEAD", second, first)
			proc.stdin.write(b"y\n")
			proc.stdin.flush()
			proc.stdin.close()
			self.assertEqual(proc.wait(timeout=10), 1)
			reader.join(timeout=5)
			self.assertIn(b"Reset plan changed", data)
			self.assertEqual(self.git(repo, "rev-parse", "HEAD"), second)
			self.assertEqual(self.git(repo, "rev-parse", "CHERRY_PICK_HEAD"), second)
		finally:
			if proc.poll() is None:
				proc.kill()
				proc.wait()
			reader.join(timeout=5)
			proc.stdout.close()
			if not proc.stdin.closed:
				proc.stdin.close()
			self.command_log.append("Interactive reset output:\n" + data.decode("utf-8", errors="replace"))

	def test_reftable_corrupt_header_blocks_fetch_and_reset(self):
		repo, _, _ = self.repository("sha1", "reftable")
		table = next((repo / ".git" / "reftable").glob("*.ref"))
		table.chmod(0o600)
		original = table.read_bytes()
		corrupt = bytes(4) + original[4:]
		table.write_bytes(corrupt)
		# Git 2.56 can report empty status and refs on a damaged table.
		# GMan must never interpret that as authorization to fetch/reset.
		index = (repo / ".git" / "index").read_bytes()
		for action in ("st", "rs"):
			out = self.tool(action, cwd=repo, answer="y\n", expected=1)
			self.assertNotIn("Fetching from remote", out)
			self.assertNotIn("Reset repositories?", out)
			self.assertEqual(table.read_bytes(), corrupt)
			self.assertEqual((repo / ".git" / "index").read_bytes(), index)
			self.assertEqual((repo / "tracked").read_text(), "initial")
		self.assertFalse(list(repo.parent.glob(".gman-git-backup-*")))


if __name__ == "__main__":
	suite = unittest.TestSuite()
	loader = unittest.TestLoader()
	for group in (SharedCommandTests, SharedTests, StatusTests, ResetTests, FailureTests, CacheTests, FormatTests):
		suite.addTests(loader.loadTestsFromTestCase(group))
	sys.exit(0 if CompactRunner().run(suite).wasSuccessful() else 1)
