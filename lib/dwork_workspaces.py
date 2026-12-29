"""Workspace switching and shutdown, including plans and confirmations."""

from dataclasses import dataclass, replace
from contextlib import contextmanager, nullcontext
from pathlib import Path
import os
import shlex
import shutil
import sys
from typing import Any

from dwork_common import DworkError, color, colored_name
import dwork_common
import dwork_browsers
import dwork_config
import dwork_docker
import dwork_host
import dwork_registry
from dwork_registry_policy import task_protection
import dwork_tasks
import dwork_terminals
from dwork_plans import (
    Action,
    ActionResult,
    ActionStatus,
    ActivationPlan,
    ExecutionResult,
    LaunchTerminal,
    OpenBrowser,
    ShutdownPlan,
    StartContainer,
    StartHostService,
    StopHostService,
    StopContainers,
    StopTask,
    WaitHealthy,
    build_activation_plan,
    shutdown_actions,
)


def task_label(record, entries):
    name = next(
        (e["name"] for e in entries if e["path"] == record["workspace"]), record["workspace"]
    )
    return (
        colored_name(name + "/" + record["title"])
        + " ["
        + colored_name(record["project"])
        + "] (PID "
        + str(record["pid"])
        + ") -> "
        + shlex.join(record["command"])
    )


def keep_projects():
    return {n.strip() for n in os.environ.get("DWORK_KEEP_PROJECTS", "").split(",") if n.strip()}


def plan_shutdown(
    entries,
    target,
    containers,
    keep,
    exclude_workspace=None,
    task_records=None,
    include_workspaces=None,
    host_records=None,
):
    """Select the same owned resources for down and switch, except the destination."""
    candidates = [
        e
        for e in entries
        if e["path"] != exclude_workspace
        and (include_workspaces is None or e["path"] in include_workspaces)
    ]
    managed = dwork_registry.registered_services(candidates, target)
    selected = []
    for item in containers:
        labels = item.get("Config", {}).get("Labels") or {}
        project = labels.get("com.docker.compose.project")
        service = labels.get("com.docker.compose.service")
        if (
            project in managed
            and project not in keep
            and (managed[project] is None or service in managed[project])
            and item["State"]["Status"] in ("running", "restarting", "paused")
        ):
            selected.append(item)
    if task_records is None:

        def controller_error(record, error):
            if (
                record["workspace"] != exclude_workspace
                and (include_workspaces is None or record["workspace"] in include_workspaces)
                and not task_protection(record, entries, keep)
            ):
                raise DworkError(
                    "Cannot inspect tracked task "
                    + task_label(record, entries)
                    + ": "
                    + str(error)
                    + ". Shutdown blocked; no workloads changed. Restore controller access before retrying."
                )

        task_records = dwork_tasks.running(
            dwork_registry.registry_path().parent, on_error=controller_error
        )
    selected_tasks, protected_tasks = [], []
    for record in task_records:
        if record["workspace"] == exclude_workspace or (
            include_workspaces is not None and record["workspace"] not in include_workspaces
        ):
            continue
        reason = task_protection(record, entries, keep)
        if reason:
            protected_tasks.append((record, reason))
        else:
            selected_tasks.append(record)
    hosts = []
    for entry in candidates:
        for member in entry["members"]:
            if dwork_registry.member_locked(entry, member) or member["project"] in keep:
                continue
            for service in reversed(dwork_host.registered(member)):
                if host_records is not None:
                    # Never add newly active services after the user approved a plan.
                    hosts.extend(record for record in host_records if record.service == service)
                    continue
                state = dwork_host.inspect(service)
                if state.state not in {"missing", "inactive", "failed"}:
                    if not state.invocation:
                        raise DworkError(
                            "Could not identify host-service invocation: " + service.unit
                        )
                    hosts.append(StopHostService(service, state))
    return ShutdownPlan(selected, selected_tasks, protected_tasks, hosts)


def show_shutdown_plan(plan, entries):
    for record, reason in plan.protected_tasks:
        print("Keep task (" + reason + "): " + task_label(record, entries))
    for record in plan.tasks:
        print(color("Would stop task: ", "stop") + task_label(record, entries))
    for action in plan.host_services:
        print("Would stop host service: " + action.service.unit + " (" + action.service.cwd + ")")
    for item in plan.containers:
        print(
            color("Would stop: ", "stop")
            + item["Id"][:12]
            + " ("
            + colored_name(dwork_docker.container_name(item))
            + ")"
        )


