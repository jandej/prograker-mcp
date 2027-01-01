"""MCP server for the Prograker VPS API (stdio).

Environment:
  PROGRAKER_API_TOKEN  required, create at https://my.prograker.tech/tokens
  PROGRAKER_API_URL    optional, default https://my.prograker.tech/api/v1
"""
import contextvars
import os
import sys
from typing import Annotated

import httpx
from mcp.server.fastmcp import FastMCP
from mcp.server.transport_security import TransportSecuritySettings
from mcp.types import ToolAnnotations
from pydantic import Field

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
        "For cheaper hosting of Python/Node programs, cron jobs or static sites use the app tools (list_app_plans, create_app, deploy_app). "
        "Destructive tools (delete_vps, delete_app, restore_snapshot) need explicit user approval."
    ),
)

# Behaviour hints for clients: reads never change anything, writes change state, destructive ones lose data
READ = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=False)
PUBLIC_READ = ToolAnnotations(readOnlyHint=True, destructiveHint=False, idempotentHint=True, openWorldHint=True)
WRITE = ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=False, openWorldHint=False)
WRITE_IDEMPOTENT = ToolAnnotations(readOnlyHint=False, destructiveHint=False, idempotentHint=True, openWorldHint=False)
DESTROY = ToolAnnotations(readOnlyHint=False, destructiveHint=True, idempotentHint=False, openWorldHint=False)
SHELL = ToolAnnotations(readOnlyHint=False, destructiveHint=True, idempotentHint=False, openWorldHint=True)

VpsId = Annotated[int, Field(description="Numeric VPS id, as returned by list_vps or get_order.")]
SnapshotName = Annotated[str, Field(description="Snapshot name: lowercase letters, digits and dashes, starting with a letter.")]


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


# ---------- discovery (no token needed) ----------

@mcp.tool(annotations=PUBLIC_READ)
def list_plans() -> dict:
    """List the VPS plans you can order: id, vCPU, RAM, disk, monthly price in ZAR, whether the plan is in stock, and the free-trial terms.

    Call this first when the user wants to buy, and use the returned plan id as `plan` in order_vps. Needs no token and changes nothing.
    """
    return httpx.get(BASE + "/plans", timeout=30).json()


@mcp.tool(annotations=PUBLIC_READ)
def list_templates() -> list:
    """List the one-click app templates that can be installed automatically on first boot of a new VPS.

    Returns each template's id and description (for example blank, static-site, python-api, node-app, docker). Pass the id as `template`
    to order_vps. Needs no token and changes nothing.
    """
    return httpx.get(BASE + "/templates", timeout=30).json()


@mcp.tool(annotations=PUBLIC_READ)
def get_service_status() -> dict:
    """Show the public health and uptime of Prograker's own services (portal, API, VPS network).

    Use it to tell whether a problem is on Prograker's side before debugging a VPS. Needs no token and changes nothing.
    """
    return httpx.get(BASE + "/status", timeout=30).json()


# ---------- account and SSH keys ----------

@mcp.tool(annotations=READ)
def get_account() -> dict:
    """Show the account behind the API token: VPS limit and how many are used, number of saved SSH keys, token scope, and whether the free trial is still available.

    Check this before ordering to avoid hitting the VPS limit or a missing SSH key. Read-only.
    """
    return call("GET", "/account")


@mcp.tool(annotations=READ)
def list_ssh_keys() -> list:
    """List the SSH public keys saved on the account (id, label, key). Use the id with delete_ssh_key. Read-only."""
    return call("GET", "/ssh-keys")


@mcp.tool(annotations=WRITE)
def add_ssh_key(
    public_key: Annotated[str, Field(description="One public key line, for example 'ssh-ed25519 AAAA... user@host'. Never send a private key.")],
    label: Annotated[str, Field(description="Short name to recognise the key later.")] = "key",
) -> dict:
    """Save an SSH public key on the account. At least one key is required before order_vps, because it is how you log in to the VPS.

    Accepts ssh-ed25519, ssh-rsa, ecdsa-sha2-* and sk-ssh-ed25519 keys. Fails with 422 if the key is not valid, and with 409 if the same key is
    already saved or the account has reached its key limit. The key goes onto new VPSs automatically; for an existing VPS call apply_ssh_keys.
    """
    return call("POST", "/ssh-keys", json={"public_key": public_key, "label": label})


