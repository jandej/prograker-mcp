"""MCP server for the Prograker VPS API (stdio).

Environment:
  PROGRAKER_API_TOKEN  required, create at https://my.prograker.tech/tokens
  PROGRAKER_API_URL    optional, default https://my.prograker.tech/api/v1
"""
import contextvars
import os
import sys

import httpx
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings

BASE = os.environ.get("PROGRAKER_API_URL", "https://my.prograker.tech/api/v1").rstrip("/")
TOKEN = os.environ.get("PROGRAKER_API_TOKEN", "")
# Hosted mode: the HTTP wrapper sets the caller's own token here for each request
REQUEST_TOKEN = contextvars.ContextVar("request_token", default="")

mcp = FastMCP(
    "prograker",
    stateless_http=True,
    json_response=True,
    host="0.0.0.0",
    port=8098,
    transport_security=TransportSecuritySettings(
        allowed_hosts=["mcp.prograker.tech", "localhost:*", "127.0.0.1:*"],
        allowed_origins=["https://mcp.prograker.tech", "http://localhost:*", "http://127.0.0.1:*"],
    ),
    instructions=(
        "Manage Linux VPSs at prograker.tech. Prices are in ZAR. Ordering returns a payment link: tell the user to open it, "
        "you cannot pay for them. After payment, poll get_order until status is 'active', then list_vps for the SSH command. "
        "Destructive tools (delete_vps) need explicit user approval."
    ),
)


def call(method: str, path: str, **kw):
    token = REQUEST_TOKEN.get() or TOKEN
    if not token:
        raise RuntimeError("PROGRAKER_API_TOKEN is not set. Create a token at https://my.prograker.tech/tokens")
    r = httpx.request(method, BASE + path, headers={"Authorization": f"Bearer {token}"}, timeout=60, **kw)
    if r.status_code >= 400:
        try:
            detail = r.json().get("detail", r.text)
        except ValueError:
            detail = r.text
        raise RuntimeError(f"{r.status_code}: {detail}")
    return r.json() if r.content else {"ok": True}


@mcp.tool()
def list_plans() -> dict:
    """List VPS plans, prices (ZAR/month), availability and the free trial terms."""
    return httpx.get(BASE + "/plans", timeout=30).json()


@mcp.tool()
def get_account() -> dict:
    """Show the account: VPS limit and usage, SSH key count, whether the free trial is still available."""
    return call("GET", "/account")


@mcp.tool()
def list_ssh_keys() -> list:
    """List SSH public keys saved on the account."""
    return call("GET", "/ssh-keys")


@mcp.tool()
def add_ssh_key(public_key: str, label: str = "key") -> dict:
    """Save an SSH public key (a line starting with ssh-ed25519 or ssh-rsa). A key is required before ordering."""
    return call("POST", "/ssh-keys", json={"public_key": public_key, "label": label})


@mcp.tool()
def delete_ssh_key(key_id: int) -> dict:
    """Remove an SSH key from the account (not from VPSs that already have it)."""
    return call("DELETE", f"/ssh-keys/{key_id}")


@mcp.tool()
def list_vps() -> list:
    """List VPSs with state, host name and the ready-to-run ssh_command."""
    return call("GET", "/vps")


@mcp.tool()
def get_vps(vps_id: int) -> dict:
    """Get one VPS with live CPU, memory and uptime."""
    return call("GET", f"/vps/{vps_id}")


@mcp.tool()
def power_vps(vps_id: int, action: str) -> dict:
    """Power control. action is one of: start, shutdown (graceful), stop (hard off), reboot."""
    return call("POST", f"/vps/{vps_id}/power", json={"action": action})


@mcp.tool()
def apply_ssh_keys(vps_id: int) -> dict:
    """Push all saved SSH keys to a VPS. This reboots the VPS."""
    return call("POST", f"/vps/{vps_id}/apply-keys")


@mcp.tool()
def order_vps(plan: str, accept_terms: bool, trial: bool = False, template: str = "blank") -> dict:
    """Order a VPS. accept_terms must be true and only set after the user agrees to https://prograker.tech/terms.html.
    trial=true uses the free 7-day Mini trial (no payment now). Otherwise the result contains a payment_url
    the user must open to pay; this tool cannot pay. template is a one-click app from list_templates
    (blank, static-site, python-api, node-app, docker), installed automatically on first boot."""
    return call("POST", "/orders", json={"plan": plan, "trial": trial, "accept_terms": accept_terms, "template": template})


