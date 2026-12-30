# Dwork integrations

[Project home](../README.md) · [CLI usage](../docs/usage/README.md)

Dwork is the lifecycle engine. These independent, optional clients use its public
CLI contracts instead of reimplementing workspace ownership, Compose discovery,
locks, host service supervision, or readiness. You can use any combination of
clients with the same registered workspaces, or only the CLI.

| Client | Where it runs | Purpose |
| --- | --- | --- |
| [Noctalia](noctalia/dwork/README.md) | Noctalia shell on Linux | Desktop workspace manager and optional local IPC |
| [VS Code](vscode/README.md) | Linux/macOS, or VS Code connected to WSL | Editor workspace picker, sidebar, and lifecycle commands |
| [MCP](mcp/README.md) | A local MCP-capable client with access to Dwork | Structured workspace discovery and planning |
| [Raycast](raycast/README.md) | macOS | Quick launcher workspace management |
| [Tray companion](../docs/companion/README.md) | Linux/macOS, or a Windows host using WSL2 | System tray workspace controls |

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
These source integrations do not imply marketplace or store publication.
