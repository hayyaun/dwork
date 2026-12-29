"""Host service driver boundary. Only explicitly named user-level units are controlled."""

from dataclasses import dataclass
import http.client
import os
from pathlib import Path
import shutil
import socket
import ssl
import sys
import time
from urllib.parse import urlsplit

from dwork_common import DworkError, HostService
from dwork_browsers import http_status
from dwork_process import run_command


@dataclass(frozen=True)
class ServiceState:
    state: str
    invocation: str = ""


class SystemdUserDriver:
    def executable(self, service):
        command = service.command[0]
        if "/" in command:
            path = (Path(service.cwd) / command).resolve()
            resolved = str(path) if path.is_file() and os.access(path, os.X_OK) else None
        else:
            resolved = shutil.which(command)
        if not resolved:
            raise DworkError("Host service executable unavailable: " + command)
        return str(Path(resolved).absolute())

    def inspect(self, service):
        if sys.platform != "linux" or not shutil.which("systemctl"):
            raise DworkError("systemd-user requires Linux and a reachable user service manager.")
        raw = run_command(
            [
                "systemctl",
                "--user",
                "show",
                "--no-pager",
                "--property=Id,LoadState,ActiveState,WorkingDirectory,InvocationID",
                "--",
                service.unit,
            ],
            timeout=5,
        )
        properties = dict(line.split("=", 1) for line in raw.splitlines() if "=" in line)
        if properties.get("Id") != service.unit:
            raise DworkError("Unexpected systemd unit identity for " + service.unit)
        if properties.get("LoadState") == "not-found":
            return ServiceState("missing")
        if properties.get("LoadState") != "loaded":
            raise DworkError("Unit is not loaded: " + service.unit)
        working = properties.get("WorkingDirectory", "")
        if (
            not working
            or not Path(working).is_absolute()
            or Path(working).resolve() != Path(service.cwd)
        ):
            raise DworkError(
                "Unit working directory does not match registered ownership: " + service.unit
            )
        state = properties.get("ActiveState")
        if state not in {"active", "reloading", "activating", "deactivating", "inactive", "failed"}:
            raise DworkError("Unknown unit state: " + service.unit)
        return ServiceState(state, properties.get("InvocationID", ""))

    def preflight(self, service):
        state = self.inspect(service)
        if service.command:
            self.executable(service)
            if not shutil.which("systemd-run") or "--expand-environment" not in run_command(
                ["systemd-run", "--help"], timeout=5
            ):
                raise DworkError(
                    "Transient host services require systemd-run with --expand-environment support (systemd 254+)."
                )
        elif state.state == "missing":
            raise DworkError(
                "Missing unit "
                + service.unit
                + "; define command for a transient service or install its user unit yourself."
            )
        if state.state == "deactivating":
            raise DworkError("Host service is stopping; retry after it settles: " + service.unit)
        return state

    def start(self, service, *, timeout):
        state = self.preflight(service)
        if state.state in {"active", "reloading", "activating"}:
            return False
        if state.state == "missing":
            # No shell interpolation, root manager, installation, enablement, or replacement.
            try:
                run_command(
                    [
                        "systemd-run",
                        "--user",
                        "--quiet",
                        "--collect",
                        "--expand-environment=no",
                        "--unit=" + service.unit,
                        "--property=Type=exec",
                        "--working-directory=" + service.cwd,
                        *["--setenv=" + key + "=" + value for key, value in service.environment],
                        "--",
                        self.executable(service),
                        *service.command[1:],
                    ],
                    timeout=timeout,
                )
            except (DworkError, OSError):
                # Values are service arguments, never the controller environment;
                # keep them out of the friendly failure output.
                raise DworkError(
                    "Failed to create transient host service "
                    + service.unit
                    + "; inspect its user journal before retrying."
                ) from None
        else:
            run_command(["systemctl", "--user", "start", "--", service.unit], timeout=timeout)
        return True

    def stop(self, service, expected):
        current = self.inspect(service)
        if current.state in {"missing", "inactive", "failed"}:
            return False
        if not expected.invocation or current.invocation != expected.invocation:
            raise DworkError(
                "Host service invocation changed after planning; inspect and approve a fresh plan: "
                + service.unit
            )
        run_command(["systemctl", "--user", "stop", "--", service.unit], timeout=service.timeout)
        return True


_DRIVERS = {"systemd-user": SystemdUserDriver()}


def driver(service):
    try:
        return _DRIVERS[service.driver]
    except KeyError:
        raise DworkError("Unsupported host service driver: " + service.driver) from None


def ownership(service):
    # Persist only ownership and order, not commands, environment or URLs.
    return {
        "name": service.name,
        "driver": service.driver,
        "unit": service.unit,
        "cwd": service.cwd,
    }


def registered(member):
    return [HostService(**row) for row in member.get("host_services", [])]


def inspect(service):
    return driver(service).inspect(service)


def preflight(service):
    return driver(service).preflight(service)


def loopback_http_status(url, timeout):
    """For localhost pin the connection to a loopback address, preserving Host/SNI."""
    parts = urlsplit(url)
    if parts.hostname != "localhost":
        return http_status(url, timeout)
    deadline = time.monotonic() + timeout
    port = parts.port or (443 if parts.scheme == "https" else 80)
    error = None
    for address in ("::1", "127.0.0.1"):
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            break
        connection = http.client.HTTPConnection("localhost", port, timeout=remaining)
        try:
            connection.sock = socket.create_connection((address, port), timeout=remaining)
            if parts.scheme == "https":
                connection.sock = ssl.create_default_context().wrap_socket(
                    connection.sock, server_hostname="localhost"
                )
            path = parts.path or "/"
            if parts.query:
                path += "?" + parts.query
            connection.request("GET", path, headers={"Connection": "close"})
            response = connection.getresponse()
            try:
                return response.status
            finally:
                response.close()
        except (OSError, http.client.HTTPException) as exc:
            error = exc
        finally:
            connection.close()
    raise error or TimeoutError("Localhost readiness probe timed out")


def ensure_ready(service):
    adapter = driver(service)
    deadline = time.monotonic() + service.timeout
    started = adapter.start(service, timeout=service.timeout)
    while True:
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise DworkError("Host service readiness timed out: " + service.unit)
        state = adapter.inspect(service)
        if state.state in {"missing", "inactive", "failed", "deactivating"}:
            raise DworkError(
                "Host service is not running: "
                + service.unit
                + " ("
                + state.state
                + "). Inspect its user journal: journalctl --user -u "
                + service.unit
                + " -n 50 --no-pager"
            )
        if state.state in {"active", "reloading"}:
            if service.health_url is None:
                return started
            try:
                if 200 <= loopback_http_status(service.health_url, min(2, remaining)) < 300:
                    return started
            except (OSError, http.client.HTTPException):
                pass
        time.sleep(min(0.25, max(0, deadline - time.monotonic())))


def stop(service, expected):
    return driver(service).stop(service, expected)


def status_rows(member):
    rows = []
    for service in registered(member):
        try:
            state = inspect(service).state
        except (DworkError, OSError, ValueError):
            state = "unavailable"
        rows.append(
            {"name": service.name, "driver": service.driver, "unit": service.unit, "state": state}
        )
    return rows