def recheck_shutdown(plan, entries, target, keep):
    # Lock policy can change while the confirmation prompt is open.
    changed = dwork_registry.refresh_locks(entries)
    allowed = plan_shutdown(
        entries,
        target,
        plan.containers,
        keep,
        task_records=plan.tasks,
        host_records=plan.host_services,
    )
    for item in plan.containers:
        if item not in allowed.containers:
            project = (item.get("Config", {}).get("Labels") or {}).get("com.docker.compose.project")
            print("Skipped stop: " + colored_name(project) + " is now locked.")
    for record, reason in allowed.protected_tasks:
        print("Skipped task (" + reason + "): " + task_label(record, entries))
    return allowed, changed


def action_label(action: Action, entries: list[dict[str, Any]]) -> str:
    """Labels are presentation only; execution and recovery use action types."""
    if isinstance(action, StopTask):
        return "stop task " + task_label(action.record, entries)
    if isinstance(action, StopContainers):
        return "stop containers " + ", ".join(item.identifier for item in action.containers)
    if isinstance(action, StartContainer):
        item = action.container
        return "start " + item.identifier + " (" + item.project + "/" + item.service + ")"
    if isinstance(action, WaitHealthy):
        return "wait for healthy " + ", ".join(action.container_ids)
    if isinstance(action, StartHostService):
        return "start/reuse host service " + action.service.unit
    if isinstance(action, StopHostService):
        return "stop host service " + action.service.unit
    if isinstance(action, LaunchTerminal):
        return (
            "background task " if action.task.window == "none" else "terminal "
        ) + action.task.title
    if isinstance(action, OpenBrowser):
        return "browser " + action.browser.url
    raise TypeError("Unsupported lifecycle action: " + type(action).__name__)


def completed_labels(result: ActionResult, entries: list[dict[str, Any]]) -> list[str]:
    action = result.action
    if isinstance(action, StopTask):
        prefix = (
            "finished task " if result.status is ActionStatus.ALREADY_FINISHED else "stopped task "
        )
        return [prefix + task_label(action.record, entries)]
    if isinstance(action, StopContainers):
        return ["stop " + item.identifier + " (" + item.project + ")" for item in action.containers]
    if isinstance(action, LaunchTerminal):
        return [
            ("launched background task " if action.task.window == "none" else "launched terminal ")
            + action.task.title
        ]
    if isinstance(action, OpenBrowser):
        return ["opened browser " + action.browser.url]
    return [action_label(action, entries)]


def stop_containers(action: StopContainers, operation: str) -> None:
    print(color("Stopping registered workspace containers...", "stop"), flush=True)
    try:
        # Docker accepts multiple IDs; let its supported stop command handle the batch.
        dwork_docker.docker("stop", *(item.identifier for item in action.containers))
    except (DworkError, OSError, ValueError, KeyError, TypeError, KeyboardInterrupt):
        print(
            color(
                operation + " incomplete; the batch may have partially stopped containers.",
                "warning",
                sys.stderr,
            ),
            file=sys.stderr,
        )
        try:
            current = {c["Id"]: c for c in dwork_docker.inventory()}
            for item in action.containers:
                state = (
                    current.get(item.identifier, {})
                    .get("State", {})
                    .get("Status", "not found; inspect manually")
                )
                style = "stop" if state == "exited" else "warning"
                print(
                    color(
                        item.project
                        + "/"
                        + item.service
                        + " / "
                        + item.identifier[:12]
                        + ": "
                        + state,
                        style,
                        sys.stderr,
                    ),
                    file=sys.stderr,
                )
        except (DworkError, OSError, ValueError, KeyError, TypeError):
            print(
                "Could not refresh state; check docker ps --all before retrying.", file=sys.stderr
            )
        raise
    for item in action.containers:
        print(
            color(
                "Stopped: " + item.project + "/" + item.service + " / " + item.identifier[:12],
                "stop",
            ),
            flush=True,
        )


