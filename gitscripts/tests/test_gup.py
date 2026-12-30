import unittest
from test_all import CompactRunner, GitFixture


class GupTests(GitFixture):
	def test_changed_and_unchanged_output(self):
		out = self.tool("gup", answer="y\n")
		self.assertIn("[UNCHANGED] Remote refs", out)
		self.assertIn("[UNCHANGED] main -> origin/main", out)
		self.assertNotIn("[CHANGED]", out)
		self.advance_remote("main", "incoming-change")
		out = self.tool("gup", answer="y\n")
		self.assertIn("[CHANGED] Remote refs", out)
		self.assertIn("[CHANGED] Updated main -> origin/main", out)
		self.assertIn("[UNCHANGED] indev -> origin/indev", out)
		out = self.tool("gup", answer="y\n")
		self.assertIn("[UNCHANGED] Remote refs", out)
		self.assertIn("[UNCHANGED] main -> origin/main", out)

	def test_fast_forward_discovery_and_stash_preservation(self):
		stash = self.stash()
		(self.repo / "untracked").write_text("keep")
		(self.repo / "cache").write_text("ignored")
		self.advance_remote("main", "remote-main")
		self.advance_remote("indev", "remote-indev")
		self.remote_branch("feature/new")
		out = self.tool("gup")
		self.assertIn("[CHANGED] Created feature/new -> origin/feature/new", out)
		self.assertIn("stash(es) preserved", out)
		for branch in ("main", "indev", "feature/new"):
			self.assertEqual(self.git(self.repo, "rev-parse", branch), self.git(self.repo, "rev-parse", f"origin/{branch}"))
		self.assertEqual(self.git(self.repo, "rev-parse", "feature/new@{upstream}"), self.git(self.repo, "rev-parse", "origin/feature/new"))
		self.assertEqual(self.git(self.repo, "rev-parse", "refs/stash"), stash)
		self.assertEqual(self.git(self.repo, "branch", "--show-current"), "main")
		self.assertEqual((self.repo / "untracked").read_text(), "keep")
		self.assertEqual((self.repo / "cache").read_text(), "ignored")

	def test_dirty_tracked_changes_skip_before_fetch(self):
		self.advance_remote("main", "remote-main")
		self.git(self.repo, "config", "merge.autostash", "true")
		for mode in ("unstaged", "staged", "staged-addition", "staged-deletion"):
			with self.subTest(mode=mode):
				self.git(self.repo, "reset", "--hard", "HEAD")
				if mode == "staged-addition":
					(self.repo / "new").write_text("new")
					self.git(self.repo, "add", "new")
				elif mode == "staged-deletion":
					self.git(self.repo, "rm", "base")
				else:
					(self.repo / "base").write_text(mode)
					if mode == "staged":
						self.git(self.repo, "add", "base")
				before = self.snapshot()
				out = self.tool("gup")
				self.assertIn("Uncommitted tracked changes", out)
				self.assertNotIn("Remote refs", out)
				self.assertEqual(before, self.snapshot())

	def test_local_ahead_and_divergence(self):
		self.commit(self.repo, "local-main")
		self.git(self.repo, "switch", "indev")
		self.commit(self.repo, "local-indev")
		self.git(self.repo, "switch", "main")
		main = self.git(self.repo, "rev-parse", "main")
		indev = self.git(self.repo, "rev-parse", "indev")
		self.advance_remote("indev", "remote-indev")
		out = self.tool("gup", expected=1)
		self.assertIn("[UNCHANGED] main -> origin/main (1 local commit(s) ahead)", out)
		self.assertIn("diverged:", out)
		self.assertEqual(main, self.git(self.repo, "rev-parse", "main"))
		self.assertEqual(indev, self.git(self.repo, "rev-parse", "indev"))

	def test_local_only_deleted_and_ambiguous_names(self):
		for name in ("deleted", "alias-source"):
			self.remote_branch(name)
		self.git(self.repo, "fetch")
		self.git(self.repo, "branch", "--track", "deleted", "origin/deleted")
		self.git(self.repo, "branch", "--track", "alias", "origin/alias-source")
		self.git(self.repo, "branch", "collision")
		self.git(self.repo, "branch", "prefix")
		self.git(self.repo, "branch", "local-only")
		heads = {name: self.git(self.repo, "rev-parse", name) for name in ("deleted", "collision", "prefix", "local-only")}
		self.git(self.source, "push", "origin", "--delete", "deleted")
		for name in ("collision", "prefix/child", "ambiguous"):
			self.remote_branch(name)
		other = self.base / "other.git"
		self.git(self.base, "init", "--bare", "-b", "main", str(other))
		self.git(self.source, "push", str(other), "ambiguous")
		self.git(self.repo, "remote", "add", "other", str(other))
		out = self.tool("gup")
		self.assertIn("upstream branch missing", out)
		self.assertIn("local-only has no configured upstream", out)
		self.assertIn("collision already exists locally", out)
		self.assertIn("prefix/child conflicts", out)
		self.assertIn("ambiguous has multiple upstream candidates", out)
		for name, commit in heads.items():
			self.assertEqual(commit, self.git(self.repo, "rev-parse", name))
		self.assertFalse({"HEAD", "ambiguous", "alias-source", "prefix/child"} & self.branch_names())

	def test_untracked_and_ignored_conflicts_are_not_overwritten(self):
		self.git(self.repo, "config", "merge.autostash", "true")
		for path in ("untracked", "cache"):
			with self.subTest(path=path):
				(self.repo / path).write_text("my data")
				self.git(self.source, "switch", "main")
				(self.source / path).write_text("incoming")
				self.git(self.source, "add", "-f", path)
				self.git(self.source, "commit", "-m", path)
				self.git(self.source, "push")
				self.tool("gup", expected=1)
				self.assertEqual((self.repo / path).read_text(), "my data")
				self.assertFalse(self.git(self.repo, "stash", "list"))
				(self.repo / path).unlink()
				self.tool("gup")

	def test_fetch_failure_preserves_work(self):
		stash = self.stash()
		self.git(self.repo, "remote", "set-url", "origin", str(self.base / "missing.git"))
		head = self.git(self.repo, "rev-parse", "HEAD")
		self.tool("gup", expected=1)
		self.assertEqual(stash, self.git(self.repo, "rev-parse", "refs/stash"))
		self.assertEqual(head, self.git(self.repo, "rev-parse", "HEAD"))

	def test_linked_worktree_branch_is_not_updated(self):
		linked = self.base / "linked"
		self.git(self.repo, "worktree", "add", str(linked), "indev")
		previous = self.git(linked, "rev-parse", "HEAD")
		self.advance_remote("indev", "new-indev")
		self.tool("gup", expected=1)
		self.assertEqual(previous, self.git(linked, "rev-parse", "HEAD"))
		self.assertFalse((linked / "new-indev").exists())


if __name__ == "__main__":
	unittest.main(testRunner=CompactRunner)