@mcp.tool(annotations=DESTROY)
def delete_ssh_key(key_id: Annotated[int, Field(description="Key id from list_ssh_keys.")]) -> dict:
    """Remove an SSH public key from the account.

    This only stops the key being installed on future VPSs or by apply_ssh_keys. It does NOT remove the key from VPSs that already have it,
    so existing logins keep working. Cannot be undone, but the key can be added again with add_ssh_key.
    """
    return call("DELETE", f"/ssh-keys/{key_id}")


@mcp.tool(annotations=WRITE_IDEMPOTENT)
def apply_ssh_keys(vps_id: VpsId) -> dict:
    """Install every SSH key saved on the account onto an existing VPS.

    Use this after add_ssh_key when a VPS was created before the key existed. WARNING: this REBOOTS the VPS, so running processes are interrupted;
    ask the user first if the server is in use. Fails with 409 if the account has no keys, and with 402 if the VPS is switched off for non-payment.
    """
    return call("POST", f"/vps/{vps_id}/apply-keys")


# ---------- ordering and billing ----------

@mcp.tool(annotations=WRITE)
def order_vps(
    plan: Annotated[str, Field(description="Plan id from list_plans, for example 'mini', 'starter' or 'standard'.")],
    accept_terms: Annotated[bool, Field(description="Must be true. Set it only after the user has agreed to https://prograker.tech/terms.html; never assume it.")],
    trial: Annotated[bool, Field(description="true to use the free 7-day Mini trial (no payment now). Only one trial per account.")] = False,
    template: Annotated[str, Field(description="One-click app id from list_templates; installed on first boot. 'blank' installs nothing.")] = "blank",
) -> dict:
    """Order a new VPS. Creates an order and, for a paid plan, an unpaid invoice. This tool cannot pay: the result contains a payment_url that the user must open themselves.

    With trial=true the VPS is created straight away with no payment. Otherwise tell the user to open payment_url, then poll get_order until
    the status is 'active' and use list_vps for the ssh_command. Needs an SSH key (add_ssh_key), a verified account email and a 'full' or 'exec' token.
    Common failures: 409 (no SSH key, VPS limit reached, too many unpaid orders, trial already used), 503 (plan sold out or paid ordering closed),
    403 (the token's 30-day spend cap would be exceeded). Limited to 10 orders per hour.
    """
    return call("POST", "/orders", json={"plan": plan, "trial": trial, "accept_terms": accept_terms, "template": template})


@mcp.tool(annotations=READ)
def list_orders() -> list:
    """List all orders on the account with their status (pending, provisioning, active, suspended, failed, cancelled) and the vps_id once one exists.

    Use it to find an order id for get_order. Read-only.
    """
    return call("GET", "/orders")


@mcp.tool(annotations=READ)
def get_order(order_id: Annotated[int, Field(description="Order id returned by order_vps or list_orders.")]) -> dict:
    """Get one order's status. While it is unpaid the result includes a fresh payment link to give the user; once it is active it includes the vps_id.

    Poll this every 10-30 seconds after the user pays until the status is 'active' (or 'failed', in which case tell the user to contact support). Read-only.
    """
    return call("GET", f"/orders/{order_id}")


@mcp.tool(annotations=READ)
def list_invoices() -> list:
    """List invoices with number, description, amount in ZAR, due date and whether each is paid, unpaid or void.

    Use it to check that a payment was received or to find an unpaid renewal. It cannot pay an invoice. Read-only.
    """
    return call("GET", "/invoices")


# ---------- VPS lifecycle ----------

@mcp.tool(annotations=READ)
def list_vps() -> list:
    """List all VPSs on the account with id, name, plan, power state, public host name and a ready-to-run ssh_command.

    This is the way to find a vps_id and the command for the user to log in. Read-only.
    """
    return call("GET", "/vps")


@mcp.tool(annotations=READ)
def get_vps(vps_id: VpsId) -> dict:
    """Get one VPS in detail, including live CPU, memory use and uptime. Use it to check that a server is running or busy. Read-only.

    Returns 404 if the id does not belong to this account.
    """
    return call("GET", f"/vps/{vps_id}")


@mcp.tool(annotations=WRITE)
def power_vps(
    vps_id: VpsId,
    action: Annotated[str, Field(description="One of: 'start' (power on), 'shutdown' (graceful OS shutdown), 'stop' (hard power-off, like pulling the plug), 'reboot'.")],
) -> dict:
    """Start, shut down, hard-stop or reboot a VPS.

    Prefer 'shutdown' over 'stop': 'stop' can lose unsaved data. 'reboot' and 'stop' interrupt running processes, so ask first if the server is in use.
    Fails with 402 when the VPS is switched off because the subscription is unpaid (pay the open invoice, then it restarts), and 502 if the hypervisor rejects the action.
    """
    return call("POST", f"/vps/{vps_id}/power", json={"action": action})


