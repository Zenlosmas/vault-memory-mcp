# Remote endpoint

For assistants that run in a vendor's cloud (Meta Muse and other phone apps) and cannot start a local process. One Vercel Python function reads a private GitHub repo and offers four tools: `vault_files`, `vault_read`, `vault_search`, `vault_add`.

Everything the assistant reads goes to its vendor. Share as little as is useful.

- Only the paths in `VAULT_READ` can be read. If it is empty, nothing can.
- `vault_add` only appends to `VAULT_INBOX`. Nothing can be edited or deleted.
- Every request needs `Authorization: Bearer <MCP_KEY>`. Without a key of at least 32 characters the endpoint refuses all requests.

## Setup

1. Create a fine-grained GitHub token for the vault repo only, with **Contents: read and write**.
2. Import this repo in Vercel with **Root Directory** `remote`.
3. Set the environment variables, then deploy:

| Variable | Example |
|---|---|
| `GITHUB_REPO` | `you/your-vault` |
| `GITHUB_TOKEN` | the token from step 1 |
| `MCP_KEY` | output of `openssl rand -hex 32` |
| `VAULT_READ` | one path per line, folders end in `/`: `inbox/todos.md` |
| `VAULT_INBOX` | `inbox/phone.md` |
| `VAULT_BRANCH`, `VAULT_TZ` | `main`, `Europe/Berlin` (optional) |

4. Add `https://<project>.vercel.app/api/mcp` as a custom connector (streamable HTTP, bearer token).

To cut access, delete the GitHub token or change `MCP_KEY` and redeploy.
