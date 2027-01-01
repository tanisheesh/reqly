---
title: "MCP server for API monitoring"
description: "Connect Claude Code, Cursor, VS Code or any MCP client to Reqly and ask about your APIs. Every tool is read-only and limited to the API key's own projects."
---

# MCP server

The collector is also an [MCP](https://modelcontextprotocol.io) server (collector 1.0+). Your coding
agent gets the same read-only tools as [Ask Reqly](ask-reqly.md) and can check, while it works, how a
route behaves in production: *"is /orders slower since the last release?"*, *"which consumers still
call /v1/legacy?"*.

The endpoint is `/mcp` on the collector, over Streamable HTTP. The tools only query the database:
there's no LLM call on the collector's side, so it needs no `GROQ_API_KEY` and spends no Ask Reqly
budget.

## Connect a client

Use a [project key](../self-hosting/access.md) with the `read` scope: it reaches only that project's
services. Create one under **Settings → API keys**.

=== "Claude Code"

    ```bash
    claude mcp add --transport http reqly https://reqly.example.com/mcp \
      --header "X-Reqly-Key: rqk_..."
    ```

=== "Cursor"

    `.cursor/mcp.json`:

    ```json
    {
      "mcpServers": {
        "reqly": {
          "url": "https://reqly.example.com/mcp",
          "headers": { "X-Reqly-Key": "rqk_..." }
        }
      }
    }
    ```

=== "VS Code"

    `.vscode/mcp.json`:

    ```json
    {
      "servers": {
        "reqly": {
          "type": "http",
          "url": "https://reqly.example.com/mcp",
          "headers": { "X-Reqly-Key": "rqk_..." }
        }
      }
    }
    ```

Keep the key out of a shared repository: put the file in `.gitignore`, or use your client's support for
environment variables in headers.

A signed-in user's session token works too, as `Authorization: Bearer <token>`, but it expires with the
session (7 days by default), so a key is the better fit.

## Tools

| Tool | Returns |
|---|---|
| `list_services` | The services the key or user can read |
| `get_stats`, `compare_periods`, `get_breakdown`, `list_releases`, `get_alerts`, `get_slos`, `get_api_drift`, `get_consumers`, `get_llm_costs` | As in [Ask Reqly](ask-reqly.md#not-text-to-sql), with a required `service` argument |

All are marked read-only. Arguments are validated and time ranges clamped to retention as in Ask Reqly;
results are JSON aggregates, never raw events. A service the caller can't read is a tool error, the same
answer as one that doesn't exist.

## Security

- **Auth** is the collector's own: an unknown key gets 401, a key without `read` (an ingest-only key) 403.
  The public read key works only while `PUBLIC_DASHBOARD=true`, as everywhere else.
- **Origin:** MCP clients send no `Origin` header. A browser page that does is only let through from an
  origin in `CORS_ORIGINS`, so a page you open can't use a key or session against a collector on your
  machine.
- **Rate limit:** 120 requests a minute per client IP, per collector instance.
- **Stateless:** each request stands alone (no MCP session to resume), so any collector instance behind a
  load balancer can answer. Only `POST` is served.

Both the initialize handshake (MCP 2025-11-25 and earlier) and the per-request protocol of MCP 2026-07-28
are supported, through the official Python SDK.
