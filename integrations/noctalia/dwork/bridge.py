#!/usr/bin/env python3
"""Dwork Noctalia IPC v1: local-only JSON adapter and one-shot response mailbox.

No CLI flags or stdout are a contract with callers. No persistent worker/port;
Noctalia dispatches an event and this helper writes a correlated atomic reply.
"""

import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import time

import workspace_runner as runner

VERSION = 1
MAX_REQUEST = 8192
MAX_RESPONSE = 1_048_576
REQUEST_ID = re.compile(r"[a-f0-9]{32}")
ACTIONS = {"start": "up", "switch": "switch", "stop": "down", "lock": "lock", "unlock": "unlock"}
METHODS = (
    "capabilities",
    "workspaces.list",
    "workspaces.scan",
    "workspaces.add",
    "operation.start",
    "operation.status",
    "operation.answer",
)


class ProtocolError(ValueError):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def require(condition, message, code="invalid_request"):
    if not condition:
        raise ProtocolError(code, message)


def decode_request(raw):
    require(len(raw.encode()) <= MAX_REQUEST, "Request exceeds size limit")
    try:
        return json.loads(raw)
    except (ValueError, RecursionError) as exc:
        raise ProtocolError("invalid_request", "Invalid JSON request") from exc


def validate_request(value):
    require(isinstance(value, dict), "Request must be an object")
    require(
        type(value.get("version")) is int and value["version"] == VERSION,
        "Unsupported protocol version",
        "unsupported_version",
    )
    require(
        isinstance(value.get("id"), str) and REQUEST_ID.fullmatch(value["id"]), "Invalid request ID"
    )
    require(value.get("method") in METHODS, "Unsupported method", "unknown_method")
    # Noctalia may encode an empty Luau table as []; accept only this empty case.
    if value.get("params") == []:
        value["params"] = {}
    require(isinstance(value.get("params", {}), dict), "params must be an object")
    require(set(value) <= {"version", "id", "method", "params"}, "Unexpected request fields")
    return value


def envelope(request_id, result=None, error=None):
    return {
        "version": VERSION,
        "id": request_id,
        "ok": error is None,
        **({"result": result} if error is None else {"error": error}),
    }


def fields(params, allowed, required=()):
    require(
        set(params) <= set(allowed) and set(required) <= set(params),
        "Unexpected or missing parameters",
    )


def text(value, label, maximum=4096):
    require(
        isinstance(value, str)
        and 0 < len(value) <= maximum
        and not any(ord(c) < 32 for c in value),
        f"Invalid {label}",
    )
    return value