def execute_action(
    result: ActionResult, entries: list[dict[str, Any]], operation: str
) -> ActionStatus:
    action = result.action
    if isinstance(action, StopTask):
        record = action.record
        try:
            stopped = dwork_tasks.stop(record, dwork_registry.registry_path().parent)
            print(
                color("Stopped task: " if stopped else "Task already finished: ", "stop")
                + task_label(record, entries),
                flush=True,
            )
            return ActionStatus.COMPLETED if stopped else ActionStatus.ALREADY_FINISHED
        except (OSError, ValueError, KeyError, TypeError, DworkError) as error:
            raise DworkError(
                operation
                + " incomplete while stopping "
                + record["title"]
                + ": "
                + str(error)
                + ". Earlier tasks may have stopped; inspect dwork down --dry-run before retrying."
            ) from error
    if isinstance(action, StopContainers):
        stop_containers(action, operation)
    elif isinstance(action, (StartContainer, WaitHealthy)):
        label = action_label(action, entries)
        style = "start" if isinstance(action, StartContainer) else "warning"
        print("Executing: " + color(label, style), flush=True)
        if isinstance(action, StartContainer):
            dwork_docker.docker("start", action.container.identifier)
            print(color("Started: " + label.removeprefix("start "), style), flush=True)
        else:
            dwork_docker.wait_healthy(action.container_ids, action.timeout)
    elif isinstance(action, StartHostService):
        print("Executing: " + action_label(action, entries), flush=True)
        started = dwork_host.ensure_ready(action.service)
        print(
            ("Started and ready: " if started else "Already active and ready: ")
            + action.service.unit,
            flush=True,
        )
    elif isinstance(action, StopHostService):
        stopped = dwork_host.stop(action.service, action.state)
        print(
            ("Stopped host service: " if stopped else "Host service already stopped: ")
            + action.service.unit,
            flush=True,
        )
        return ActionStatus.COMPLETED if stopped else ActionStatus.ALREADY_FINISHED
    elif isinstance(action, LaunchTerminal):
        task = action.task
        background = task.window == "none"
        if not dwork_terminals.confirm_terminal(task):
            print(
                ("Skipped background task: " if background else "Skipped terminal: ")
                + colored_name(task.title),
                flush=True,
            )
            return ActionStatus.SKIPPED
        print(
            ("Starting background task: " if background else "Opening terminal: ")
            + colored_name(task.title),
            flush=True,
        )
        result.supervisor_pid = dwork_terminals.open_terminal(task, launch=action.launch)
        if background:
            print(
                "Started background task: "
                + colored_name(task.title)
                + " (supervisor PID "
                + str(result.supervisor_pid)
                + ")",
                flush=True,
            )
    elif isinstance(action, OpenBrowser):
        browser = action.browser
        if not dwork_browsers.confirm_browser(browser):
            print("Skipped browser: " + browser.url, flush=True)
            return ActionStatus.SKIPPED
        if browser.wait_url is not None:
            print("Waiting for HTTP readiness: " + browser.wait_url, flush=True)
        dwork_browsers.wait_ready(browser)
        print("Opening " + dwork_browsers.browser_label(browser) + ": " + browser.url, flush=True)
        dwork_browsers.open_browser(browser, launch=action.launch)
    else:
        raise TypeError("Unsupported lifecycle action: " + type(action).__name__)
    return ActionStatus.COMPLETED


def execute_actions(
    result: ExecutionResult,
    entries: list[dict[str, Any]],
    operation: str,
    *,
    contexts: dict[int, dict[str, Any]] | None = None,
) -> ExecutionResult:
    """Record every outcome without replaying an already-used execution result."""
    if any(item.status is not ActionStatus.PENDING for item in result.results):
        raise ValueError("Execution result has already been used; build and approve a fresh plan.")
    for item in result.results:
        result.current = item
        item.status = ActionStatus.RUNNING
        try:
            entry = contexts.get(id(item.action)) if contexts is not None else None
            with registered_environment(entry) if entry is not None else nullcontext():
                item.status = execute_action(item, entries, operation)
        except (DworkError, OSError, ValueError, KeyError, TypeError, KeyboardInterrupt) as error:
            item.status = (
                ActionStatus.INTERRUPTED
                if isinstance(error, KeyboardInterrupt)
                else ActionStatus.FAILED
            )
            item.error = str(error)
            raise
    result.current = None
    return result


def stop_workspaces(
    plan: ShutdownPlan, entries: list[dict[str, Any]], operation: str
) -> ExecutionResult:
    """Switch and down use the same typed actions and executor."""
    return execute_actions(ExecutionResult(shutdown_actions(plan)), entries, operation)