@mcp.tool(annotations=DESTROY)
def delete_vps(
    vps_id: VpsId,
    confirm_name: Annotated[str, Field(description="The exact VPS name (from list_vps). The call is rejected if it differs.")],
) -> dict:
    """PERMANENTLY delete a VPS, its disk and its snapshots. There is no undo and no refund.

    Only call this after the user has explicitly asked to delete this specific server; if unsure, use power_vps with 'shutdown' instead.
    Returns 400 if confirm_name does not match the VPS name.
    """
    return call("DELETE", f"/vps/{vps_id}", params={"confirm": confirm_name})


# ---------- running commands and files ----------

@mcp.tool(annotations=SHELL)
def run_command(
    vps_id: VpsId,
    command: Annotated[str, Field(description="Bash command line to run. It runs in a login shell, so quote and escape it as you would in a terminal.")],
    as_root: Annotated[bool, Field(description="true to run as root via sudo; false runs as the unprivileged 'debian' user.")] = False,
    timeout: Annotated[int, Field(description="Seconds to wait for the command to finish, 1-120.", ge=1, le=120)] = 60,
) -> dict:
    """Run a bash command on a VPS and return its stdout, stderr and exit code. Requires a token with the 'exec' scope.

    If the command is still running after `timeout` seconds, the result has status 'running' and a pid: call get_command_result to collect it.
    The VPS must be running (409 otherwise). Every command is audit-logged and visible to the account owner. Commands can change or destroy data on the server,
    so do not run destructive ones (rm -rf, mkfs, dropping databases) without user approval, and consider create_snapshot first.
    """
    return call("POST", f"/vps/{vps_id}/exec", json={"command": command, "user": "root" if as_root else "debian", "timeout": timeout})


@mcp.tool(annotations=READ)
def get_command_result(
    vps_id: VpsId,
    pid: Annotated[int, Field(description="The pid returned by run_command when it reported status 'running'.")],
    wait: Annotated[int, Field(description="Seconds to wait for completion before returning the current state.")] = 30,
) -> dict:
    """Collect the output of a command that run_command reported as still running.

    Returns the final stdout, stderr and exit code once the command finishes, or status 'running' again if it is still going: call it again.
    Requires a token with the 'exec' scope. Does not change anything on the server.
    """
    return call("GET", f"/vps/{vps_id}/exec/{pid}", params={"wait": wait})


@mcp.tool(annotations=READ)
def read_file(
    vps_id: VpsId,
    path: Annotated[str, Field(description="Absolute path of a text file on the VPS, for example /etc/nginx/nginx.conf.")],
) -> dict:
    """Read a text file from a VPS and return its content. Requires a token with the 'exec' scope.

    The path must be absolute (422 otherwise) and files over 60 KB are refused (413); for larger files use run_command with head, tail or grep. Read-only.
    """
    return call("GET", f"/vps/{vps_id}/file", params={"path": path})


@mcp.tool(annotations=ToolAnnotations(readOnlyHint=False, destructiveHint=True, idempotentHint=True, openWorldHint=False))
def write_file(
    vps_id: VpsId,
    path: Annotated[str, Field(description="Absolute path of the file to create or replace, for example /etc/myapp/config.yml.")],
    content: Annotated[str, Field(description="Full new text content, at most 60 KB. It replaces the whole file; it is not appended.")],
) -> dict:
    """Create or REPLACE a text file on a VPS, written as root. Requires a token with the 'exec' scope.

    Any existing file at that path is overwritten without a backup, so read_file or create_snapshot first when it matters. The file is owned by root:
    use run_command afterwards to chown or chmod it. The path must be absolute (422) and the content at most 60 KB (413).
    """
    return call("PUT", f"/vps/{vps_id}/file", json={"path": path, "content": content})


@mcp.tool(annotations=READ)
def get_setup_log(vps_id: VpsId) -> dict:
    """Read the first-boot install log of the one-click template (/var/log/prograker-setup.log).

    Use it right after a new VPS becomes active to see whether the chosen template finished installing or failed. Requires a token with the 'exec' scope.
    Fails with a platform error if the VPS is still booting. Read-only.
    """
    return call("GET", f"/vps/{vps_id}/file", params={"path": "/var/log/prograker-setup.log"})


# ---------- snapshots ----------

@mcp.tool(annotations=READ)
def list_snapshots(vps_id: VpsId) -> dict:
    """List the disk snapshots of a VPS with their names and creation times. Two snapshots per VPS are included free.

    Snapshots are not backups: they live on the same server and are deleted together with the VPS. Read-only.
    """
    return call("GET", f"/vps/{vps_id}/snapshots")


