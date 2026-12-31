# Dwork for Claude Code, Codex and Agent Skills

Install the same Dwork configuration skill and optional read-only MCP tools
as a local plugin, without replacing the core CLI or adding another service.
The repository is an independent marketplace for both clients. These are not
listings in the public Claude or OpenAI directories.

## Requirements and trust

Install [Dwork CLI 0.7.0+](../../docs/installation/README.md) separately, with
Python 3.10+ for the MCP server. Run it beside your installed CLI on Linux,
macOS or inside WSL2. Both `python3` and the `dwork` executable must be on
the local agent process's PATH, not just available as interactive shell aliases.
Dwork's macOS host-task runtime has its own Python version requirements.
A cloud agent or native Windows process cannot use these plugins to control
another machine's local workspaces.

Both plugins use the existing [Dwork skill](../../skills/dwork/SKILL.md) and
the same dependency-free [MCP implementation](../mcp/README.md). Claude Code
launches the bundled source; the Codex repository marketplace launches the separately
installed `dwork-mcp` console entry point for compatibility across Codex
local runtime versions. The local MCP server starts only when enabled.
Neither plugin installs an executable or Python package nor runs lifecycle hooks. It offers only four read tools:
list, status, restricted scan and plan. The bundled local server has no scan
roots configured, so discovery is disabled; configure explicitly scoped roots
with the standalone MCP integration if needed. To choose an explicit Dwork
executable or use a custom server configuration, use the standalone MCP setup
and disable the duplicate bundled server.

Inventory exposes local workspace names and paths to the client. Enable the
plugin only in a client you trust. Plans are dry runs, not consent; the server
does not apply them. Start and switch handoff commands include
`--confirm-plan` so the user reviews a fresh plan in their terminal. Do not
execute returned commands silently. Lock/unlock require explicit manual
terminal commands. See the [privacy notice](privacy.md).

Do not install another copy of the same skill or enable another Dwork MCP server
in the same client unless you intentionally want distinct configurations.

## Claude Code

Add the independent marketplace and install its plugin:

```sh
claude plugin marketplace add hayyaun/dwork
claude plugin install dwork@hayyaun-dwork
```

Reload plugins (or start a fresh Claude Code session) and invoke the
namespaced skill `/dwork:dwork`. Inspect the MCP connection with `/mcp`.
Ask “List my registered Dwork workspaces” or “Preview switching to my sample
workspace; do not apply the plan.” The local CLI and registry must be available.
If the local MCP server is unavailable, the bundled configuration skill remains
usable for reviewing YAML.

Test directly from a checkout, without installing in your persistent profile:

```sh
claude plugin validate .
claude --plugin-dir .
```