def report_failure(
    result: ExecutionResult, plan: ActivationPlan, entries: list[dict[str, Any]]
) -> None:
    current = result.current.action if result.current is not None else None
    step = (
        "workspace shutdown"
        if isinstance(current, (StopTask, StopContainers, StopHostService))
        else action_label(current, entries)
        if current is not None
        else "before execution"
    )
    completed = [label for item in result.completed for label in completed_labels(item, entries)]
    pending = [action_label(item.action, entries) for item in result.pending]
    print(color("Switch incomplete at: " + step, "warning", sys.stderr), file=sys.stderr)
    print("Completed: " + ("; ".join(completed) or "none"), file=sys.stderr)
    print("Not confirmed complete: " + ("; ".join(pending) or "none"), file=sys.stderr)
    print(
        "The interrupted or failed operation may have changed state; inspect before retrying.",
        file=sys.stderr,
    )
    print(
        "No automatic rollback was attempted. Inspect tracked host commands with dwork down --dry-run.",
        file=sys.stderr,
    )
    try:
        current_inventory = dwork_docker.inventory() if plan.inventory else []
        running = [
            (
                (item.get("Config", {}).get("Labels") or {}).get("com.docker.compose.project", "?")
                + "/"
                + item["Id"][:12]
            )
            for item in current_inventory
            if item["State"]["Status"] in ("running", "restarting")
        ]
        print("Still running/restarting: " + (", ".join(running) or "none"), file=sys.stderr)
    except (DworkError, OSError, ValueError, KeyError, TypeError):
        print("Could not refresh container state; check docker ps --all.", file=sys.stderr)
    print(
        "Inspect current state: dwork status; preview a retry: dwork --dry-run (use the same Compose options).",
        file=sys.stderr,
    )
    for item in result.completed:
        if isinstance(item.action, StopContainers):
            for container in item.action.containers:
                print(
                    "To restore the stopped container if appropriate: docker start "
                    + container.identifier,
                    file=sys.stderr,
                )
    print(
        "For a failed container: docker inspect <container-id> and docker logs --tail 50 <container-id>.",
        file=sys.stderr,
    )


def execute_activation(
    plan: ActivationPlan,
    entries: list[dict[str, Any]],
    *,
    result: ExecutionResult | None = None,
    contexts: dict[int, dict[str, Any]] | None = None,
) -> ExecutionResult:
    result = result if result is not None else ExecutionResult(plan.actions)
    if result.actions != plan.actions:
        raise ValueError("Execution actions do not match the activation plan.")
    try:
        return execute_actions(result, entries, "Switch", contexts=contexts)
    except (DworkError, OSError, ValueError, KeyError, TypeError, KeyboardInterrupt):
        report_failure(result, plan, entries)
        raise


def down_workspaces(entries, preview, names=None):
    """Stop selected registered resources, or the existing all-workspace scope."""
    selected = dwork_registry.select_registrations(entries, names) if names else entries
    if names:
        for entry in selected:
            dwork_registry.check_ownership(entries, entry)
    locks_changed = dwork_registry.refresh_locks(entries)
    has_compose = any(e["target"] is not None for e in selected)
    target = dwork_docker.docker_target() if has_compose else None
    containers = dwork_docker.inventory() if has_compose else []
    if has_compose:
        dwork_docker.show_target()
    keep = keep_projects()
    plan = plan_shutdown(
        entries,
        target,
        containers,
        keep,
        include_workspaces={e["path"] for e in selected} if names else None,
    )
    if names:
        print("Selected workspaces: " + ", ".join(colored_name(e["name"]) for e in selected))
    print(
        "Down plan: "
        + str(len(plan.containers))
        + " container(s), "
        + str(len(plan.tasks))
        + " tracked command(s) to stop across registered workspaces."
    )
    print("Protected projects (DWORK_KEEP_PROJECTS): " + (", ".join(sorted(keep)) or "none"))
    print(
        "Locked projects: " + (", ".join(dwork_registry.locked_projects(entries, target)) or "none")
    )
    show_shutdown_plan(plan, entries)
    if plan.host_services:
        print("Host services to stop: " + str(len(plan.host_services)))
    if not plan.containers and not plan.tasks and not plan.host_services:
        if locks_changed and not preview:
            dwork_registry.save_registry(entries)
        print("No registered containers or tracked commands need stopping.")
        return 0
    if preview:
        return 0
    if not dwork_common.confirm_action(
        "Stop all listed containers and tracked commands?"
        if not plan.host_services
        else "Stop all listed containers, tracked commands, and host services?"
    ):
        print("Cancelled; nothing changed.")
        return 0
    plan, changed = recheck_shutdown(plan, entries, target, keep)
    if changed or locks_changed:
        dwork_registry.save_registry(entries)
    stop_workspaces(plan, entries, "Down")
    if plan.containers:
        print(
            "Stopped "
            + str(len(plan.containers))
            + " container(s). Registrations, containers, networks, and volumes were kept."
        )
    else:
        print("Down finished. Terminal windows were left open.")
    return 0