@mcp.tool(annotations=WRITE)
def create_snapshot(vps_id: VpsId, name: SnapshotName) -> dict:
    """Take a snapshot of the whole disk of a VPS so it can be rolled back with restore_snapshot. Good practice before risky changes or upgrades.

    The VPS stays running. Fails with 409 if the VPS already has the maximum of 2 snapshots (delete one with delete_snapshot first) or a snapshot with that name exists,
    and with 422 if the name is invalid.
    """
    return call("POST", f"/vps/{vps_id}/snapshots", json={"name": name})


@mcp.tool(annotations=DESTROY)
def restore_snapshot(vps_id: VpsId, name: SnapshotName) -> dict:
    """Roll a VPS back to a snapshot. DESTROYS every change made to the disk since the snapshot was taken, including files, databases and installed software.

    Only call this with explicit user approval for this specific server. Use list_snapshots to find the exact name. Returns 404 if the snapshot does not exist.
    """
    return call("POST", f"/vps/{vps_id}/snapshots/{name}/restore")


@mcp.tool(annotations=DESTROY)
def delete_snapshot(vps_id: VpsId, name: SnapshotName) -> dict:
    """Permanently delete one snapshot of a VPS, which frees one of its 2 snapshot slots. The VPS itself and its other snapshots are not touched.

    The snapshot cannot be recovered afterwards, so confirm with the user if it is the only restore point. Use list_snapshots for the exact name;
    returns 404 if it does not exist.
    """
    return call("DELETE", f"/vps/{vps_id}/snapshots/{name}")


# ---------- webhooks ----------

@mcp.tool(annotations=READ)
def list_webhooks() -> dict:
    """List the registered webhooks (id and URL) and the names of the events that can be delivered, such as vps.ready.

    Use it to find a hook_id for delete_webhook. Read-only.
    """
    return call("GET", "/webhooks")


@mcp.tool(annotations=WRITE)
def create_webhook(url: Annotated[str, Field(description="Public https:// URL that will receive POSTed JSON events. Private or non-https addresses are rejected.")]) -> dict:
    """Register a URL that receives signed JSON event notifications (for example when a VPS becomes ready), so you do not have to poll.

    The result contains a signing secret that is shown ONLY ONCE: store it to verify the signature on incoming events. Fails with 422 if the URL is not acceptable
    and 409 when the account has reached its webhook limit.
    """
    return call("POST", "/webhooks", json={"url": url})


@mcp.tool(annotations=DESTROY)
def delete_webhook(hook_id: Annotated[int, Field(description="Webhook id from list_webhooks.")]) -> dict:
    """Remove a webhook so it stops receiving events. Events already sent are not recalled, and the webhook's secret is discarded; create_webhook issues a new one."""
    return call("DELETE", f"/webhooks/{hook_id}")


# ---------- app hosting (containers, cheaper than a VPS) ----------

AppId = Annotated[int, Field(description="Numeric app id, as returned by list_apps or create_app.")]


@mcp.tool(annotations=PUBLIC_READ)
def list_app_plans() -> dict:
    """List app hosting plans: RAM, CPU, storage, which kinds each plan supports (web, worker, cron, static), monthly price in ZAR and stock.

    App hosting runs a Python or Node.js program, a scheduled job or a static site in an isolated container, far cheaper than a full VPS.
    Use the plan id in create_app. Needs no token and changes nothing.
    """
    return httpx.get(BASE + "/app-plans", timeout=30).json()


@mcp.tool(annotations=WRITE)
def create_app(
    plan: Annotated[str, Field(description="Plan id from list_app_plans, for example 'static', 'nano', 'micro' or 'small'.")],
    kind: Annotated[str, Field(description="'web' (HTTP server listening on $PORT, gets its own https address), 'worker' (always-on process), 'cron' (scheduled job) or 'static' (HTML files).")],
    accept_terms: Annotated[bool, Field(description="Must be true. Set it only after the user has agreed to https://prograker.tech/terms.html; never assume it.")],
    runtime: Annotated[str, Field(description="'python' (3.12) or 'node' (22). Ignored for static sites.")] = "python",
    label: Annotated[str, Field(description="Human-friendly name shown in the client zone.")] = "My app",
    command: Annotated[str, Field(description="Start command such as 'python app.py' or 'node server.js'. Required for cron; web apps must listen on $PORT.")] = "",
    schedule: Annotated[str, Field(description="Cron only: 5-field cron expression such as '*/15 * * * *'. Minimum interval 5 minutes.")] = "",
) -> dict:
    """Order an app. Creates an unpaid invoice; this tool cannot pay: the result contains a payment_url that the user must open themselves.

    After payment poll get_app until status is 'active', then call deploy_app. Needs a verified account email and a 'full' or 'exec' token.
    Common failures: 409 (app limit reached, too many unpaid orders), 503 (plan sold out or ordering closed), 403 (token spend cap exceeded), 422 (invalid plan, kind or schedule).
    """
    return call("POST", "/apps", json={"plan": plan, "kind": kind, "runtime": runtime, "label": label, "command": command, "schedule": schedule, "accept_terms": accept_terms})