def dwork_json(args):
    command = runner.resolve_dwork("")
    try:
        result = subprocess.run(
            [*command, *args],
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=30,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise ProtocolError("timeout", "Dwork query timed out") from exc
    require(result.returncode == 0, "Dwork query failed; inspect Dwork CLI", "cli_error")
    require(
        len(result.stdout.encode()) <= MAX_RESPONSE,
        "Dwork result exceeds size limit",
        "response_too_large",
    )
    try:
        doc = json.loads(result.stdout)
    except (ValueError, RecursionError) as exc:
        raise ProtocolError("incompatible_cli", "Dwork did not return JSON") from exc
    require(
        isinstance(doc, dict) and doc.get("schema_version") == 1,
        "Unsupported Dwork JSON schema",
        "incompatible_cli",
    )
    return doc


def project_fields(value, keys, required=()):
    require(
        isinstance(value, dict) and all(key in value for key in required),
        "Invalid Dwork JSON fields",
        "incompatible_cli",
    )
    return {key: value[key] for key in keys if key in value}


def count(value):
    return type(value) is int and value >= 0


def workspace_snapshot(doc):
    """Explicit projection: preserve v1 fields, never echo arbitrary CLI data."""
    require(
        doc.get("scope") == "registered" and isinstance(doc.get("workspaces"), list),
        "Invalid workspace inventory",
        "incompatible_cli",
    )
    result = []
    for row in doc["workspaces"]:
        item = project_fields(
            row,
            (
                "name",
                "path",
                "status",
                "directory_available",
                "temporary_locked",
                "target",
                "containers",
                "tasks",
                "members",
                "host_services",
                "container_metrics",
                "display",
            ),
            (
                "name",
                "path",
                "status",
                "directory_available",
                "temporary_locked",
                "tasks",
                "members",
            ),
        )
        require(
            all(isinstance(item[k], str) for k in ("name", "path", "status"))
            and all(type(item[k]) is bool for k in ("directory_available", "temporary_locked")),
            "Invalid workspace identity",
            "incompatible_cli",
        )
        item["tasks"] = project_fields(
            item["tasks"], ("running", "unresolved"), ("running", "unresolved")
        )
        require(
            all(count(x) for x in item["tasks"].values()), "Invalid task counts", "incompatible_cli"
        )
        require(isinstance(item["members"], list), "Invalid workspace members", "incompatible_cli")
        item["members"] = [
            project_fields(
                m,
                ("project", "directory", "enabled", "services", "locked", "protected", "kept"),
                ("project", "locked", "protected", "kept"),
            )
            for m in item["members"]
        ]
        if item.get("containers") is not None:
            item["containers"] = project_fields(
                item["containers"], ("running", "total"), ("running", "total")
            )
            c = item["containers"]
            require(
                all(count(x) for x in c.values()) and c["running"] <= c["total"],
                "Invalid container counts",
                "incompatible_cli",
            )
        if item.get("container_metrics") is not None:
            item["container_metrics"] = project_fields(
                item["container_metrics"],
                ("cpu_percent", "memory_bytes", "sampled_containers"),
                ("cpu_percent", "memory_bytes", "sampled_containers"),
            )
        if "host_services" in item:
            require(
                isinstance(item["host_services"], list), "Invalid host services", "incompatible_cli"
            )
            item["host_services"] = [
                project_fields(
                    h, ("name", "driver", "unit", "state"), ("name", "driver", "unit", "state")
                )
                for h in item["host_services"]
            ]
        if "display" in item:
            item["display"] = project_fields(item["display"], ("icon",))
        if item.get("target") is not None:
            item["target"] = project_fields(item["target"], ("context", "daemon"))
        result.append(item)
    docker = project_fields(doc.get("docker", {}), ("available", "target", "error"))
    if docker.get("target") is not None:
        docker["target"] = project_fields(docker["target"], ("context", "daemon"))
    return {"schema_version": 1, "scope": "registered", "workspaces": result, "docker": docker}


def operation_state(state):
    item = project_fields(
        state,
        ("id", "action", "name", "running", "exit_code", "error", "prompt", "output"),
        ("running",),
    )
    reverse = {value: key for key, value in ACTIONS.items()}
    if "action" in item:
        item["action"] = reverse.get(item["action"], item["action"])
    if "prompt" in item:
        item["prompt"] = project_fields(
            item["prompt"], ("id", "prompt", "pending"), ("id", "prompt")
        )
    return item


def dispatch(req, external=False, enabled=False):
    method, params = req["method"], req.get("params", {})
    if method == "capabilities":
        fields(params, ())
        try:
            runner.resolve_dwork("")
            available = True
        except (ValueError, OSError):
            available = False
        return {
            "plugin": "hayyaun/dwork",
            "version": VERSION,
            "available": available,
            "external_enabled": enabled,
            "methods": list(METHODS),
            "actions": list(ACTIONS),
        }
    require(
        not external or enabled,
        "External IPC integration is disabled in Dwork settings",
        "disabled",
    )
    if method == "workspaces.list":
        fields(params, ("metrics",))
        require(type(params.get("metrics", False)) is bool, "metrics must be a Boolean")
        args = ["list", "--json"] + (["--metrics"] if params.get("metrics") else [])
        return workspace_snapshot(dwork_json(args))
    if method == "workspaces.scan":
        fields(params, ("roots",), ("roots",))
        roots = params["roots"]
        require(isinstance(roots, list) and 1 <= len(roots) <= 8, "Provide 1 to 8 scan roots")
        doc = dwork_json(["scan", "--json", "--", *[text(root, "scan root") for root in roots]])
        require(
            isinstance(doc.get("candidates"), list), "Invalid scan inventory", "incompatible_cli"
        )
        return {
            "schema_version": 1,
            "candidates": [
                project_fields(c, ("path", "kind"), ("path", "kind")) for c in doc["candidates"]
            ],
            "errors": doc.get("errors", []),
        }
    if method == "operation.status":
        fields(params, ("wait",))
        require(type(params.get("wait", False)) is bool, "wait must be a Boolean")
        if params.get("wait"):
            time.sleep(0.75)
        root = runner.base_dir(create=False)
        return operation_state(runner.status(root)) if root is not None else {"running": False}
    # Mutations are explicit, not performed during discovery or status. External
    # clients must supply a user gesture/confirmation; up/switch still require
    # the fresh Dwork plan's one-use prompt before anything starts.
    if method == "operation.start":
        fields(params, ("action", "workspace", "confirmed"), ("action", "workspace", "confirmed"))
        require(
            params["confirmed"] is True,
            "Explicit user confirmation required",
            "confirmation_required",
        )
        require(
            isinstance(params["action"], str) and params["action"] in ACTIONS, "Unsupported action"
        )
        return operation_state(
            runner.start(
                runner.base_dir(),
                ACTIONS[params["action"]],
                text(params["workspace"], "workspace", 128),
                "",
            )
        )
    if method == "operation.answer":
        fields(
            params,
            ("operation_id", "prompt_id", "approve"),
            ("operation_id", "prompt_id", "approve"),
        )
        require(type(params["approve"]) is bool, "approve must be a Boolean")
        ids = [text(params[k], k, 32) for k in ("operation_id", "prompt_id")]
        require(all(REQUEST_ID.fullmatch(value) for value in ids), "Invalid operation or prompt ID")
        root = runner.base_dir(create=False)
        require(root is not None, "No matching operation", "stale_prompt")
        return runner.answer(root, *ids, params["approve"])
    if method == "workspaces.add":
        fields(params, ("path", "confirmed"), ("path", "confirmed"))
        require(
            params["confirmed"] is True,
            "Explicit user confirmation required",
            "confirmation_required",
        )
        return runner.add_selected(runner.base_dir(), text(params["path"], "workspace path"), "")
    raise ProtocolError("unknown_method", "Unsupported method")


def process(req, external=False, enabled=False):
    try:
        result = envelope(req["id"], dispatch(req, external, enabled))
        if len(json.dumps(result).encode()) > MAX_RESPONSE:
            raise ProtocolError("response_too_large", "Response exceeds size limit")
        return result
    except ProtocolError as exc:
        return envelope(req["id"], error={"code": exc.code, "message": str(exc)})
    except (OSError, ValueError, TypeError, KeyError) as exc:
        # Runner errors are meaningful; avoid arbitrary paths or subprocess output
        # outside its documented user-facing messages.
        message = (
            str(exc)
            if isinstance(exc, ValueError)
            else "Dwork operation failed; inspect local status"
        )
        return envelope(req["id"], error={"code": "operation_failed", "message": message[:1000]})


def mailbox():
    runtime = os.environ.get("XDG_RUNTIME_DIR")
    require(
        runtime is not None and Path(runtime).is_absolute(),
        "XDG_RUNTIME_DIR is required",
        "runtime_unavailable",
    )
    root = Path(runtime) / "hayyaun-dwork-ipc-v1"
    root.mkdir(mode=0o700, exist_ok=True)
    info = root.lstat()
    require(
        stat.S_ISDIR(info.st_mode) and info.st_uid == os.getuid() and not info.st_mode & 0o077,
        "IPC mailbox must be private and user-owned",
        "runtime_unavailable",
    )
    return root


def publish(req, enabled, validation_error=None):
    root = mailbox()
    key = req["id"]
    reply, claim = root / (key + ".json"), root / (key + ".claim")
    # Read-only requests are replay-safe. Keep claims only for mutations so
    # frequent status polls do not leave a file for every read until logout.
    if reply.exists():
        return
    if (
        req.get("method") in ("operation.start", "operation.answer", "workspaces.add")
        and validation_error is None
    ):
        try:
            fd = os.open(claim, os.O_CREAT | os.O_EXCL | os.O_WRONLY | os.O_NOFOLLOW, 0o600)
        except FileExistsError:
            return
        os.close(fd)
    response = (
        validation_error if validation_error else process(req, external=True, enabled=enabled)
    )
    runner.atomic(reply, response)
    # Expire only old completed replies (mutation claims survive until logout).
    cutoff = time.time() - 600
    for path in root.glob("*.json"):
        try:
            if REQUEST_ID.fullmatch(path.stem) and path.stat().st_mtime < cutoff:
                path.unlink(missing_ok=True)
        except FileNotFoundError:
            pass


def main(argv):
    require(
        len(argv) in (2, 3) and argv[0] in ("local", "external"),
        "Expected local/external JSON request",
    )
    validation_error = None
    # Decode once, after the byte limit. Undecodable or oversized requests
    # cannot safely identify a caller; keep the original protocol error.
    raw = decode_request(argv[1])
    try:
        req = validate_request(raw)
    except ProtocolError as exc:
        # Reply to valid correlated IDs even when the version/method is rejected.
        if (
            not isinstance(raw, dict)
            or not isinstance(raw.get("id"), str)
            or not REQUEST_ID.fullmatch(raw["id"])
        ):
            raise
        req = {"id": raw["id"]}
        validation_error = envelope(req["id"], error={"code": exc.code, "message": str(exc)})
    if argv[0] == "external":
        require(len(argv) == 3 and argv[2] in ("true", "false"), "Missing external setting")
        publish(req, argv[2] == "true", validation_error)
    else:
        print(json.dumps(validation_error or process(req), ensure_ascii=True))
    return 0


if __name__ == "__main__":
    try:
        sys.exit(main(sys.argv[1:]))
    except (ProtocolError, OSError, ValueError) as exc:
        print(json.dumps({"error": str(exc)[:1000]}), file=sys.stderr)
        sys.exit(1)
