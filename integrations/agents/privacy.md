# Dwork agent integration privacy

Dwork's optional plugins contain the Dwork configuration skill and, in the
local MCP variant, the project's read-only stdio MCP server. The plugin
does not host a web service, establish an inbound network listener, collect
analytics, or send data to the Dwork maintainers.

The local server reads the installed Dwork CLI's registered-workspace
inventory and preview summaries. It can expose registered names, local paths,
service state and counts to the MCP client you enable. It does not return raw
environment values, process credentials, configuration contents or raw plan
output. Discovery is disabled unless the operator explicitly supplies allowed
local scan roots when configuring the standalone server. Lifecycle tooling
returns commands for the user to review and run separately; it does not apply
them.

The host agent may send tool output, prompts and project files to its model
provider according to its settings and policies. Review the host's privacy
settings before enabling local tools in a project containing private
information. Skill-only packages do not start the MCP server; their guidance
is used by the host agent and its normal authorized project tools. Installing
the skill does not install Dwork or grant additional access.

The upstream distribution channels may separately handle account,
installation and usage information according to their own policies.
Disable or uninstall the plugin to stop exposing local workspace observations.
Uninstalling the plugin does not remove your Dwork CLI or project registry.

Report any security or privacy concern to the maintainers via the project's
[GitHub repository](https://github.com/hayyaun/dwork).
