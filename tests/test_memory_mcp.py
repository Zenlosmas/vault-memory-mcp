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