@mcp.tool(annotations=READ)
def list_apps() -> list:
    """List your apps with plan, kind, status, command and public https url. Use get_app for live state of one app."""
    return call("GET", "/apps")


@mcp.tool(annotations=READ)
def get_app(app_id: AppId) -> dict:
    """Get one app: status (pending until paid, then active or suspended), public url, and live state (running, failed, memory use, environment variable names).

    While unpaid the result includes the invoice and a payment link to give the user.
    """
    return call("GET", f"/apps/{app_id}")


@mcp.tool(annotations=WRITE_IDEMPOTENT)
def deploy_app(
    app_id: AppId,
    files: Annotated[dict[str, str] | None, Field(description="Text files to deploy as {relative path: content}, e.g. {'app.py': '...', 'requirements.txt': 'flask'}. Replaces the previous code; /data is kept.")] = None,
    git_url: Annotated[str | None, Field(description="Public https git URL to clone instead of sending files.")] = None,
    git_ref: Annotated[str | None, Field(description="Branch or tag for git_url.")] = None,
) -> dict:
    """Deploy or redeploy code to an active app. Send exactly one of files or git_url.

    Python dependencies come from requirements.txt and Node from package.json; they are installed during the deploy. The build runs in the
    background: poll get_app until live.state is 'running', and read app_logs with kind 'build' if it fails. Limited to 20 deploys per hour.
    """
    body = {"files": files, "git_url": git_url, "git_ref": git_ref}
    return call("POST", f"/apps/{app_id}/deploy", json={k: v for k, v in body.items() if v})


@mcp.tool(annotations=WRITE_IDEMPOTENT)
def set_app_env(
    app_id: AppId,
    set: Annotated[dict[str, str] | None, Field(description="Variables to set, {NAME: value}. Values are write-only and never shown again.")] = None,
    unset: Annotated[list[str] | None, Field(description="Names of variables to remove.")] = None,
) -> dict:
    """Set or remove environment variables (secrets, API keys) for an app. The app restarts to apply them. Returns the variable names now set, never the values."""
    return call("PUT", f"/apps/{app_id}/env", json={"set": set or {}, "unset": unset or []})


@mcp.tool(annotations=READ)
def app_logs(
    app_id: AppId,
    kind: Annotated[str, Field(description="'run' (program output), 'build' (deploy and dependency install) or 'cron' (scheduled runs).")] = "run",
    tail: Annotated[int, Field(description="Number of most recent lines, 1 to 2000.", ge=1, le=2000)] = 200,
) -> dict:
    """Read the latest log lines of an app. Use kind='build' when a deploy fails and 'run' when the app misbehaves."""
    return call("GET", f"/apps/{app_id}/logs", params={"kind": kind, "tail": tail})


@mcp.tool(annotations=WRITE)
def app_power(
    app_id: AppId,
    action: Annotated[str, Field(description="'start', 'stop', 'restart', or 'run' to trigger a cron job now.")],
) -> dict:
    """Start, stop or restart a web or worker app, or run a cron job immediately. Stopping does not pause billing."""
    return call("POST", f"/apps/{app_id}/power", json={"action": action})


@mcp.tool(annotations=DESTROY)
def delete_app(
    app_id: AppId,
    confirm_name: Annotated[str, Field(description="The exact app name (the 'name' field from list_apps, like 'jolly-lemur-149'). The call is rejected if it differs.")],
) -> dict:
    """PERMANENTLY delete an app, its code and its /data storage. There is no undo and no refund.

    Only call this after the user has explicitly asked to delete this specific app; use app_power with 'stop' instead if unsure.
    """
    return call("DELETE", f"/apps/{app_id}", params={"confirm": confirm_name})


if __name__ == "__main__":
    if not TOKEN:
        print("warning: PROGRAKER_API_TOKEN is not set", file=sys.stderr)
    mcp.run()
