# vault-memory-mcp

[![tests](https://github.com/Zenlosmas/vault-memory-mcp/actions/workflows/tests.yml/badge.svg)](https://github.com/Zenlosmas/vault-memory-mcp/actions/workflows/tests.yml) ![Python](https://img.shields.io/badge/python-stdlib%20only-blue) ![License: MIT](https://img.shields.io/badge/license-MIT-green)

Shared long-term memory for AI agents, stored in a plain Markdown vault.

I use several AI clients side by side: Claude Code writes code, desktop and editor clients answer questions, and an orchestrator agent is being connected. Each of them used to start from zero. This MCP server gives them the same memory: what the current state is, what was decided and why, and what is still open. The memory lives in a folder of Markdown notes that I can also read and edit in Obsidian.

```
Claude Code ─┐
Claude Desktop ─┤   MCP (stdio)            ┌─ system/state.md      current state
Cursor / VS Code ─┼──► memory-mcp ──► brain ──┼─ system/decisions.md  append-only log
Scripts (HTTP) ─┘   one rule source        ├─ inbox/todos.md       open work
                                           └─ projects/*.md        knowledge
```

## Why it is built this way

- **No dependencies.** Python standard library plus bash and ripgrep. No vector DB, no embeddings, no API key. The server idles at about 18 MB RSS (measured on macOS), so several clients can run side by side on an 8 GB laptop.
- **Token budgets instead of "load everything".** Search returns at most N lines with file and line number, and reads are capped at 400 lines. Agents search first and then read only what they need.
- **One rule source.** The path guard that decides what an agent may see lives only in `brain`. The MCP server calls `brain`, so the CLI and MCP can never drift apart. It rejects path traversal, the archive, attachments, `.env` files and keys. It checks the real file on disk, so a different spelling (`.ENV`) or a symlink does not get around it.
- **Humans stay in control.** Decisions are append-only. `brain save` refuses to commit when something that looks like an API key is staged.

## What it looks like

An agent starts a session with `memory_state` (here via the CLI on the example vault):

```
$ BRAIN_VAULT=$PWD/example-vault ./brain state
══════ STATE ══════
# State

## Demo App
- **Goal:** first paying user.
- **Next step:** freeze MVP scope, then ship onboarding.

══════ OPEN TO-DOS ══════
  · Write onboarding copy
  · Add a landing page
```

The path guard refuses what an agent should never see:

```
$ ./brain read ".env"
denied: on the never-load list (.env)
$ ./brain read "../README.md"
denied: outside the vault
$ ./brain read "archive/old-idea.md"
denied: on the never-load list (archive/old-idea.md)
```

## Tools

| Tool | What it does |
|---|---|
| `memory_state` | Current state and open to-dos. Agents call it first. |
| `memory_search` | Budgeted full-text search with file and line. |
| `memory_read` | Reads one note (guarded, max 400 lines). |
| `memory_decision` | Appends a dated decision with its reason. |
| `memory_todo` | Adds an open to-do. |

## Quick start

```bash
brew install ripgrep          # or apt install ripgrep
git clone https://github.com/Zenlosmas/vault-memory-mcp && cd vault-memory-mcp
BRAIN_VAULT=$PWD/example-vault ./brain state
```

Add it to Claude Code:

```bash
claude mcp add memory -e BRAIN_VAULT=/path/to/your/vault -- python3 /path/to/vault-memory-mcp/memory-mcp
```

Any other MCP client uses the same command. For scripts and workflow tools, run `python3 memory-mcp --http` and `POST /tool/memory_search` with `{"query": "..."}`. It listens on 127.0.0.1 only.

For assistants in the cloud or on the phone that cannot start a local process, see [remote/](remote/README.md).

Folder names are configurable with `BRAIN_SYSTEM_DIR`, `BRAIN_TODO_FILE`, `BRAIN_DAILY_DIR` and `BRAIN_DENY`.

## Tests

```bash
python3 -m unittest discover tests
```

The tests talk to the server over stdio exactly like an MCP client does. They cover the handshake, malformed messages, search, reads, the path guard (traversal, archive, `.env`, upper/lower case, symlinks) and the write tools, all on a throwaway copy of `example-vault/`.

## Background

This is the generic version of the memory layer of my personal "agentic OS", which is still work in progress. I built it with Claude Code. My real vault stays private, and this repo ships with a small example vault instead.

MIT License
