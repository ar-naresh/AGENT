import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from pavilion.retrieval import MAX_CANDIDATES, MAX_REPLY_BYTES, MAX_RESULTS
from pavilion.workspace import MAX_FILE_BYTES, Workspace, WorkspaceError, git, git_bytes


class RetrievalTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.repo = Path(tmp.name)
        git(cls.repo, "init", "-q")
        files = {
            "a_caller.py": "parse_csv(data)\n",
            "source.py": "# Source\ndef parse_csv(data):\n    return data\n",
            "app.ts": "export function downloadHTTPReport() {}\n",
            "docs.md": "பதிவு நேரம்\nCaf\u00e9\n",
            "incident.md": "A guide to times",
            ".env": "privateFixture",
            "secrets.json": "privateFixture",
            "token.py": "privateFixture\n" + "nvapi-" + "q" * 20,
            "binary.txt": "privateFixture\0",
            "oversized.txt": "privateFixture" + "a" * MAX_FILE_BYTES,
        }
        for name, value in files.items():
            (cls.repo / name).write_bytes(value.encode())
        git(cls.repo, "add", "-f", ".")
        git(cls.repo, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.test", "commit", "-qm", "Initial")
        cls.snapshot = Workspace(cls.repo, revision=git(cls.repo, "rev-parse", "HEAD").strip())

    def test_definition_beats_earlier_caller_and_batches_blob_reads(self):
        with patch("pavilion.retrieval.git_bytes", wraps=git_bytes) as invoke:
            result = self.snapshot.find_context("Where is parseCSV defined?")
        self.assertEqual(invoke.call_count, 2)
        self.assertEqual(result["matches"][0], {
            "path": "source.py", "kind": "definition", "line": 2, "text": "def parse_csv(data):",
        })
        self.assertEqual(result["matches"][1]["kind"], "reference")
        self.assertTrue(result["partial"])

    def test_languages_and_file_paths(self):
        for query, path, kind in [
            ("download_http_report", "app.ts", "definition"),
            ("நேரம்", "docs.md", "reference"),
            ("CAFE\u0301", "docs.md", "reference"),
            ("incident", "incident.md", "path"),
        ]:
            with self.subTest(query=query):
                hit = self.snapshot.find_context(query)["matches"][0]
                self.assertEqual((hit["path"], hit["kind"]), (path, kind))

    def test_exclusions_and_invalid_queries(self):
        for workspace in (self.snapshot, Workspace(self.repo)):
            self.assertEqual(workspace.find_context("privateFixture")["matches"], [])
            for query in ("", "\n  ", 123, "!" * 5, "a" * 513):
                with self.assertRaises(WorkspaceError):
                    workspace.find_context(query)

    def test_code_reads_current_tracked_content_without_leaking_into_snapshot(self):
        workspace = Workspace(self.repo)
        path = self.repo / "source.py"
        before = path.read_bytes()
        self.addCleanup(path.write_bytes, before)
        path.write_bytes(b"def worktree_only(): pass\n")
        self.assertEqual(workspace.find_context("worktree_only")["matches"][0]["line"], 1)
        self.assertEqual(self.snapshot.find_context("worktree_only")["matches"], [])
        path.write_bytes(before)
        self.assertEqual(workspace.find_context("worktree_only")["matches"], [])

    def test_larger_repository_shortlist_and_reply_bounds(self):
        with tempfile.TemporaryDirectory() as directory:
            repo = Path(directory)
            git(repo, "init", "-q")
            for i in range(MAX_CANDIDATES + 8):
                (repo / f"file{i:03}.py").write_text("common = '" + "🌐" * 190 + "'\n", encoding="utf-8")
            (repo / "z.py").write_text("def unique_symbol(): pass\n", encoding="utf-8")
            git(repo, "add", ".")
            git(repo, "-c", "user.name=Fixture", "-c", "user.email=fixture@example.test", "commit", "-qm", "Large")
            for workspace in (Workspace(repo, "HEAD"), Workspace(repo)):
                result = workspace.find_context("uniqueSymbol")
                self.assertEqual(result["matches"][0]["path"], "z.py")
                self.assertLessEqual(result["scanned"], MAX_CANDIDATES)
                self.assertTrue(result["partial"])
                common = workspace.find_context("common")
                self.assertGreater(len(common["matches"]), 0)
                self.assertLessEqual(len(common["matches"]), MAX_RESULTS)
                self.assertLessEqual(len(json.dumps(common, ensure_ascii=False).encode()), MAX_REPLY_BYTES)