@dataclass(frozen=True)
class PreparedActivation:
    plan: ActivationPlan
    candidate: dict[str, Any]
    existing: dict[str, Any] | None
    discovered: bool
    locks_changed: bool
    shutdown_target: dict[str, Any] | None
    keep: set[str]
    confirm_activation: bool
    skip_activation_confirmation: bool
    start_only: bool


@contextmanager
def registered_environment(entry):
    """Restore one registration's invocation context without changing task ownership."""
    original = Path.cwd()
    try:
        os.chdir(entry["path"])
        with dwork_config.compose_environment(entry["environment"]):
            yield
    finally:
        os.chdir(original)


def registry_command(
    directory,
    options,
    mode,
    preview,
    name,
    entries,
    *,
    start_only=False,
    prepare_only=False,
    group_switch=False,
    force_confirm=False,
):
    if mode in ("switch", "forget") or (mode == "up" and name is not None):
        entry = next((e for e in entries if e["name"] == name), None)
        if entry is None:
            raise DworkError("Unknown workspace: " + str(name) + ". Run dwork list.")
        if mode == "forget":
            dwork_registry.save_registry([e for e in entries if e is not entry])
            print(
                "Forgot "
                + colored_name(name)
                + ". Containers, terminals, and project files were left alone."
            )
            return 0
        directory = Path(entry["path"])
        if not directory.is_dir():
            raise DworkError(
                "Workspace directory unavailable: "
                + str(directory)
                + ". Forget it and register the new location after a move."
            )
        original = Path.cwd()
        try:
            os.chdir(directory)
            with dwork_config.compose_environment(entry["environment"]):
                return switch_workspace(
                    directory,
                    entry["options"],
                    mode,
                    preview,
                    entries,
                    name,
                    start_only=start_only,
                    prepare_only=prepare_only,
                    group_switch=group_switch,
                    force_confirm=force_confirm,
                )
        finally:
            os.chdir(original)
    return switch_workspace(
        directory, options, mode, preview, entries, name, force_confirm=force_confirm
    )


def prepare_launches(plan: ActivationPlan) -> ActivationPlan:
    """Attach preflighted commands before any consent, persistence, or shutdown."""
    terminals = dwork_terminals.preflight_terminals([action.task for action in plan.terminals])
    browsers = dwork_browsers.preflight_browsers([action.browser for action in plan.browsers])
    return replace(
        plan,
        terminals=tuple(
            replace(action, launch=launch)
            for action, launch in zip(plan.terminals, terminals, strict=True)
        ),
        browsers=tuple(
            replace(action, launch=launch)
            for action, launch in zip(plan.browsers, browsers, strict=True)
        ),
    )


