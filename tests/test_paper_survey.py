"""Offline tests for repos.py."""

from __future__ import annotations

import unittest

import repos


class TestRepos(unittest.TestCase):
    def test_slug(self):
        self.assertEqual(repos.slug("https://github.com/a-b/c.d/tree/main"), "a-b/c.d")
        self.assertEqual(repos.slug("owner/repo"), "owner/repo")
        self.assertEqual(repos.slug("https://github.com/owner/repo.git"), "owner/repo")
        self.assertIsNone(repos.slug("https://github.com/orgs/x"))

    def test_hf_row_and_link_detection(self):
        info = {
            "likes": 1536,
            "downloads": 1411161,
            "lastModified": "2024-01-02T00:00:00Z",
        }
        r = repos.hf_row("Qwen/Qwen3.5-35B-A3B", info, 365, "2026-10-18")
        self.assertIn("1,536 likes", r)
        self.assertIn("**stale**", r)
        self.assertEqual(
            repos._HF.search(
                "https://huggingface.co/Qwen/Qwen3.5-35B-A3B/tree/main"
            ).group(1),
            "Qwen/Qwen3.5-35B-A3B",
        )
        self.assertIsNone(
            repos._HF.search("https://huggingface.co/datasets/nvidia/SPEED-Bench")
        )

    def test_row_flags_stale_archived_moved(self):
        info = {
            "full_name": "new/name",
            "stargazers_count": 1234,
            "pushed_at": "2024-01-01T00:00:00Z",
            "archived": True,
        }
        r = repos.row("old/name", info, 365, "2026-10-18")
        self.assertIn("**archived**", r)
        self.assertIn("**stale**", r)
        self.assertIn("moved to new/name", r)
        self.assertIn("1,234", r)


if __name__ == "__main__":
    unittest.main()
