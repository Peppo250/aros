# Using AROS from Claude, ChatGPT and other AI assistants (MCP)

AROS ships an [MCP](https://modelcontextprotocol.io) server, `src/mcp/aros_mcp.py`. With it, any
MCP-capable assistant can start research runs, follow their progress and read the finished,
sourced dossiers.

It is a thin adapter over the AROS HTTP API: it works with any AROS deployment, local or hosted,
and it only needs `mcp`, `httpx` and `uvicorn` (`src/mcp/requirements.txt`).

## Who writes the dossier

AROS always collects, ranks and grades the evidence. The analysis itself (landscape, gaps,
novelty, patent opportunities, final report) can be written by any of three models:

| Writer | How | Needs |
|---|---|---|
| **The connected assistant** (`writer="assistant"`, default) | AROS hands each stage to the MCP client (`get_synthesis_task`); the assistant writes it and submits it (`submit_synthesis`); AROS holds it to the same quality standard as its own model | Nothing on the AROS side: the user's own ChatGPT or Claude does the writing |
| **AROS with a hosted model** (`writer="aros"`) | AROS's backend writes every stage with its configured model | An API key on the backend (`AROS_LLM=anthropic:claude-sonnet-5-5`, `openai:...`, ...) |
| **AROS with a local model** (`writer="aros"`) | Same, with a local model | `AROS_LLM=ollama:<model>` and enough RAM/GPU |

In assistant mode, a submission that misses the standard comes back with the exact problems
(missing section, template filler, too short, no named evidence, copied from an earlier stage)
so the assistant can fix it. The third submission for a stage is accepted but graded down, so a
run always finishes. Over plain HTTP, the same flow is `POST /research/start {"mode": "client"}`,
then `GET /research-runs/{id}/synthesis/next` and `POST /research-runs/{id}/synthesis/{stage}`.
`AROS_DEFAULT_MODE` sets the backend default (`server`), and `AROS_MCP_DEFAULT_WRITER` sets the MCP
default (`assistant`).

## Tools

| Tool | What it does |
|---|---|
| `research_topic(topic, writer="assistant", wait_seconds=0)` | Starts a run and returns a `run_id` immediately (collection takes a few minutes) |
| `get_synthesis_task(run_id)` | Assistant mode: the next stage to write, with prompts, evidence, output fields and the quality standard |
| `submit_synthesis(run_id, stage, sections, model?)` | Assistant mode: submit a stage; returns accepted, or the problems to fix |
| `wait_for_research(run_id, max_wait_seconds=45)` | Waits up to 50 s and returns progress; call again until `finished` |
| `get_research_status(run_id)` | Status and stages, without waiting |
| `get_research_report(run_id)` | The dossier as Markdown: summary, landscape, gaps, novelty, patents, roadmap, grade, sources |
| `get_research_evidence(run_id, source_type?, limit?)` | Collected sources (paper, citation, repository, patent, dataset, trend) |
| `get_research_quality(run_id)` | Quality grade, per-stage scores and every issue found |
| `list_research(query?, limit?)` | Earlier runs, filtered by topic |
| `resume_research(run_id)` | Retries a failed run, reusing the stages that finished |
| `search(query)` / `fetch(id)` | Searches and reads finished dossiers, in the two-tool shape ChatGPT uses for knowledge connectors and deep research |

Tools are annotated (read-only vs. starts work), and the server sends usage instructions to the
client: the workflow, citing sources, and treating fetched web text as data.

## Two ways to connect

| | **Local (stdio)** | **Remote (Streamable HTTP)** |
|---|---|---|
| For | Claude Desktop, Claude Code, Cursor, any local MCP client | ChatGPT, claude.ai, Claude/ChatGPT on mobile, API-based agents |
| Runs | on the user's machine, launched by the client | on a server, reached at `https://<host>/mcp` |
| Start | `python src/mcp/aros_mcp.py` | `python src/mcp/aros_mcp.py --transport http --host 0.0.0.0 --port 8765` |

Both need `AROS_API_URL` to point at the AROS backend (default `http://localhost:8000`), plus
`AROS_API_KEY` if the backend has one.

### Claude Desktop

Add to `claude_desktop_config.json` (Settings → Developer → Edit config):

```json
{
  "mcpServers": {
    "aros": {
      "command": "python",
      "args": ["/path/to/aros/src/mcp/aros_mcp.py"],
      "env": { "AROS_API_URL": "http://localhost:8000" }
    }
  }
}
```

Use the Python that has `src/mcp/requirements.txt` installed (for example the backend venv).

### Claude Code

```bash
# local
claude mcp add aros -e AROS_API_URL=http://localhost:8000 -- python /path/to/aros/src/mcp/aros_mcp.py
# remote
claude mcp add --transport http aros https://aros.example.com/mcp --header "Authorization: Bearer $AROS_MCP_TOKEN"
```

### ChatGPT and claude.ai (remote connectors)

Both add a connector by URL, so the server must be reachable over **public HTTPS**:

1. Run the HTTP transport where AROS can reach it: `docker compose --profile app up -d --build`
   starts the backend and the MCP server on port 8765. Alternatively run it directly with the command above.
2. Give it an HTTPS URL: deploy it behind your reverse proxy, or for a quick trial use a tunnel
   (`cloudflared tunnel --url http://localhost:8765`, `ngrok http 8765`).
3. Set `AROS_MCP_ALLOWED_HOSTS=<your public hostname>`. DNS-rebinding protection rejects other
   `Host` headers.
4. Add the connector:
   * **ChatGPT**: in Settings, open the apps/connectors section, enable developer mode, and create
     a connector with the URL `https://<host>/mcp`.
   * **claude.ai**: Settings → Connectors → *Add custom connector*, URL `https://<host>/mcp`.

**Authentication.** `AROS_MCP_TOKEN` makes the HTTP transport require
`Authorization: Bearer <token>`. That works for Claude Code, Cursor and API clients, which let you
set headers. The ChatGPT and claude.ai connector screens authenticate with OAuth (or none) and
cannot send a static token. For those, either put the server behind an OAuth-capable gateway, or
run it without a token only on a deployment you control and are comfortable exposing. Anyone who
reaches an unauthenticated endpoint can start research runs; `AROS_MAX_QUEUED` on the backend
caps how many can queue.

### From your own code (API)

* **Claude Messages API**: pass the remote server as an MCP connector (`mcp_servers` with
  `url` and `authorization_token`, plus an `mcp_toolset` tool, beta `mcp-client-2025-11-20`).
* **OpenAI Responses API**: add a tool of type `mcp` with `server_url: https://<host>/mcp` and the
  `Authorization` header.

## Configuration

| Variable | Default | Purpose |
|---|---|---|
| `AROS_API_URL` | `http://localhost:8000` | AROS backend |
| `AROS_API_KEY` | none | Sent as `X-API-Key` if the backend requires one |
| `AROS_PUBLIC_URL` | `AROS_API_URL` | Base for the links in `search` / `fetch` results |
| `AROS_MCP_TRANSPORT` | `stdio` | `stdio` or `http` (same as `--transport`) |
| `AROS_MCP_HOST` / `AROS_MCP_PORT` | `127.0.0.1` / `8765` | HTTP bind address |
| `AROS_MCP_TOKEN` | none | Require `Authorization: Bearer <token>` (HTTP) |
| `AROS_MCP_DEFAULT_WRITER` | `assistant` | Default `writer` for `research_topic` (`assistant` or `aros`) |
| `AROS_MCP_ALLOWED_HOSTS` | none | Public hostnames allowed in the `Host` header (HTTP) |

The HTTP transport is stateless with JSON responses, so it can run as several replicas behind a
load balancer. `GET /healthz` is unauthenticated, for health checks.

## Verifying a deployment

```bash
python -m pytest tests/unit/test_mcp_server.py   # tools, error paths, HTTP transport, auth
npx @modelcontextprotocol/inspector              # interactive: connect to stdio or https://<host>/mcp
```
