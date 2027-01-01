# Dwork for Noctalia

An independent workspace companion for the [Dwork CLI](https://github.com/hayyaun/dwork). It lists registered workspaces, existing container counts and resource usage, registered host services, and optional workspace artwork. Discover existing configurations with Scan, register one selected directory, and use Start, Switch, Stop, Lock or Unlock with Dwork's normal ownership and confirmation rules.

The minimum CLI is Dwork 0.7.0; optional display icons require a CLI version that reports `display.icon`. On older CLI versions, workspaces use the default icon.

## Plugin

| Entry | ID | Access |
| --- | --- | --- |
| Plugin | `hayyaun/dwork` | Enable in Noctalia Plugins. |
| Panel | `manager` | `noctalia msg panel-toggle hayyaun/dwork:manager` |
| Bar widget | `dwork` | Add Dwork to a bar in the layout settings. |
| Shortcut | `toggle` | Add Dwork to the control center shortcuts. |
| Service | `service` | Optional local IPC event `v1` (see below). |

## Usage

Open the panel, search your registered workspaces, or choose Scan to discover candidate directories. Each workspace shows its own container and host-service state; use the action buttons to Start, Switch, Stop, Lock or Unlock. The read-only documentation sample is available via `noctalia msg panel-open hayyaun/dwork:manager sample`; it uses the InShopa, Ekipma, Social Puppy and Tactic project names and bundled illustrative brand marks with synthetic paths, status and metrics, and disables every mutation. No real workspace inventory is queried.

## Requirements

- Noctalia 5.8 or newer (plugin API 63).
- Dwork 0.7.0 or newer (`dwork`, including `~/.local/bin/dwork`) and Python 3 (`python3`).
- Your existing Dwork/Docker setup; no new daemon or network service is installed.

## Local development

From the Dwork source checkout root, after reviewing the source, add a local development source and enable the plugin:

```sh
noctalia msg plugins source add dwork-dev path "$PWD/integrations/noctalia"
noctalia msg plugins enable hayyaun/dwork
noctalia msg panel-open hayyaun/dwork:manager
```

The bar widget and control-center shortcut can also open the panel. Enabling the plugin does not automatically add the widget or start your workspaces.

## Settings

| Setting | Default | Description |
| --- | --- | --- |
| `scan_dirs` | `["~/projects"]` | Scan roots used when the path input is empty. |
| `external_ipc` | `false` | Allow trusted local Noctalia plugins to use this companion's IPC contract. |

## Optional local IPC integration (v1)

The plugin ID is `hayyaun/dwork`, service entry is `service`, and event is `v1`. Other plugins need no Dwork or Python dependency. Enable **External plugin integration** in Dwork settings only if you trust the calling plugins. It is off by default. Local Noctalia plugins execute as the same user; this opt-in is a trust boundary, not a sandbox or per-caller authentication mechanism.

Noctalia 5.8 dispatches `onIpc` events without returning the handler's payload. The v1 bridge therefore uses one-shot correlated JSON replies in `$XDG_RUNTIME_DIR/hayyaun-dwork-ipc-v1/`. A service dispatch acknowledgement is **not** an operation acknowledgement.

Generate a fresh 128-bit random lowercase hexadecimal request ID (32 characters, without hyphens). On Linux, `/proc/sys/kernel/random/uuid` supplies one; use `cat` via runAsync to read the procfs pseudo-file (its reported file size is zero). A request is an object containing `version: 1`, `id`, `method`, and `params`. The response is atomically written as `<id>.json` in the mailbox directory. Validate the matching `version`, `id` and `ok` fields before using `result`; errors use `error: {code, message}` instead. Send a new ID for each distinct request. Duplicate mutation IDs cannot execute twice within the login session. Replies expire after ten minutes, and may be removed by the caller once consumed. Malformed JSON, oversized requests (over 8 KiB), or requests without a valid ID cannot be correlated; the bridge fails without launching Dwork or creating a mailbox reply. Valid IDs on decoded, rejected requests receive their original structured validation error.

For example, from a shell:

```sh
id=$(tr -d '-' </proc/sys/kernel/random/uuid)
payload=$(printf '{"version":1,"id":"%s","method":"capabilities","params":{}}' "$id")
noctalia msg plugin hayyaun/dwork:service all v1 "$payload"
# Poll for the response with a bounded timeout, then read the exact file:
cat "$XDG_RUNTIME_DIR/hayyaun-dwork-ipc-v1/$id.json"
```

In Luau, send the same argv with `noctalia.runAsync({"noctalia", "msg", "plugin", "hayyaun/dwork:service", "all", "v1", payload}, callback)`. After dispatch, use `noctalia.readFileAsync` on the correlated path with bounded polling; no polling is necessary when the integration is idle. Set a query timeout of 35 seconds. The [reference Luau client](examples/client.luau) implements request IDs, bounded polling, response validation, and absence/timeouts; other plugins can reuse it without invoking the Dwork CLI. Call `client.tick()` from the existing update callback; it does no work when idle. For panel entries, explicitly enable `panel.setWantsSecondTicks(true)` while `client.busy()` is true (setting an update interval alone does not start panel ticks). For lower latency, optionally use `panel.setNeedsFrameTick(true)` and throttle `onFrameTick` to a bounded polling interval; turn both off when idle. If the plugin is missing or disabled, fail gracefully and keep your own plugin fully usable. If an action's response is lost, query `operation.status` before retrying; do not generate a new mutation ID blindly.

| Method | Parameters | Result |
| --- | --- | --- |
| `capabilities` | `{}` | Plugin ID, version, CLI availability, external opt-in, supported methods/actions. Available even with external integration disabled. |
| `workspaces.list` | `{"metrics":false}` (optional) | schema-version 1 registered inventory projected onto Dwork's [status contract](https://github.com/hayyaun/dwork/blob/main/schemas/status.schema.json); optional icons/host services/metrics. |
| `workspaces.scan` | `{"roots":["~/projects"]}` (1–8 roots) | `schema_version`, `candidates` (`path`, `kind`), `errors`. Read-only. |
| `workspaces.add` | `{"path":"/absolute/project","confirmed":true}` | `registered`: true. Does not launch workloads. |
| `operation.start` | `{"action":"start","workspace":"project","confirmed":true}` | Operation state, below. Supported actions: `start`, `switch`, `stop`, `lock`, `unlock`. |
| `operation.status` | `{}` or `{"wait":true}` | Current operation state. `wait` adds a 750 ms delay for callback-driven polling. |
| `operation.answer` | `{"operation_id":"…","prompt_id":"…","approve":false}` | `answered`: true; only the exact pending ID can be answered. |

Operation state always has `running`; an idle response has no ID. A session adds `id`, `action`, `name`, optional `output` and `prompt:{id,prompt,pending}`, and after completion `exit_code` (0 means the CLI reported success) and optional `error`. An unreadable or non-object operation state is reported as a failure (exit code 1), not a successful completion. If an in-progress session disappears, the panel stops showing it as busy and offers return to the workspace list. Output is a bounded log tail for display, **not** a machine-parsed status protocol. Query the inventory again after completion. A caller supplies `confirmed:true` only after a deliberate user action; no automatic registration or mutations on opening a panel or refreshing. Start/Switch additionally require the live Dwork plan prompt; relay the exact `prompt_id` and explicit yes/no. Unanswered prompts time out and default to no. Stop/Lock/Unlock and Add also require a user gesture in the caller's UI. No caller should treat IPC dispatch or a pending operation as success.

## Notes

The plugin invokes its bundled, auditable Python adapter and installed Dwork CLI only for explicit operations or inventory, and reads small local icon assets supplied by Dwork. IPC and operation state are in private user-owned runtime directories (`hayyaun-dwork-ipc-v1`, `hayyaun-dwork-noctalia`), including workspace paths, bounded operation output, and exact-ID confirmations. No data leaves the machine through this plugin; Dwork may interact with the user's configured Docker target and project-owned services as documented by Dwork. No idle process polls the CLI. The standalone panel and external integration use the same bridge.

![Native glass panel showing InShopa, Ekipma, Social Puppy and Tactic with synthetic status](assets/preview.webp)

The independent companion evolved from the [MIT Shipyard Workspaces prototype](https://github.com/hayyaun/shipyard). Thanks to [Ishan0121](https://github.com/Ishan0121), original Shipyard author, for reviewing the prototype and proposing the independent IPC design. See [discussion #2011](https://github.com/noctalia-dev/community-plugins/issues/2011).