def switch_workspace(
    directory,
    options,
    mode,
    preview,
    entries,
    name=None,
    *,
    start_only=False,
    prepare_only=False,
    group_switch=False,
    force_confirm=False,
):
    known = next((e for e in entries if e["path"] == str(directory)), None)
    direct = bool(known and known.get("direct", False))
    workspaces, discovered = (
        ([dwork_config.load_workspace(directory, options)], False)
        if direct
        else dwork_config.discover(directory, options)
    )
    root = (
        directory if direct else dwork_config.registration_directory(directory, options, discovered)
    )
    if root != directory:
        directory = root
        workspaces, discovered = dwork_config.discover(directory, options)
    active = {w.name: w for w in workspaces if w.enabled}
    if len(active) != sum(w.enabled for w in workspaces):
        raise DworkError(
            "Child directories resolve to the same Compose project; use explicit Compose options."
        )
    if active and not shutil.which("docker"):
        raise DworkError("docker is not available.")
    if mode == "status":
        containers = dwork_docker.inventory() if active else []
        if active:
            dwork_docker.show_target()
        dwork_docker.show_status(workspaces, containers)
        for workspace in workspaces:
            for service in workspace.host_services:
                print("Host service " + service.unit + ": " + dwork_host.inspect(service).state)
        return 0
    locks_changed = dwork_registry.refresh_locks(entries)
    target = dwork_docker.docker_target() if active else None
    existing = next((e for e in entries if e["path"] == str(directory)), None)
    direct = bool(existing and existing.get("direct", False))
    default_name = workspaces[0].name if len(workspaces) == 1 else directory.name
    if not discovered and len(workspaces) == 1:
        default_name = workspaces[0].registration_name or default_name
    name = name or (existing["name"] if existing else default_name)
    dwork_registry.validate_workspace_name(name)
    candidate = dwork_registry.registration(
        directory, options, workspaces, target, name, direct=direct
    )
    if existing and "temporary_locked" in existing:
        candidate["temporary_locked"] = existing["temporary_locked"]
    if any(e["name"] == name and e["path"] != candidate["path"] for e in entries):
        raise DworkError(
            "Workspace name already registered: "
            + name
            + ". Use dwork register NAME with a unique name."
        )
    dwork_registry.check_ownership(entries, candidate)
    if mode == "register":
        for workspace in workspaces:
            for service in workspace.host_services:
                dwork_host.preflight(service)
        dwork_registry.save_registry(
            [e for e in entries if e["path"] != candidate["path"]] + [candidate]
        )
        print(
            "Registered "
            + colored_name(name)
            + " at "
            + str(directory)
            + ". No containers or terminals changed."
        )
        return 0
    if existing and candidate != existing:
        raise DworkError(
            "Workspace configuration or Docker target changed since registration."
            + " Review dwork --dry-run after running dwork register "
            + name
            + " with the intended Compose options; nothing changed."
        )
    if mode == "switch" and not existing:
        raise DworkError(
            "Workspace registration no longer matches its directory; register it again."
        )
    # Validate all host-service destinations before any outgoing shutdown or consent.
    for workspace in workspaces:
        for service in workspace.host_services:
            state = dwork_host.preflight(service)
            print("Host service " + service.unit + ": " + state.state)
    # A host-only destination must also shut down outgoing Compose workspaces.
    has_compose = bool(active) or (not start_only and any(e["target"] is not None for e in entries))
    shutdown_target = target if active else (dwork_docker.docker_target() if has_compose else None)
    containers = dwork_docker.inventory() if has_compose else []
    if has_compose:
        dwork_docker.show_target()
    keep = keep_projects()
    shutdown = (
        ShutdownPlan([], [], [])
        if start_only
        else plan_shutdown(
            entries, shutdown_target, containers, keep, exclude_workspace=str(directory)
        )
    )
    plan = build_activation_plan(
        directory.resolve(),
        [replace(workspace, directory=workspace.directory.resolve()) for workspace in workspaces],
        containers,
        shutdown,
        preview=preview,
    )
    shutdown = plan.shutdown
    starts = plan.starts
    tasks = [action.task for action in plan.terminals]
    browsers = [action.browser for action in plan.browsers]
    if not preview:
        plan = prepare_launches(plan)
    if discovered:
        print("Projects found in immediate subdirectories:")
        for w in workspaces:
            print("  " + str(w.directory.relative_to(directory)) + " -> " + colored_name(w.name))
    else:
        print(
            "Current Compose project: " + colored_name(workspaces[0].name)
            if active
            else "Current workspace: " + colored_name(workspaces[0].name) + " (Compose disabled)"
        )
    for warning in plan.warnings:
        print(color("Warning: " + warning, "warning", sys.stderr), file=sys.stderr)
    print(
        ("Start plan: " if start_only else "Switch plan: ")
        + str(len(shutdown.containers))
        + " stop(s), "
        + str(len(starts))
        + " start(s), "
        + str(len(tasks))
        + " terminal task(s), "
        + str(len(browsers))
        + " browser URL(s)."
    )
    print("Tracked commands to stop: " + str(len(shutdown.tasks)))
    if shutdown.host_services or plan.host_services:
        print(
            f"Host services: {len(shutdown.host_services)} stop(s), {len(plan.host_services)} start/reuse(s)."
        )
    if start_only:
        print(
            "Member activation; outgoing shutdown is shown in the combined group plan."
            if group_switch
            else "Other registered workspaces are left running."
        )
    else:
        if has_compose:
            print(
                "Scope: container stops affect only other registered workspaces on this Docker target."
            )
        print("Tracked command stops affect other registered workspaces on this machine.")
    if existing is None:
        print("Would register workspace: " + colored_name(name) + " -> " + str(directory))
    print("Protected projects (DWORK_KEEP_PROJECTS): " + (", ".join(sorted(keep)) or "none"))
    print(
        "Locked projects: "
        + (", ".join(dwork_registry.locked_projects(entries, shutdown_target)) or "none")
    )
    show_shutdown_plan(shutdown, entries)
    for action in starts:
        item = action.container
        print(
            color("Would start existing: ", "start")
            + item.identifier[:12]
            + " ("
            + colored_name(item.project + "/" + item.service)
            + ")"
        )
    for action in plan.host_services:
        service = action.service
        print("Would start or reuse host service: " + service.unit + " in " + service.cwd)
        if service.command:
            print("  Command if missing: " + shlex.join(service.command))
        if service.environment:
            print(
                "  Environment override names: " + ", ".join(key for key, _ in service.environment)
            )
        if service.containers:
            print("  Wait for healthy Compose services: " + ", ".join(service.containers))
        if service.dependencies:
            print("  Wait for host services: " + ", ".join(service.dependencies))
        if service.health_url:
            print("  HTTP readiness: " + service.health_url)
    for task in tasks:
        if task.healthy:
            print(
                "Would wait for healthy: "
                + ", ".join(task.healthy)
                + " (timeout "
                + str(task.timeout)
                + "s)"
            )
        confirmation = " [confirmation required]" if task.confirm else " [confirm: false]"
        label = "Would run detached: " if task.window == "none" else "Would open terminal: "
        print(
            label
            + colored_name(task.title)
            + " -> "
            + color(shlex.join(task.command), "bold")
            + " in "
            + str(task.cwd)
            + confirmation
        )
    for browser in browsers:
        confirmation = " [confirmation required]" if browser.confirm else " [confirm: false]"
        print(
            "Would open "
            + dwork_browsers.browser_label(browser)
            + ": "
            + browser.url
            + confirmation
        )
        if browser.wait_url is not None:
            print(
                "Would wait for HTTP readiness: "
                + browser.wait_url
                + " (timeout "
                + str(browser.timeout)
                + "s)"
            )
    if (
        not shutdown.containers
        and not shutdown.tasks
        and not shutdown.host_services
        and not starts
        and not plan.host_services
        and not tasks
        and not browsers
    ):
        print("No container changes needed.")
    # First-time activation already asks for combined registration/switch consent;
    # discovered groups retain their separate group prompt. Child opt-outs must
    # not silently approve a parent-directory group switch.
    confirm_activation = (
        force_confirm
        or mode == "up"
        or (mode == "activate" and existing is not None and not discovered)
    )
    skip_activation_confirmation = (
        not force_confirm and not discovered and not workspaces[0].confirm
    )
    if confirm_activation:
        print(
            "Workspace activation confirmation: "
            + ("skipped (confirm: false)" if skip_activation_confirmation else "required")
        )
    prepared = PreparedActivation(
        plan,
        candidate,
        existing,
        discovered,
        locks_changed,
        shutdown_target,
        keep,
        confirm_activation,
        skip_activation_confirmation,
        start_only,
    )
    if prepare_only:
        return prepared
    if preview:
        return 0
    return apply_prepared_activation(prepared, entries)


