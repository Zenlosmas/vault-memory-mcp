"""End-to-end tests: talk to memory-mcp over stdio exactly like an MCP client.

Run: python3 -m unittest discover tests
"""

import json
import os
import shutil
import subprocess
import tempfile
import unittest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
SERVER = os.path.join(ROOT, "memory-mcp")
EXAMPLE = os.path.join(ROOT, "example-vault")


class MemoryMcpTest(unittest.TestCase):
    def setUp(self):
        # Work on a copy so write tools never touch the committed fixtures.
        self.tmp = tempfile.mkdtemp()
        self.vault = os.path.join(self.tmp, "vault")
        shutil.copytree(EXAMPLE, self.vault)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def rpc(self, *messages):
        """Send JSON-RPC messages, return responses keyed by id."""
        stdin = "".join(json.dumps(m) + "\n" for m in messages)
        proc = subprocess.run(
            ["python3", SERVER],
            input=stdin,
            capture_output=True,
            text=True,
            timeout=20,
            env=dict(os.environ, BRAIN_VAULT=self.vault),
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return {r["id"]: r for r in map(json.loads, proc.stdout.splitlines())}

    def call(self, name, **arguments):
        res = self.rpc({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                        "params": {"name": name, "arguments": arguments}})[1]["result"]
        return res["isError"], res["content"][0]["text"]

    def test_initialize_and_list_tools(self):
        out = self.rpc(
            {"jsonrpc": "2.0", "id": 1, "method": "initialize",
             "params": {"protocolVersion": "2025-06-18"}},
            {"jsonrpc": "2.0", "method": "notifications/initialized"},
            {"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        )
        self.assertEqual(out[1]["result"]["protocolVersion"], "2025-06-18")
        names = {t["name"] for t in out[2]["result"]["tools"]}
        self.assertEqual(names, {"memory_state", "memory_search", "memory_read",
                                 "memory_decision", "memory_todo"})

    def test_state_shows_open_todos_only(self):
        err, text = self.call("memory_state")
        self.assertFalse(err)
        self.assertIn("first paying user", text)
        self.assertIn("Write onboarding copy", text)
        self.assertNotIn("Set up the vault", text)

    def test_search_finds_note_with_line(self):
        err, text = self.call("memory_search", query="onboarding")
        self.assertFalse(err)
        self.assertIn("projects/demo-app.md", text)

    def test_search_skips_archive(self):
        err, text = self.call("memory_search", query="archived")
        self.assertNotIn("old-idea", text)

    def test_read_note(self):
        err, text = self.call("memory_read", path="projects/demo-app.md", lines=3)
        self.assertFalse(err)
        self.assertIn("habit tracker", text)

    def test_guard_blocks_archive_secrets_and_escape(self):
        # A real file right next to the vault: path traversal must not reach it.
        with open(os.path.join(self.tmp, "outside.md"), "w") as f:
            f.write("private")
        for path in ("archive/old-idea.md", ".env", "../outside.md",
                     os.path.join(self.tmp, "outside.md")):
            with self.subTest(path=path):
                err, text = self.call("memory_read", path=path)
                self.assertTrue(err)
                self.assertIn("denied", text)

    def test_guard_ignores_case(self):
        # On case-insensitive file systems (macOS default) these open the denied
        # files; elsewhere they do not exist. Neither may return content.
        for path in ("ARCHIVE/old-idea.md", ".ENV", "Archive/OLD-IDEA.md"):
            with self.subTest(path=path):
                err, text = self.call("memory_read", path=path)
                self.assertTrue(err)
                self.assertNotIn("not-a-real-key", text)
                self.assertNotIn("archived", text)

    def test_guard_ignores_unicode_case_folding(self):
        # APFS also treats U+017F (long s) as "s": ".ob\u017fidian" is ".obsidian".
        os.mkdir(os.path.join(self.vault, ".obsidian"))
        with open(os.path.join(self.vault, ".obsidian/app.md"), "w") as f:
            f.write("private")
        err, text = self.call("memory_read", path=".ob\u017fidian/app.md")
        self.assertTrue(err)
        self.assertNotIn("private", text)

    def test_guard_denies_mixed_case_folder_names(self):
        # The folder itself may be called "Archive"; the rule still applies.
        os.rename(os.path.join(self.vault, "archive"), os.path.join(self.vault, "Archive-tmp"))
        os.rename(os.path.join(self.vault, "Archive-tmp"), os.path.join(self.vault, "Archive"))
        self.assertTrue(self.call("memory_read", path="Archive/old-idea.md")[0])
        self.assertNotIn("old-idea", self.call("memory_search", query="archived")[1])

    def test_search_skips_nested_denied_folders(self):
        os.makedirs(os.path.join(self.vault, "projects/archive"))
        with open(os.path.join(self.vault, "projects/archive/x.md"), "w") as f:
            f.write("nestedsecret")
        self.assertNotIn("x.md", self.call("memory_search", query="nestedsecret")[1])

    def test_guard_resolves_symlinks(self):
        outside = os.path.join(self.tmp, "outside.md")
        with open(outside, "w") as f:
            f.write("private")
        links = {"abs.md": outside, "rel.md": "../../outside.md", "chain.md": "abs.md",
                 "env.md": "../.env", "loop.md": "loop.md"}
        for name, target in links.items():
            os.symlink(target, os.path.join(self.vault, "projects", name))
        os.symlink(self.tmp, os.path.join(self.vault, "projects/dir"))
        for path in [f"projects/{n}" for n in links] + ["projects/dir/outside.md"]:
            with self.subTest(path=path):
                err, text = self.call("memory_read", path=path)
                self.assertTrue(err)
                self.assertNotIn("private", text)
                self.assertNotIn("not-a-real-key", text)

    def test_symlink_inside_vault_still_works(self):
        os.symlink("demo-app.md", os.path.join(self.vault, "projects/alias.md"))
        err, text = self.call("memory_read", path="projects/alias.md")
        self.assertFalse(err)
        self.assertIn("habit tracker", text)

    def test_entries_stay_on_one_line(self):
        # Real newlines and the two characters backslash-n must not forge entries.
        for text in ("real\n- forged", "real\r- forged", "real\\n- forged"):
            with self.subTest(text=text):
                self.assertFalse(self.call("memory_decision", text=text)[0])
                self.assertFalse(self.call("memory_todo", text=text)[0])
        for path in ("system/decisions.md", "inbox/todos.md"):
            with open(os.path.join(self.vault, path), newline="") as f:
                for line in f.read().replace("\r", "\n").split("\n"):
                    self.assertFalse(line.startswith("- forged"), path)

    def test_malformed_messages_do_not_stop_the_server(self):
        bad = [[], 1, "x", None,
               {"jsonrpc": "2.0", "id": 2, "method": "tools/call", "params": []},
               {"jsonrpc": "2.0", "id": 3, "method": "tools/call",
                "params": {"name": "memory_search", "arguments": ["x"]}},
               {"jsonrpc": "2.0", "id": 4, "method": "tools/call",
                "params": {"name": "memory_search", "arguments": {"query": 5}}},
               {"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {"name": ["x"]}}]
        out = self.rpc(*bad, {"jsonrpc": "2.0", "id": 9, "method": "ping"})
        self.assertEqual(out[9]["result"], {})
        self.assertEqual(out[None]["error"]["code"], -32600)
        self.assertTrue(out[5]["result"]["isError"])

    def test_decision_and_todo_are_appended(self):
        self.assertFalse(self.call("memory_decision", text="Ship on Fridays.")[0])
        self.assertFalse(self.call("memory_todo", text="Call first user")[0])
        with open(os.path.join(self.vault, "system/decisions.md")) as f:
            self.assertIn("Ship on Fridays.", f.read())
        with open(os.path.join(self.vault, "inbox/todos.md")) as f:
            todos = f.read()
        self.assertIn("- [ ] Call first user", todos)
        self.assertLess(todos.index("Call first user"), todos.index("## Done"))

    def test_unknown_method_is_a_jsonrpc_error(self):
        out = self.rpc({"jsonrpc": "2.0", "id": 7, "method": "nope"})
        self.assertEqual(out[7]["error"]["code"], -32601)


if __name__ == "__main__":
    unittest.main()