Update with `claude plugin update dwork@hayyaun-dwork` or uninstall with
`claude plugin uninstall dwork@hayyaun-dwork`. The CLI and projects are not
removed. See [Claude's plugin publishing guide](https://code.claude.com/docs/en/plugins/publish).

## Codex / ChatGPT desktop (local execution)

Install the published [MCP package](https://pypi.org/project/dwork-mcp/) into a
user-owned Python environment (for example, `pipx install dwork-mcp==0.1.0`) and
ensure its `dwork-mcp` entry point is on the Codex process's PATH. The source
marketplace uses this explicit prerequisite rather than relying on plugin-root
variable expansion in local stdio command arguments or auto-downloading a
package at the start of a conversation.

For a Codex CLI exposing the plugin commands:

```sh
codex plugin marketplace add hayyaun/dwork
codex plugin add dwork@hayyaun-dwork
codex plugin list --marketplace hayyaun-dwork
```

Recent ChatGPT desktop versions can discover the same repo marketplace in their
Plugins Directory. Open the Dwork marketplace, install the plugin, use a local
thread and restart/reload the client as needed. The installed plugin includes
the Dwork skill and configures the installed local stdio server. Try the same list/preview requests
as above. If supported, invoke `$dwork` or select the skill from the installed
plugin. The plugin does not add an app reference, remote MCP endpoint, hooks,
or background service.

From a checkout, substitute its absolute directory for `hayyaun/dwork` in
the marketplace-add command. For a version without plugin marketplace support,
use the [standalone MCP setup](../mcp/README.md) and the [skill install
guide](../../docs/skills/README.md) separately. Uninstall with
`codex plugin remove dwork@hayyaun-dwork`.
See [OpenAI's packaging guide](https://developers.openai.com/plugins/build/plugins)
for supported marketplace and local installation surfaces.

## skills.sh (skill only)

The existing skill has its own [skills.sh listing](https://www.skills.sh/hayyaun/dwork/dwork).
This distribution does not include the MCP server. To install the instructions
with the open Agent Skills CLI (Node.js 22.20+ and npm/npx):

```sh
npx skills add hayyaun/dwork --skill dwork -g
```

Omit `-g` for a project-local installation. The command and skill are versioned
independently. There is no new duplicate skill; installation and updates use
`skills/dwork` in this repository. skills.sh discovers skills through real
installation activity; do not manufacture installations or rankings.
See [skills.sh documentation](https://www.skills.sh/docs) and
[agent setup](../../docs/skills/README.md).

## Maintainer packages and publication

The repository-root manifests use the same skill and MCP implementation;
there is no vendored copy to keep synchronized. The OpenAI desktop review ZIP
uses the documented portable bundled-server layout instead of the repository
marketplace’s dependency on the installed console command. Verify native desktop
loading of that archive after obtaining eligibility; the tested repository
marketplace does not rely on that archive’s root placeholder. The following command builds
four minimal, reproducible archives from those sources. Each archive contains
the complete skill and its references plus its selected manifest; the two
local MCP variants also include the dependency-free server source and the
OpenAI variants include plugin artwork.

```sh
python3 integrations/agents/package.py --outdir integrations/agents/dist
(cd integrations/agents/dist && sha256sum -c SHA256SUMS)
python3 -B -m unittest discover -s integrations/agents -p 'test_*.py' -v
python3 -B -m unittest discover -s integrations/mcp -p 'test_*.py' -v
```

The tests exercise the exact package launch arguments against Dwork with an
isolated host-only project, confirm the exported read-only tools and an
unchanged registry, and validate archive contents and reproducibility. No
registered user workload starts, stops or changes. Marketplace and desktop
interaction need their respective real clients.

- **Claude directory:** [Anthropic's publishing
  instructions](https://code.claude.com/docs/en/plugins/publish#submit-to-anthropics-directory)
  require a paid Claude plan (appropriate organization permissions on
  Team/Enterprise) and verified organization eligibility for a local MCP
  component. Submit the GitHub plugin at
  [the developer portal](https://claude.ai/directory/manage) only after
  verification, a clean native client test and directory-profile validation
  (`claude plugin validate . --profile directory --strict` using a client
  version that supports it). The upstream official marketplace itself is
  curated and does not take submissions through the developer portal.
  The `claude-skill-only` ZIP contains the configuration skill without local
  MCP tooling; it can be distributed separately, or considered for a genuine
  skill-only listing if the submission route accepts the package/source.
  Do not submit the original full-MCP repository as a skill-only package.
- **OpenAI universal plugin directory:** [Desktop-only submission
  instructions](https://developers.openai.com/plugins/deploy/desktop-only)
  explicitly restrict local MCP to approved partners. Obtain submitting
  organization allowlisting through an OpenAI representative and complete
  developer/business verification before attempting to submit the
  `openai-desktop` ZIP. The `openai-skill-only` ZIP has no MCP configuration
  and still declares desktop-only execution for CLI workflows; use the
  authorized skills-only review route if eligible. If the portal disallows
  the desktop-only flag, the publisher must establish eligibility rather
  than dropping the flag to misrepresent functionality. Neither archive
  implies public eligibility or approval.
- **skills.sh:** the single existing skill listing points to
  `hayyaun/dwork`; no separate marketplace upload is needed.

Keep the two source plugin manifest versions synchronized and increment them
for changes supplied to installed clients. Plugin versions remain independent
of the core CLI and separately released MCP package. For future MCP changes,
re-run both source and archive entry-point tests. Before any directory review,
verify real client installation, consent handoff and the submission metadata
and privacy notice. Public directory listings and marketplace approval are
separate from repository distribution; do not report a submission as a
published listing.
