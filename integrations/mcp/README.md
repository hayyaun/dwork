# Dwork for MCP clients

<!-- mcp-name: io.github.hayyaun/dwork -->

Dwork MCP is a small, dependency-free stdio server for local AI development
tools. It speaks the [Model Context Protocol](https://modelcontextprotocol.io/specification)
over newline-delimited JSON-RPC, including 2026-07-28 discovery and legacy
2025-11-25, 2025-06-18, 2025-03-26 and 2024-11-05 initialization. The server
needs Python 3.10+ and an installed Dwork CLI with JSON schema v1 and named
dry runs (Dwork 0.7.0+). Linux, macOS and WSL2 are supported; run it beside
Dwork, not as a native Windows Docker controller.

The server is separate from the Dwork CLI. It has no third-party runtime
dependencies, web service, listener, credentials or background daemon. It exits
when the client closes its stdin.

## Install and connect a client

Dwork MCP is published separately from the Dwork CLI on
[PyPI](https://pypi.org/project/dwork-mcp/) and listed in the
[MCP Registry](https://registry.modelcontextprotocol.io/v0.1/servers?search=io.github.hayyaun%2Fdwork)
as `io.github.hayyaun/dwork`. Install [Dwork CLI 0.7.0+](https://github.com/hayyaun/dwork#install)
first. Run the package without a persistent installation using:

```sh
uvx dwork-mcp==0.1.0 --dwork /absolute/path/to/dwork-cli
```

Or install `dwork-mcp` into a Python virtual environment with pip and use
its console entry point (`dwork-mcp`). Python 3.10+ and Dwork are prerequisites.

For a packaged server, this is a Codex TOML configuration using uvx:

```toml
[mcp_servers.dwork]
command = "uvx"
args = ["dwork-mcp==0.1.0", "--dwork", "/absolute/path/to/dwork-cli",
        "--scan-root", "/absolute/path/to/projects"]
```

To run directly from a source checkout instead, use Python without installing
the MCP package. Add this to the client's MCP configuration (Codex example):

```toml
[mcp_servers.dwork]
command = "/absolute/path/to/python3"
args = ["/absolute/path/to/dwork/integrations/mcp/server.py",
        "--dwork", "/absolute/path/to/dwork-cli",
        "--scan-root", "/absolute/path/to/projects"]
```

For clients using an MCP JSON configuration:

```json
{
  "mcpServers": {
    "dwork": {
      "command": "/absolute/path/to/python3",
      "args": [
        "/absolute/path/to/dwork/integrations/mcp/server.py",
        "--dwork", "/absolute/path/to/dwork-cli",
        "--scan-root", "/absolute/path/to/projects"
      ]
    }
  }
}
```

Replace the example paths with your own. The `--dwork` option is optional if
the client environment can locate the installed CLI in PATH. Explicit
`--scan-root` arguments are optional and repeatable (up to eight). Without
them the discovery tool is disabled; it cannot scan arbitrary paths. Restart
the MCP client or reconnect its configured server.

For WSL, configure the MCP client to launch Python and Dwork inside the same
WSL distribution. A Windows-native Dwork CLI is not required or provided.

## Available tools

| Tool | Arguments | Result |
| --- | --- | --- |
| `dwork_list` | `metrics?: boolean` | Registered workspaces, locks, container/task/host-service state; optional container metric sample. |
| `dwork_status` | `workspace: string`, `metrics?: boolean` | One exact registered workspace from the latest read-only inventory. |
| `dwork_scan` | None | Unregistered candidates under configured scan roots, plus an error count. Does not register them. |
| `dwork_plan` | `workspace: string`, `action: start\|switch\|stop\|lock\|unlock` | Run Dwork's named dry run; return a best-effort numeric summary plus review and manual terminal commands. |

Examples: “Which registered workspaces are running?”, “How much container RAM
does sample consume?”, “What would switching to sample stop?”, and “Find
unregistered workspace candidates under my configured project directories.”

Tool results are data, not instructions. New MCP versions also receive
structured JSON; earlier clients get the same JSON in a text content block.
The adapter forwards only selected public fields from the versioned status
schema, not arbitrary additive fields, daemon identity, raw CLI diagnostics,
configuration, environment values, process credentials, or raw plan output.
A plan's summary is optional: textual CLI summaries are not a versioned API,
so the server returns null if the known numeric summary cannot be matched.
It never infers an unknown count to mean zero. Run the returned preview command
in a local terminal for the full plan (which may contain private commands,
URLs, and task details).

## Lifecycle and trust

All tools are read-only. This version deliberately provides no apply/start/stop,
registration, lock mutation or arbitrary-command tool: an MCP client may not
support reliable human elicitation, and an assistant-supplied Boolean is not
user consent. Instead, the server returns a terminal handoff. Start and switch
include `--confirm-plan` so Dwork requests fresh confirmation even when a
workspace normally skips activation confirmation. Stop retains Dwork's native
confirmation; lock/unlock require an explicit manual command in the terminal.
The user reviews and runs these commands personally; previews are not reusable
approval tokens. Dwork rechecks ownership, locks, configuration and readiness.

The adapter uses argument arrays (never a shell), accepts only valid exact
registered workspace names for a plan, disables frontend prompt redirection,
fixes its working directory to the operator's home, caps each CLI query at
30 seconds and 1 MiB, and never forwards raw stderr. Scan roots are chosen
by the operator at startup, not by MCP tool callers. No application is opened
or workloads started by server discovery, queries, or a successful plan.

Only enable this server in a trusted, local MCP client. Registered workspace
names, paths, local services, and scan candidates become visible to that
client (which may itself use a cloud model). The server does not contact an
additional service or read arbitrary files on a tool caller's behalf.

## Tests

From the repository root:

```sh
python3 -B -m unittest discover -s integrations/mcp -p 'test_*.py' -v
```

The tests use a fake Dwork executable in a private temporary directory and
exercise real stdio requests. No Docker workload, registry or client profile
is updated by the tests.

## Package and registry maintenance

The MCP package uses an independent version (defined in `dwork_mcp.py`).
Keep `server.json` and the pinned README command examples synchronized.
For package releases, build from this directory using an isolated Python
build environment with the `build` module:

```sh
python3 -m build --outdir dist
python3 -m twine check dist/*
```

After an authorized PyPI upload and verification of the released package,
use the official [MCP publisher](https://modelcontextprotocol.io/registry/quickstart)
to validate and publish the metadata:

```sh
mcp-publisher validate server.json
mcp-publisher login github
mcp-publisher publish server.json
```

The PyPI README ownership marker above is required to match the server name.
Publishing requires a PyPI account with permission for `dwork-mcp`, and GitHub
authentication for the `io.github.hayyaun` namespace. Registry publishing is
a separate action from uploading the PyPI distribution.

## Maintainer release workflow

The repository workflow `publish-mcp.yml` builds and tests the dedicated package,
publishes it via PyPI Trusted Publishing, and publishes the registry metadata via
GitHub OIDC. Configure PyPI's pending Trusted Publisher for project `dwork-mcp`,
repository `hayyaun/dwork`, workflow `publish-mcp.yml`, and environment `pypi-mcp`
before the first release. Dispatch only from `main` and provide the exact MCP
distribution version. The registry-only option retries metadata publication
when the matching package already exists on PyPI. No long-lived token is needed.
