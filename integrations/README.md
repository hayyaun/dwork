# Dwork integrations

[Project home](../README.md) · [CLI usage](../docs/usage/README.md)

Dwork is the lifecycle engine. These independent, optional clients use its public
CLI contracts instead of reimplementing workspace ownership, Compose discovery,
locks, host service supervision, or readiness. You can use any combination of
clients with the same registered workspaces, or only the CLI.

Install [Dwork CLI 0.7.0+](../README.md#install) before connecting any of these clients.

| Client | Where it runs | Purpose | Install / availability |
| --- | --- | --- | --- |
| [Noctalia](noctalia/dwork/README.md) | Noctalia shell on Linux | Desktop workspace manager and optional local IPC | Source; [community submission pending](https://github.com/noctalia-dev/community-plugins/discussions/2017) |
| [VS Code](vscode/README.md) | Linux/macOS, or VS Code connected to WSL | Editor workspace picker, sidebar, and lifecycle commands | [VS Code Marketplace](https://marketplace.visualstudio.com/items?itemName=hayyaun.dwork) · [Open VSX](https://open-vsx.org/extension/hayyaun/dwork) |
| [MCP](mcp/README.md) | A local MCP-capable client with access to Dwork | Read-only workspace discovery and planning | [PyPI](https://pypi.org/project/dwork-mcp/) · [MCP Registry entry](https://registry.modelcontextprotocol.io/v0.1/servers?search=io.github.hayyaun%2Fdwork) |
| [Raycast](raycast/README.md) | macOS | Quick launcher workspace management | Source preview; not yet published to the Store |
| [Tray companion](../docs/companion/README.md) | Linux/macOS, or a Windows host using WSL2 | System tray workspace controls | [Installation guide](../docs/installation/README.md#optional-native-tray) |

## Integration contract

- Use [schema-version 1 JSON](../docs/json/README.md), never scrape tables for
  ownership or counts. Treat missing/unknown data as unknown, not zero.
- Keep inventory and optional resource sampling separate. Observation does not
  imply authorization or readiness.
- All lifecycle actions go through Dwork's normal command, ownership checks,
  locks, and confirmations; never stop containers or services directly.
- A preview is not an approval. Clients must present fresh CLI-generated consent
  requests through a real human interface, or hand over to the interactive CLI.
  MCP tool parameters and remembered approvals are not substitutes for that consent.
- Invoke the configured local executable with literal argument arrays, not shell
  command construction. Keep client settings, dependency installation, and
  distribution independent of the core CLI and each other.

See the individual READMEs for platform support, local development and verification.
Published clients are distributed independently of the Dwork CLI; source-only
clients are explicitly marked above.
