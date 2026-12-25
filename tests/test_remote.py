"""Talks to remote/api/mcp.py over HTTP, with a fake GitHub behind it."""

import base64
import json
import os
import sys
import threading
import unittest
import urllib.error
import urllib.parse
import urllib.request
from http.server import BaseHTTPRequestHandler, HTTPServer
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "remote", "api"))
import mcp  # noqa: E402

KEY = "k" * 40


class FakeGitHub(BaseHTTPRequestHandler):
    files: dict = {}
    conflicts = 0

    def send(self, code, body):
        data = body.encode() if isinstance(body, str) else json.dumps(body).encode()
        self.send_response(code)
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def name(self):
        return urllib.parse.unquote(self.path.split("?")[0]).split("/contents/")[-1]

    def do_GET(self):
        if "/git/trees/" in self.path:
            return self.send(200, {"tree": [{"path": p, "type": "blob"} for p in self.files]})
        text = self.files.get(self.name())
        if text is None:
            return self.send(404, {})
        if "raw" in self.headers["Accept"]:
            return self.send(200, text)
        self.send(200, {"content": base64.encodebytes(text.encode()).decode(), "sha": str(hash(text))})

    def do_PUT(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        old = self.files.get(self.name())
        if FakeGitHub.conflicts:
            FakeGitHub.conflicts -= 1
            self.files[self.name()] = (old or "") + "- from elsewhere\n"
            return self.send(409, {})
        if old is not None and body.get("sha") != str(hash(old)):
            return self.send(409, {})
        self.files[self.name()] = base64.b64decode(body["content"]).decode()
        self.send(200, {})

    def log_message(self, *args):
        pass


class QuietHandler(mcp.handler):
    def log_message(self, *args):
        pass


def serve(cls):
    server = HTTPServer(("127.0.0.1", 0), cls)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    return server, f"http://127.0.0.1:{server.server_port}"


class RemoteTest(unittest.TestCase):
    def setUp(self):
        FakeGitHub.conflicts = 0
        FakeGitHub.files = {
            "01 Inbox/To-Dos.md": "# To-dos\n- [ ] Müll rausbringen\n- [x] alt\n",
            "wiki/a.md": "Alpha\n",
            "wiki/.env.md": "hidden\n",
            "wiki/pic.png": "binary",
            "private/diary.md": "Müll secret\n",
        }
        github, api = serve(FakeGitHub)
        server, self.url = serve(QuietHandler)
        for s in (github, server):
            self.addCleanup(s.server_close)
            self.addCleanup(s.shutdown)
        patch = mock.patch.dict(os.environ, {
            "GITHUB_API": api, "GITHUB_REPO": "o/r", "GITHUB_TOKEN": "t", "MCP_KEY": KEY,
            "VAULT_READ": "01 Inbox/To-Dos.md\nwiki/", "VAULT_INBOX": "01 Inbox/Phone.md",
            "no_proxy": "127.0.0.1", "NO_PROXY": "127.0.0.1",
        })
        patch.start()
        self.addCleanup(patch.stop)

    def post(self, body, key=KEY):
        data = body if isinstance(body, bytes) else json.dumps(body).encode()
        request = urllib.request.Request(self.url, data=data, headers={"Authorization": f"Bearer {key}"})
        try:
            with urllib.request.urlopen(request) as response:
                raw = response.read()
                return response.status, json.loads(raw) if raw else None
        except urllib.error.HTTPError as error:
            with error:
                return error.code, json.loads(error.read())

    def tool(self, name, **args):
        _, reply = self.post({"jsonrpc": "2.0", "id": 1, "method": "tools/call",
                              "params": {"name": name, "arguments": args}})
        return not reply["result"]["isError"], reply["result"]["content"][0]["text"]

    def test_handshake(self):
        status, reply = self.post({"jsonrpc": "2.0", "id": 0, "method": "initialize",
                                   "params": {"protocolVersion": "2025-03-26"}})
        self.assertEqual((status, reply["result"]["protocolVersion"]), (200, "2025-03-26"))
        self.assertEqual(self.post({"jsonrpc": "2.0", "method": "notifications/initialized"}), (202, None))
        _, reply = self.post({"jsonrpc": "2.0", "id": 2, "method": "tools/list"})
        self.assertEqual(len(reply["result"]["tools"]), 4)

    def test_needs_the_key(self):
        ping = {"jsonrpc": "2.0", "id": 1, "method": "ping"}
        self.assertEqual(self.post(ping, key="wrong")[0], 401)
        for weak in ("", "short"):
            with mock.patch.dict(os.environ, {"MCP_KEY": weak}):
                self.assertEqual(self.post(ping, key=weak)[0], 401)

    def test_malformed_messages(self):
        self.assertEqual(self.post(b"{nope")[0], 400)
        self.assertEqual(self.post([1])[1]["error"]["code"], -32600)
        self.assertEqual(self.post(b"x" * (mcp.MAX_BODY + 1))[0], 413)
        self.assertFalse(self.tool("nope")[0])

    def test_reads_only_shared_notes(self):
        self.assertIn("Müll rausbringen", self.tool("vault_read", path="01 Inbox/To-Dos.md")[1])
        self.assertEqual(self.tool("vault_files")[1].splitlines(), ["01 Inbox/To-Dos.md", "wiki/a.md"])
        for path in ("private/diary.md", "wiki/../private/diary.md", "wiki/.env.md", "wiki/pic.png",
                     "/private/diary.md", "wiki//a.md", "01 inbox/to-dos.md"):
            self.assertEqual(self.tool("vault_read", path=path), (False, "denied: this file is not shared"), path)

    def test_nothing_shared_by_default(self):
        with mock.patch.dict(os.environ, {"VAULT_READ": ""}):
            self.assertIn("nothing", self.tool("vault_files")[1])
            self.assertFalse(self.tool("vault_read", path="wiki/a.md")[0])
            self.assertEqual(self.tool("vault_search", query="Alpha")[1], "no matches")

    def test_read_pages(self):
        ok, text = self.tool("vault_read", path="01 Inbox/To-Dos.md", start=2, lines=1)
        self.assertTrue(ok)
        self.assertIn("lines 2-2 of 3, continue with start=3", text)

    def test_search_stays_inside_shared_notes(self):
        self.assertEqual(self.tool("vault_search", query="MÜLL")[1],
                         "01 Inbox/To-Dos.md:2: - [ ] Müll rausbringen")

    def test_add_appends_one_line(self):
        self.assertTrue(self.tool("vault_add", text="Milch\n# kaufen", kind="todo")[0])
        self.assertTrue(self.tool("vault_add", text="Idee")[0])
        lines = FakeGitHub.files["01 Inbox/Phone.md"].splitlines()
        self.assertEqual(len(lines), 4)
        self.assertTrue(lines[2].startswith("- [ ] Milch # kaufen ("))
        self.assertTrue(lines[3].endswith(": Idee"))

    def test_add_keeps_a_concurrent_write(self):
        FakeGitHub.conflicts = 1
        self.assertTrue(self.tool("vault_add", text="Idee")[0])
        self.assertIn("from elsewhere", FakeGitHub.files["01 Inbox/Phone.md"])
        self.assertIn("Idee", FakeGitHub.files["01 Inbox/Phone.md"])

    def test_add_refuses_keys(self):
        self.assertFalse(self.tool("vault_add", text="ghp_" + "a" * 36)[0])
        self.assertNotIn("01 Inbox/Phone.md", FakeGitHub.files)


if __name__ == "__main__":
    unittest.main()