@mcp.tool()
def list_templates() -> list:
    """List the one-click app templates that can be installed on a new VPS."""
    return httpx.get(BASE + "/templates", timeout=30).json()


@mcp.tool()
def run_command(vps_id: int, command: str, as_root: bool = False, timeout: int = 60) -> dict:
    """Run a bash command on a VPS and return stdout, stderr and exit code. Needs an API token with the 'exec' scope.
    Runs as user 'debian' (login shell) unless as_root=true. If it takes longer than timeout seconds (max 120)
    the result has status 'running' and a pid: call get_command_result. Everything is audit-logged and visible to
    the account owner. Do not run destructive commands without user approval."""
    return call("POST", f"/vps/{vps_id}/exec", json={"command": command, "user": "root" if as_root else "debian", "timeout": timeout})


@mcp.tool()
def get_command_result(vps_id: int, pid: int, wait: int = 30) -> dict:
    """Poll a command that run_command reported as still running."""
    return call("GET", f"/vps/{vps_id}/exec/{pid}", params={"wait": wait})


@mcp.tool()
def read_file(vps_id: int, path: str) -> dict:
    """Read a text file (absolute path) from a VPS. Needs an 'exec' token."""
    return call("GET", f"/vps/{vps_id}/file", params={"path": path})


@mcp.tool()
def write_file(vps_id: int, path: str, content: str) -> dict:
    """Write (replace) a text file, max 60 KB, as root on a VPS. Needs an 'exec' token. Use run_command to chown/chmod afterwards."""
    return call("PUT", f"/vps/{vps_id}/file", json={"path": path, "content": content})


@mcp.tool()
def list_snapshots(vps_id: int) -> dict:
    """List disk snapshots of a VPS (2 are included). Snapshots are not backups: they are deleted with the VPS."""
    return call("GET", f"/vps/{vps_id}/snapshots")


@mcp.tool()
def create_snapshot(vps_id: int, name: str) -> dict:
    """Snapshot the whole disk of a VPS (name: lowercase letters, digits, dashes, starts with a letter). Good before risky changes."""
    return call("POST", f"/vps/{vps_id}/snapshots", json={"name": name})


@mcp.tool()
def restore_snapshot(vps_id: int, name: str) -> dict:
    """Roll a VPS back to a snapshot. DESTROYS everything changed since. Only with explicit user approval."""
    return call("POST", f"/vps/{vps_id}/snapshots/{name}/restore")


@mcp.tool()
def delete_snapshot(vps_id: int, name: str) -> dict:
    """Delete a snapshot."""
    return call("DELETE", f"/vps/{vps_id}/snapshots/{name}")


@mcp.tool()
def list_webhooks() -> dict:
    """List webhooks (URLs that receive signed events such as vps.ready) and the available event names."""
    return call("GET", "/webhooks")


@mcp.tool()
def create_webhook(url: str) -> dict:
    """Register a public https URL to receive POSTed JSON events. The signing secret in the result is shown once."""
    return call("POST", "/webhooks", json={"url": url})


@mcp.tool()
def delete_webhook(hook_id: int) -> dict:
    """Remove a webhook."""
    return call("DELETE", f"/webhooks/{hook_id}")


@mcp.tool()
def get_service_status() -> dict:
    """Public status and uptime of Prograker's services (no token needed)."""
    return httpx.get(BASE + "/status", timeout=30).json()


@mcp.tool()
def get_setup_log(vps_id: int) -> dict:
    """Read the first-boot template install log (/var/log/prograker-setup.log). Needs an 'exec' token."""
    return call("GET", f"/vps/{vps_id}/file", params={"path": "/var/log/prograker-setup.log"})


@mcp.tool()
def list_orders() -> list:
    """List orders and their status (pending, provisioning, active, suspended, failed...)."""
    return call("GET", "/orders")


@mcp.tool()
def get_order(order_id: int) -> dict:
    """Order status. While unpaid it includes a fresh payment link; once active it has the vps_id."""
    return call("GET", f"/orders/{order_id}")


@mcp.tool()
def list_invoices() -> list:
    """List invoices and whether they are paid."""
    return call("GET", "/invoices")


@mcp.tool()
def delete_vps(vps_id: int, confirm_name: str) -> dict:
    """PERMANENTLY delete a VPS and its data, no refund. confirm_name must equal the VPS name. Only after explicit user approval."""
    return call("DELETE", f"/vps/{vps_id}", params={"confirm": confirm_name})


if __name__ == "__main__":
    if not TOKEN:
        print("warning: PROGRAKER_API_TOKEN is not set", file=sys.stderr)
    mcp.run()
