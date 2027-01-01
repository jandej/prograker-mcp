# Prograker VPS MCP server

[![Prograker VPS MCP connector – tool definition quality and endpoint health on Glama](https://glama.ai/mcp/connectors/tech.prograker/vps/badges/score.svg)](https://glama.ai/mcp/connectors/tech.prograker/vps) [![mcptry](https://mcptry.com/badge/tech.prograker/vps)](https://mcptry.com/servers/tech.prograker/vps)

An [MCP](https://modelcontextprotocol.io) server that lets an AI assistant order and manage Linux VPSs at [prograker.tech](https://prograker.tech), a South African VPS host with prices in rand (ZAR).

Your assistant can create servers, start and stop them, run commands, take snapshots and check invoices. It can also host Python or Node.js apps, cron jobs and static sites in containers from R15/month (`create_app`, `deploy_app`, `app_logs` and more; see https://prograker.tech/app-hosting.html). **A human stays in control:** you create the access token, you accept the terms, and you pay the invoice. The assistant cannot pay for you.

Registry name: `tech.prograker/vps`

## Quick start

1. Create an account at https://my.prograker.tech and add an SSH key.
2. Create an access token at https://my.prograker.tech/tokens.
3. Connect your assistant using one of the options below.

### Hosted (streamable HTTP)

No install needed.

- URL: `https://mcp.prograker.tech/mcp`
- Header: `Authorization: Bearer <your token>`

Claude Code:

```bash
claude mcp add --transport http prograker https://mcp.prograker.tech/mcp \
  --header "Authorization: Bearer <your token>"
```

VS Code (`.vscode/mcp.json`):

```json
{
  "servers": {
    "prograker": {
      "type": "http",
      "url": "https://mcp.prograker.tech/mcp",
      "headers": { "Authorization": "Bearer <your token>" }
    }
  }
}
```

Gemini CLI:

```bash
gemini mcp add --transport http -H "Authorization: Bearer <your token>" \
  prograker https://mcp.prograker.tech/mcp
```

Or in `~/.gemini/settings.json`:

```json
{
  "mcpServers": {
    "prograker": {
      "httpUrl": "https://mcp.prograker.tech/mcp",
      "headers": { "Authorization": "Bearer <your token>" }
    }
  }
}
```

Antigravity (Agent panel, MCP Servers, Manage, View raw config):

```json
{
  "mcpServers": {
    "prograker": {
      "serverUrl": "https://mcp.prograker.tech/mcp",
      "headers": { "Authorization": "Bearer <your token>" }
    }
  }
}
```

Cursor (`~/.cursor/mcp.json`):

```json
{
  "mcpServers": {
    "prograker": {
      "url": "https://mcp.prograker.tech/mcp",
      "headers": { "Authorization": "Bearer <your token>" }
    }
  }
}
```

Claude Desktop's Connectors screen only supports OAuth, so use the local (stdio) setup below.

### Local (stdio)

Python 3.10 or newer.

```bash
git clone https://github.com/jandej/prograker-mcp
cd prograker-mcp
pip install .
```

Client config (Claude Desktop, Cursor and similar):

```json
{
  "mcpServers": {
    "prograker": {
      "command": "prograker-mcp",
      "env": { "PROGRAKER_API_TOKEN": "<your token>" }
    }
  }
}
```

Environment variables:

| Variable | Required | Description |
| --- | --- | --- |
| `PROGRAKER_API_TOKEN` | yes | Access token from https://my.prograker.tech/tokens |
| `PROGRAKER_API_URL` | no | API base URL, default `https://my.prograker.tech/api/v1` |

## Token scopes

Choose the smallest scope that does the job, and set a spend cap when you hand a token to an agent.

| Scope | Allows |
| --- | --- |
| `read` | Look only: list plans, VPSs, orders and invoices |
| `full` | Also create, power-control, snapshot and delete VPSs |
| `exec` | Also run shell commands and read or write files on your VPSs |

A token can also have a spend cap (rand per 30 days) that limits the total price of orders it can place.

## Tools

**Account and plans**

- `list_plans`: plans, prices in ZAR, availability and free trial terms
- `get_account`: VPS limit and usage, SSH key count, trial status
- `list_ssh_keys`, `add_ssh_key`, `delete_ssh_key`
- `get_service_status`: public status and uptime (no token needed)

**Ordering and billing**

- `order_vps`: order a plan (`accept_terms` must be true after the user agrees to the [terms](https://prograker.tech/terms.html)); returns a payment link for a human to open
- `list_templates`: one-click app templates (blank, static-site, python-api, node-app, docker)
- `list_orders`, `get_order`, `list_invoices`

**Managing VPSs**

- `list_vps`, `get_vps`: state, host name, ready-to-run SSH command, live CPU and memory
- `power_vps`: start, shutdown, stop or reboot
- `apply_ssh_keys`: push saved keys to a VPS (reboots it)
- `delete_vps`: permanently delete a VPS (needs the VPS name as confirmation)

**Commands and files** (`exec` scope)

- `run_command`, `get_command_result`
- `read_file`, `write_file`
- `get_setup_log`: first-boot template install log

**Snapshots and events**

- `list_snapshots`, `create_snapshot`, `restore_snapshot`, `delete_snapshot`: two disk snapshots per VPS (they are not backups)
- `list_webhooks`, `create_webhook`, `delete_webhook`: HMAC-signed events such as `vps.ready`

## Example prompts

- "Show me the Prograker plans and order the cheapest one with my free trial."
- "Check on my VPS and restart it if it is stopped."
- "Take a snapshot called `before-upgrade`, then run `apt upgrade` on my server."
- "Deploy a small Node.js app to a new VPS."

## Safety

- Payment always stays with a human: ordering returns a payment link.
- Destructive tools (`delete_vps`, `restore_snapshot`) are meant to be used only after explicit user approval.
- Command and file tools need an `exec` token. Treat that token like an SSH key.
- Tokens expire (30, 90 or 365 days) and can be revoked at any time at https://my.prograker.tech/tokens.

## Links

- Website: https://prograker.tech
- AI agent docs: https://prograker.tech/ai-agents.html
- Guide: [Let an AI agent manage your VPS with MCP](https://prograker.tech/guides/manage-vps-with-ai-agent-mcp.html)
- Support: support@prograker.tech

## License

[MIT](LICENSE)
