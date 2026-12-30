import os
import signal
import subprocess
import unittest
from test_all import CompactRunner, GitFixture, ROOT


class GrsTests(GitFixture):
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

	def test_changed_and_unchanged_output(self):
		out = self.tool("grs", answer="y\n")
		self.assertIn("[UNCHANGED] Remote refs", out)
		self.assertIn("[UNCHANGED] main -> origin/main", out)
		self.assertNotIn("[CHANGED]", out)
		self.advance_remote("main", "incoming-change")
		out = self.tool("grs", answer="y\n")
		self.assertIn("[CHANGED] Remote refs", out)
		self.assertIn("[CHANGED] Reset main -> origin/main", out)
		self.assertIn("[UNCHANGED] indev -> origin/indev", out)
		out = self.tool("grs", answer="y\n")
		self.assertIn("[UNCHANGED] Remote refs", out)
		self.assertIn("[UNCHANGED] main -> origin/main", out)

	def test_confirmation_and_no_fetch_on_decline(self):
		self.dirty_fixture()
		self.advance_remote("main", "incoming")
		before = self.snapshot()
		for answer in ("\n", "n\n", "", "Y\nyes\nN\n y\ny \nn\n"):
			with self.subTest(answer=answer):
				out = self.tool("grs", answer=answer)
				self.assertIn("1 out of 1 projects have local changes", out)
				self.assertIn("indev: 1 local commit(s)", out)
				self.assertIn("1 stash(es)", out)
				self.assertIn("Reset repositories? [y/n]: ", out)
				self.assertNotIn("(default: n)", out)
				self.assertIn("[CANCELLED]", out)
				self.assertNotIn("Remote refs", out)
				if answer.startswith("Y"):
					self.assertEqual(out.count("[WARNING] Enter y or n."), 5)
				self.assertEqual(before, self.snapshot())

	def test_clean_still_requires_confirmation(self):
		before = self.snapshot()
		out = self.tool("grs", answer="\n")
		self.assertIn("0 out of 1 projects have local changes", out)
		self.assertIn("[CANCELLED]", out)
		self.assertEqual(before, self.snapshot())

	@unittest.skipUnless(os.name == "posix", "POSIX pseudo-terminal required")
	def test_underlined_default_and_interrupt(self):
		import errno
		import pty
		import select
		import time
		before = self.snapshot()
		master, slave = pty.openpty()
		proc = subprocess.Popen(
			["bash", str(ROOT / "grs" / "grs")], cwd=self.scan, env=self.env,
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
			self.assertEqual(before, self.snapshot())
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
					f"Interactive command: bash {ROOT / 'grs' / 'grs'}\nDirectory: {self.scan}\n"
					f"Exit status: {proc.returncode}\nTerminal output:\n"
					+ data.decode("utf-8", errors="replace")
				)
				os.close(master)

	def test_approved_reset_branch_discovery_and_cleanup(self):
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
		nested = self.repo / "nested"
		nested.mkdir()
		self.git(nested, "init", "-b", "main")
		self.commit(nested, "data")
		out = self.tool("grs", answer="invalid\ny\n")
		self.assertIn("[WARNING] Enter y or n.", out)
		self.assertIn("[CHANGED] Reset tracked working tree", out)
		self.assertIn("[CHANGED] Cleared 1 stash(es)", out)
		self.assertIn("[CHANGED] Removed non-ignored untracked files", out)
		self.assertIn("[CHANGED] Created new/branch", out)
		self.assertIn("upstream branch missing", out)
		self.assertEqual(self.git(self.repo, "rev-parse", "indev"), self.git(self.repo, "rev-parse", "origin/indev"))
		self.assertEqual(self.git(self.repo, "rev-parse", "main"), self.git(self.repo, "rev-parse", "origin/main"))
		self.assertEqual(local, self.git(self.repo, "rev-parse", "local-only"))
		self.assertEqual(deleted, self.git(self.repo, "rev-parse", "deleted"))
		self.assertEqual(self.git(self.repo, "branch", "--show-current"), "main")
		self.assertFalse(self.git(self.repo, "stash", "list"))
		self.assertFalse((self.repo / "untracked").exists())
		self.assertEqual((self.repo / "cache").read_text(), "keep")
		self.assertTrue((nested / ".git").exists())

	def test_ignored_collision_only_when_upstream_needs_path(self):
		(self.repo / "cache").write_text("ignored")
		self.git(self.source, "switch", "indev")
		(self.source / "cache").write_text("inactive")
		self.git(self.source, "add", "-f", "cache")
		self.git(self.source, "commit", "-m", "inactive collision")
		self.git(self.source, "push", "origin", "indev")
		self.tool("grs", answer="y\n")
		self.assertEqual((self.repo / "cache").read_text(), "ignored")
		self.git(self.source, "switch", "main")
		(self.source / "cache").write_text("incoming")
		self.git(self.source, "add", "-f", "cache")
		self.git(self.source, "commit", "-m", "active collision")
		self.git(self.source, "push")
		self.tool("grs", answer="y\n")
		self.assertEqual((self.repo / "cache").read_text(), "incoming")
		(self.repo / "collision").write_text("untracked")
		self.advance_remote("main", "collision", "remote tracked")
		self.tool("grs", answer="y\n")
		self.assertEqual((self.repo / "collision").read_text(), "remote tracked")

	def test_invalid_repository_aborts_entire_preflight(self):
		self.dirty_fixture()
		(self.scan / "broken" / ".git").mkdir(parents=True)
		before = self.snapshot()
		out = self.tool("grs", answer="y\n", expected=1)
		self.assertIn("Reset aborted", out)
		self.assertNotIn("Remote refs", out)
		self.assertEqual(before, self.snapshot())

	def test_fetch_failure_prevents_reset_and_stash_clear(self):
		self.dirty_fixture()
		self.git(self.repo, "remote", "set-url", "origin", str(self.base / "missing.git"))
		stash = self.git(self.repo, "rev-parse", "refs/stash")
		indev = self.git(self.repo, "rev-parse", "indev")
		self.tool("grs", answer="y\n", expected=1)
		self.assertEqual(stash, self.git(self.repo, "rev-parse", "refs/stash"))
		self.assertEqual(indev, self.git(self.repo, "rev-parse", "indev"))
		self.assertEqual((self.repo / "base").read_text(), "unstaged")
		self.assertTrue((self.repo / "untracked").exists())

	def test_linked_worktree_branch_is_not_force_reset(self):
		linked = self.base / "linked"
		self.git(self.repo, "worktree", "add", str(linked), "indev")
		previous = self.git(linked, "rev-parse", "HEAD")
		self.advance_remote("indev", "new-indev")
		self.tool("grs", answer="y\n", expected=1)
		self.assertEqual(previous, self.git(linked, "rev-parse", "HEAD"))
		self.assertFalse((linked / "new-indev").exists())


	def test_unborn_repository_aborts_entire_preflight(self):
		self.dirty_fixture()
		unborn = self.scan / "unborn"
		unborn.mkdir()
		self.git(unborn, "init", "-b", "main")
		before = self.snapshot()
		out = self.tool("grs", answer="y\n", expected=1)
		self.assertIn("HEAD does not reference a valid commit", out)
		self.assertIn("Reset aborted", out)
		self.assertEqual(before, self.snapshot())


if __name__ == "__main__":
	unittest.main(testRunner=CompactRunner)
