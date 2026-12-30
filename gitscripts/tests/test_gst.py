import unittest
from test_all import CompactRunner, GitFixture


class GstTests(GitFixture):
	def test_cached_remote_only_and_no_writes(self):
		for name in ("feature/new", "alias-source", "collision", "deleted"):
			self.remote_branch(name)
		self.git(self.repo, "fetch")
		self.git(self.repo, "branch", "--track", "alias", "origin/alias-source")
		self.git(self.repo, "branch", "--track", "deleted", "origin/deleted")
		self.git(self.repo, "branch", "collision")
		self.git(self.source, "push", "origin", "--delete", "deleted")
		self.git(self.repo, "fetch", "--prune")
		self.remote_branch("not-fetched")
		(self.repo / "base").write_text("dirty")
		(self.repo / "untracked").write_text("new")
		before = self.snapshot()
		out = self.tool("gst")
		self.assertIn("[INFO] Remote only: origin/feature/new", out)
		self.assertIn("[INFO] Remote only: origin/collision", out)
		self.assertNotIn("[INFO] Remote only: origin/alias-source", out)
		self.assertNotIn("[INFO] Remote only: origin/HEAD", out)
		self.assertNotIn("[INFO] Remote only: origin/indev", out)
		self.assertNotIn("not-fetched", out)
		self.assertIn("upstream branch missing", out)
		self.assertIn("[CHANGED] Working tree", out)
		self.assertEqual(before, self.snapshot())
		self.git(self.repo, "fetch")
		before = self.snapshot()
		self.assertIn("[INFO] Remote only: origin/not-fetched", self.tool("gst"))
		self.assertEqual(before, self.snapshot())

	def test_ahead_behind_diverged_and_clean(self):
		self.remote_branch("behind")
		self.remote_branch("diverged")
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
		out = self.tool("gst")
		for label in (
			"[CHANGED] * main -> origin/main (1 ahead)",
			"[CHANGED]   behind -> origin/behind (1 behind)",
			"[CHANGED]   diverged -> origin/diverged (diverged: 1 ahead, 1 behind)",
			"[UNCHANGED]   indev -> origin/indev",
			"[UNCHANGED] Working tree"
		):
			self.assertIn(label, out)

	def test_detached_head_and_corrupt_repository(self):
		self.git(self.repo, "switch", "--detach")
		before = self.snapshot()
		self.assertIn("Detached HEAD", self.tool("gst"))
		self.assertEqual(before, self.snapshot())
		(self.repo / ".git" / "HEAD").write_text("broken\n")
		out = self.tool("gst", expected=1)
		self.assertIn("Repositories failed:    1", out)

	def test_linked_worktree_git_file(self):
		linked = self.scan / "linked"
		self.git(self.repo, "worktree", "add", str(linked), "indev")
		before = self.snapshot(self.scan)
		out = self.tool("gst").replace("\\", "/")
		self.assertIn("=== ./linked ===", out)
		self.assertIn("* indev -> origin/indev", out)
		self.assertEqual(before, self.snapshot(self.scan))


if __name__ == "__main__":
	unittest.main(testRunner=CompactRunner)