def confirm_prepared_activation(prepared, *, named=False):
    prompt = (
        "Apply the listed workspace plan for " + colored_name(prepared.candidate["name"]) + "?"
        if named
        else "Apply the listed workspace plan?"
    )
    if (
        prepared.confirm_activation
        and not prepared.skip_activation_confirmation
        and not dwork_common.confirm_action(prompt)
    ):
        print("Cancelled; nothing changed.")
        return False
    if prepared.discovered:
        if not dwork_common.confirm_action(
            "Start all listed projects in " + prepared.candidate["name"] + " together?"
            if prepared.start_only
            else "Switch all listed projects together?"
        ):
            print("Cancelled; nothing changed.")
            return False
    return True


def apply_prepared_activation(prepared, entries, *, confirmed=False):
    if not confirmed and not confirm_prepared_activation(prepared):
        return 0
    candidate, existing, plan = prepared.candidate, prepared.existing, prepared.plan
    if existing is None:
        if not dwork_registry.confirm_registration(candidate):
            print("Cancelled; no workspace registered and no containers or terminals changed.")
            return 0
        entries.append(candidate)
    if prepared.start_only:
        shutdown = plan.shutdown
        changed = dwork_registry.refresh_locks(entries)
    else:
        shutdown, changed = recheck_shutdown(
            plan.shutdown, entries, prepared.shutdown_target, prepared.keep
        )
    if existing is None or changed or prepared.locks_changed:
        dwork_registry.save_registry(entries)
    if existing is None:
        print("Registered " + colored_name(candidate["name"]) + " at " + str(plan.directory) + ".")
    execute_activation(replace(plan, shutdown=shutdown), entries)
    return 0


