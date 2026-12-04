# Recapz MCP server (T24b)

Status: implemented as described. The Claude Desktop steps (section 4) were written from
the public docs and not tried against a Claude Desktop install.

## 1. What it is

An MCP (Model Context Protocol) server inside the Recapz API, at `/mcp`. Claude Code or
Claude Desktop connects to it with a personal access token and can then search your
meetings, read recaps and transcripts, list follow-ups and documents, and ask Recapz a
question with citations, without leaving the chat.

- Read only: no tool creates, changes or deletes anything. (Ask records AI usage for the
  cost report, like the Ask page; it does not save a conversation.)
- Per user: a token acts as the person who created it, in the organization it was
  created in. Tools call the same service functions as the REST API, so they see what
  that person sees in the app: every meeting of the organization, their own documents and
  the documents shared with the organization, never another user's private documents and
  never another organization.
- Transport: MCP streamable HTTP, stateless, JSON responses (official Python SDK, package
  `mcp`). Every request carries the token, so revoking a token takes effect at once.

## 2. Create a token

1. Sign in to Recapz, open the organization menu (top of the left rail), choose
   **Access tokens**.
2. Enter a name (for example "Claude Code on my laptop"), pick an expiry (30 days, 90
   days or never) and choose **Create token**.
3. Copy the token now. It starts with `rcz_` and is shown only once; Recapz stores only a
   hash. If you lose it, revoke it and create a new one.
4. **Revoke** a token in the same page when you stop using it or think it leaked. The
   list shows when each token was last used.

API: `GET/POST /api/v1/me/tokens`, `DELETE /api/v1/me/tokens/{id}` (see
`05-api-contract.md`).

## 3. Connect Claude Code

```bash
claude mcp add --transport http recapz http://localhost:8000/mcp \
  --header "Authorization: Bearer <token>"
```

Use the URL of your API instead of `localhost:8000` when it runs elsewhere. Check with
`claude mcp list` or `/mcp` inside Claude Code, then try "Find my meetings about the
launch".

### Scopes: user, project, local

`claude mcp add --scope <scope>` decides where the entry is stored:

| Scope | Stored in | Who gets it | Use for |
|---|---|---|---|
| `local` (default) | `~/.claude.json`, under the current project | only you, only this project | trying it out; the token stays on your machine |
| `user` | `~/.claude.json` | only you, every project | a personal Recapz you use everywhere |
| `project` | `.mcp.json` at the repository root | everyone who clones the repo | a shared setup; must not hold a token |

For `project` scope never write the token into `.mcp.json`. Each person sets their own
token in an environment variable and the file refers to it. An example is in
`docs/recapz/examples/.mcp.json` (it is under `docs` on purpose: copy it to the
repository root of the project that should use Recapz, not of this repository):

```json
{
  "mcpServers": {
    "recapz": {
      "type": "http",
      "url": "http://localhost:8000/mcp",
      "headers": { "Authorization": "Bearer ${RECAPZ_TOKEN}" }
    }
  }
}
```

```bash
export RECAPZ_TOKEN=<token>   # in your shell profile, never in the repository
```

Claude Code asks for approval before it uses a project-scoped server for the first time.

## 4. Connect Claude Desktop

Claude Desktop starts local servers from `claude_desktop_config.json` (Settings,
Developer, Edit Config). The simplest way to reach an HTTP server with a header is the
`mcp-remote` bridge (needs Node.js):

```json
{
  "mcpServers": {
    "recapz": {
      "command": "npx",
      "args": [
        "-y",
        "mcp-remote",
        "http://localhost:8000/mcp",
        "--allow-http",
        "--header",
        "Authorization:${RECAPZ_AUTH}"
      ],
      "env": { "RECAPZ_AUTH": "Bearer <token>" }
    }
  }
}
```

`--allow-http` is only needed for a plain `http://` URL such as localhost; use HTTPS in
any shared deployment. Restart Claude Desktop after saving. The config file holds your
token, so keep it private.

## 5. Tools

All tools are read only and return JSON. Ids come from the search tools.

| Tool | Input | Returns |
|---|---|---|
| `search_meetings` | `query?` (words in the title), `status?` (`processing`, `ready`, `incomplete`), `limit` (1 to 50, default 10) | `meetings`: `id`, `title`, `date`, `language`, `status`, newest first |
| `get_meeting` | `meeting_id` | `id`, `title`, `date`, `language`, `status`, `participants`, `summary`, `key_points`, `chapters`, `follow_ups` |
| `get_transcript` | `meeting_id`, `start_ms?`, `end_ms?` (keep segments overlapping the range), `max_segments` (1 to 500, default 200) | `segments`: `speaker`, `start_ms`, `text`; `truncated` |
| `list_follow_ups` | `scope` (`mine` default, `everyone`), `done` (default `false`: open items), `limit` (1 to 100, default 20) | `follow_ups` with `text`, owner, `at_ms`, `state`, `meeting_id`, `meeting_title` |
| `search_knowledge` | `query`, `limit` (1 to 20, default 8) | `hits`: passages from meetings and from documents you may see, each with citation info (`type`, `meeting_id`, `meeting_title`, `at_ms` or `document_id`, `document_title`, `page`, `locator`) and a `snippet`. Hybrid text and vector search, no LLM call |
| `ask` | `question` | `answer` and `citations` (same fields as above). Runs the Ask pipeline with the configured LLM provider and returns the whole answer. Shares the per-user Ask rate limit (30 a minute by default); over it, the tool returns an error with the seconds to wait |
| `list_documents` | `scope` (`all` default, `mine`, `shared`), `limit` (1 to 100, default 20) | `documents`: `id`, `title`, `filename`, `visibility`, `status`, `owner`, `is_owner` |

Errors (unknown meeting, provider down) come back as a tool error with a short message.
Transcripts and recaps are sent to the AI client you connect, so connect only clients you
trust with that content.

## 6. Security notes

- Tokens are random (`rcz_` plus 32 random bytes), shown once, stored as SHA-256 hashes
  and never logged. Treat one like a password.
- A token works only on `/mcp`. It cannot call the REST API, so it cannot create more
  tokens or change anything.
- A token stops working when it is revoked, when it expires, or when its owner is no
  longer a member of the organization. The check runs on every request.
- Prefer an expiry (30 or 90 days) and one token per client, so a lost laptop means
  revoking one entry.
- Use HTTPS when the API is not on localhost. The MCP endpoint skips the SDK's DNS
  rebinding check because it never uses cookies; authentication is the bearer token only.
- Proposals, not built: per-token read scopes, rate limits per token, an audit log entry
  for each token use.
