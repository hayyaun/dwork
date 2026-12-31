# Agent skill

[Project home](../../README.md) · [Install dwork](../installation/README.md) ·
[Configuration](../configuration/README.md)

Install the **dwork** skill so your coding agent can inspect your project's
Compose services and development commands, then create or update `dwork.yml`
with terminal/background tasks, explicitly registered Linux user systemd host
services, and optional browser pages that wait for HTTP readiness. It accounts for macOS Apple Terminal, Linux desktops, and WSL's
Windows terminal/browser routing.

When writing new browser entries, the skill explicitly uses `wait_for: false`
unless you request HTTP readiness checks. Browser choice and confirmation are
independent: it can configure a custom browser, and uses `confirm: false` for
browser or terminal entries only when you ask to skip those prompts.
The skill includes configuration rules and examples; your agent does not need
to work inside the dwork source repository or download its docs on each use.

For a host service, verify the actual unit, project-local working directory,
readiness, and non-secret environment before adopting it. Register explicitly;
never infer consent to stop existing services from a generated YAML file.

Installing the skill and installing the `dwork` command are separate steps.
Install the command using the [normal installation](../installation/README.md)
to preview and run the generated configuration.
For concise walkthroughs, see [Get started](../../README.md#get-started) and
[agent setup](../../README.md#let-your-coding-agent-set-it-up) in the project README.

## Install for your agents

The canonical dwork skill is listed in [skills.sh](https://www.skills.sh/hayyaun/dwork/dwork). Its concise workflow loads bundled configuration and runtime references only when needed. The shell CLI installer prints the optional skill install command after success without executing it. For local Claude Code and Codex plugin packages, including the optional MCP interface, see [Agent plugins](../../integrations/agents/README.md). Installing either package does not authorize workspace activation.

With Node.js 22.20 or newer and npm/npx, run:

```sh
npx skills add hayyaun/dwork --skill dwork -g
```

The [open skills CLI](https://github.com/vercel-labs/skills) lets you choose your
agents, including Codex, Claude Code, Cursor, GitHub Copilot, Gemini CLI,
OpenCode, and its [other supported agents](https://github.com/vercel-labs/skills/blob/main/docs/agents.md).
`-g` installs for your user across projects. Omit it and run the command in your
own project to install a project-scoped skill you can share with teammates.

To target **all agents supported by that installer**, use:

```sh
npx skills add hayyaun/dwork --skill dwork -g --agent '*'
```

To target only Codex, Claude Code, and Cursor:

```sh
npx skills add hayyaun/dwork --skill dwork -g -a codex claude-code cursor
```

The quoted `'*'` is literal, not a shell wildcard. These commands install agent
instructions, not the dwork executable. Use the installer's `--copy` option if
you prefer independent copies over symlinks. Support depends on the agent's
version and skill capabilities; this is not a promise that every AI product
can load skills.

### From a local checkout

To install from a clone, including changes not yet published to GitHub, run
this from the dwork repository root:

```sh
npx skills add ./skills/dwork --skill dwork -g
```

You can add `--agent '*'` here as well. The GitHub commands above become
available after the skill files are published in the repository.

## Manual installation without Node.js

Copy the complete [`skills/dwork/`](../../skills/dwork/) directory, including
`references/`, into your agent's supported skills location. For example:

- **Codex:** `~/.agents/skills/dwork/` for your user, or
  `<your-project>/.agents/skills/dwork/` for one project.
- **Claude Code:** `~/.claude/skills/dwork/` or
  `<your-project>/.claude/skills/dwork/`.
- **Cursor:** `~/.cursor/skills/dwork/` or
  `<your-project>/.cursor/skills/dwork/`.
- **Other agents:** use the agent's documented Agent Skills directory or import
  UI. The installed directory must contain `SKILL.md` and its `references/`
  together. Use the CLI's supported-agent list for known installation paths.

If a dwork skill already exists there, review it before replacing it; preserve
local customizations. Avoid installing multiple copies visible to the same
agent. Install in the environment where the agent runs (for example, inside WSL
for an agent running in WSL). Local user skills do not automatically reach
remote or cloud agents; use their supported sync or project-skill mechanism.

Codex users with `$skill-installer` can also ask it:

```text
Install the dwork skill from https://github.com/hayyaun/dwork/tree/main/skills/dwork
```

Agent-specific documentation:
[Codex](https://learn.chatgpt.com/docs/build-skills),
[Claude Code](https://code.claude.com/docs/en/skills),
[Cursor](https://cursor.com/help/customization/skills).

## Use it in your project

Since CLI 0.6.1, `dwork init` adds a project-local `AGENTS.md` section that
directs coding agents to use dwork for development startup and keep `dwork.yml`
aligned with changes to the project. The optional skill provides more detailed
setup guidance for configuring the workspace.

Open your own project in your agent and ask:

```text
Use the dwork skill to inspect this project and create dwork.yml for its
development workflow. Use its existing commands and Compose services.
```

You can explicitly select `$dwork` in Codex or invoke `/dwork` in Claude Code.
For other agents, use their skill picker or mention the skill by name. If a
newly installed skill is missing, start a new session or reload the agent as
its documentation recommends.

The agent checks commands, directories, services, health prerequisites, and any
requested browser URLs. When dwork is available, it runs `dwork validate` and `dwork --dry-run` and
reports missing prerequisites
instead of installing dependencies or starting the workspace. Review its YAML
and dry-run warnings, then run `dwork` yourself when ready. A normal invocation
asks before registering a new directory and stops other eligible registered
workspaces' tracked commands before their containers and before asking about new
terminal launches. Containers are scoped to the current Docker target; local
tracked commands are considered across saved targets. Browser entries
ask separately after terminal tasks dispatch. Unregistered projects stay running;
use `DWORK_KEEP_PROJECTS`, `locked: true`, or `dwork lock NAME...` for workspaces
you want to keep running. Temporary CLI locks last until `dwork unlock NAME...`
and preserve YAML policy.

The skill also considers whether `dwork.yml` is personal workspace configuration.
It suggests ignoring personal configs with a scoped `.gitignore` entry and asks
before changing ignore rules unless that change was already authorized. Shared
team configs and tracked examples stay tracked. `.git/info/exclude` is an option
for an ignore preference local to one clone; adding an ignore rule never untracks
an existing file.

Use a runtime containing these features: macOS tracked tasks need Python 3.13+
(Linux/WSL need 3.10+). Older dwork releases may reject newer fields; update the
runtime rather than bypassing schema validation. See the
[Homebrew version notes](../../packaging/homebrew/README.md) for stable versus HEAD.
Shared outgoing-command shutdown on switches was added after release 0.3.0;
updating the skill alone does not add it to an older runtime.

## Update or remove

For CLI installations, use `npx skills check` to check for updates,
`npx skills update dwork` to update, or `npx skills remove dwork -g` to remove a
user installation (omit `-g` for project installations). Follow its scope/agent
prompts. For manual installations, replace the complete skill folder after
reviewing local changes, or remove that folder to uninstall. These actions do
not remove dwork or any project's `dwork.yml`.