def prepare_registered_workspaces(
    entries, names, preview, *, group_switch=False, force_confirm=False
):
    """Resolve and preflight the entire selection before any mutation or consent."""
    selected = dwork_registry.select_registrations(entries, names)
    for entry in selected:
        if not Path(entry["path"]).is_dir():
            raise DworkError(
                "Workspace directory unavailable: "
                + entry["path"]
                + ". Forget it and register the new location after a move."
            )
    prepared = [
        registry_command(
            Path(entry["path"]),
            [],
            "up",
            preview,
            entry["name"],
            entries,
            start_only=True,
            prepare_only=True,
            group_switch=group_switch,
            force_confirm=force_confirm,
        )
        for entry in selected
    ]
    return selected, prepared


def up_registered_workspaces(entries, names, preview, *, force_confirm=False):
    """Prepare and approve all named destinations before starting any of them."""
    selected, prepared = prepare_registered_workspaces(
        entries, names, preview, force_confirm=force_confirm
    )
    if preview:
        return 0
    if not all(confirm_prepared_activation(item, named=True) for item in prepared):
        return 0
    original = Path.cwd()
    try:
        for entry, item in zip(selected, prepared, strict=True):
            os.chdir(item.plan.directory)
            with dwork_config.compose_environment(entry["environment"]):
                apply_prepared_activation(item, entries, confirmed=True)
    finally:
        os.chdir(original)
    return 0


def switch_registered_group(entries, names, name, preview):
    """Switch once, excluding every destination and retaining member action contexts."""
    selected, prepared = prepare_registered_workspaces(entries, names, preview, group_switch=True)
    has_compose = any(entry["target"] is not None for entry in entries)
    target = dwork_docker.docker_target() if has_compose else None
    containers = dwork_docker.inventory() if has_compose else []
    keep = keep_projects()
    destinations = {entry["path"] for entry in selected}
    shutdown = plan_shutdown(
        entries,
        target,
        containers,
        keep,
        include_workspaces={entry["path"] for entry in entries} - destinations,
    )
    # Each action retains its preflighted launch and registration-owned task metadata.
    # The group supplies selection only; it never becomes a workload owner.
    plan = replace(
        prepared[0].plan,
        workspaces=tuple(workspace for item in prepared for workspace in item.plan.workspaces),
        inventory=tuple(containers),
        shutdown=shutdown,
        starts=tuple(action for item in prepared for action in item.plan.starts),
        gates=tuple(action for item in prepared for action in item.plan.gates),
        host_services=tuple(action for item in prepared for action in item.plan.host_services),
        terminals=tuple(action for item in prepared for action in item.plan.terminals),
        browsers=tuple(action for item in prepared for action in item.plan.browsers),
        warnings=tuple(warning for item in prepared for warning in item.plan.warnings),
    )
    print("Combined group switch plan: " + colored_name(name))
    print("Selected workspaces: " + ", ".join(colored_name(entry["name"]) for entry in selected))
    if has_compose:
        dwork_docker.show_target()
    print("Protected projects (DWORK_KEEP_PROJECTS): " + (", ".join(sorted(keep)) or "none"))
    print(
        "Locked projects: " + (", ".join(dwork_registry.locked_projects(entries, target)) or "none")
    )
    show_shutdown_plan(shutdown, entries)
    print(
        "Group switch: "
        + str(len(shutdown.containers))
        + " container stop(s), "
        + str(len(shutdown.tasks))
        + " tracked command stop(s), "
        + str(len(plan.starts))
        + " start(s). All destination members stay selected."
    )
    if preview:
        return 0
    if not dwork_common.confirm_action(
        "Switch all listed workspaces in group " + name + " together?"
    ):
        print("Cancelled; nothing changed.")
        return 0
    if not all(confirm_prepared_activation(item, named=True) for item in prepared):
        return 0
    shutdown, changed = recheck_shutdown(shutdown, entries, target, keep)
    if changed or any(item.locks_changed for item in prepared):
        dwork_registry.save_registry(entries)
    contexts = {
        id(action): entry
        for entry, item in zip(selected, prepared, strict=True)
        for action in item.plan.actions
    }
    try:
        execute_activation(replace(plan, shutdown=shutdown), entries, contexts=contexts)
    except (DworkError, OSError, ValueError, KeyError, TypeError, KeyboardInterrupt):
        print(
            "Preview a group retry: dwork switch --group " + shlex.quote(name) + " --dry-run",
            file=sys.stderr,
        )
        raise
    return 0
