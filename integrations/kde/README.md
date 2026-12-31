# Dwork for KDE Plasma (KRunner)

Find registered Dwork workspaces in Plasma's native search and open their
folders or review a CLI lifecycle plan without requiring Noctalia. This is an
optional, independent Plasma 6 runner using KDE Frameworks 6's
[`org.kde.krunner1` D-Bus interface](https://github.com/KDE/krunner/blob/v6.0.0/src/data/org.kde.krunner1.xml).
It uses the read-only [Dwork schema-v1 inventory](../../docs/json/README.md),
does not inspect the registry file, and does not implement its own ownership,
locking, Docker commands or authorization rules.

## Requirements and local installation

- KDE Plasma **6** (KRunner and a session D-Bus); Plasma 5 is not supported.
- [Dwork CLI 0.7.0+](../../README.md#install), installed in the Linux session.
- Python 3.10+, Konsole for lifecycle review, and `xdg-open` for folders.
- `dbus-next` (the only additional Python runtime dependency).

Clone Dwork and run the following from this directory. The virtual environment is
independent of any system Python or Dwork installation. No root access is needed.

```sh
python3 -m venv "$HOME/.local/share/dwork-krunner-venv"
"$HOME/.local/share/dwork-krunner-venv/bin/python" -m pip install -r requirements.txt
"$HOME/.local/share/dwork-krunner-venv/bin/python" install.py
```

If Dwork is not in the desktop session's PATH or `~/.local/bin`, specify
the absolute executable path when installing:

```sh
"$HOME/.local/share/dwork-krunner-venv/bin/python" install.py --dwork "$HOME/.local/bin/dwork"
```

Only choose a Dwork executable you trust. The installer copies the provider,
KRunner metadata, Dwork icon and D-Bus service activation file into your
`XDG_DATA_HOME` (default `~/.local/share`), and configures the current Python
interpreter to run the provider. It doesn't install Dwork, create a system
service or change registered projects. Log out and back in to make Plasma
redetect runners; enable **Dwork Workspaces** under **System Settings → Search →
Plasma Search** if it is disabled. Rerun the same installation commands to
update; a fresh login ensures the new provider is loaded.

## Use

Open KRunner (usually **Alt+Space** or **Alt+F2**) and type:

- `dwork` — all registered workspaces.
- `dwork inshopa` — search names and paths, case-insensitively.
- Select a result to **Open workspace folder** in the default file manager.
- Use the runner's secondary actions to **Review start plan**, **Review
  switch plan** or **Review stop plan**. Konsole opens and displays Dwork's
  actual plan and confirmation prompt(s). Type `y` only when you want to
  approve the displayed plan; `n` or closing the terminal without approving
  declines it. Konsole opens a separate process (preserving the desktop session environment)
  and retains the command's output (`--hold`).

The subtitle gives observed container counts (or unknown), host services when
reported, tracked tasks and protection flags, plus the registered path. It is a
snapshot, not application readiness. Search fetches at most 100 matches and may
reuse a read-only snapshot for two seconds while typing. Unrelated queries do not
invoke Dwork. The provider starts only when queried via D-Bus and exits after two
minutes of inactivity; it does not poll Docker in the background or open a
network listener.

Selections are resolved against a fresh inventory before handoff, and again
inside the terminal. Start and Switch always include `--confirm-plan`, even
when a project configures `confirm: false`; Stop uses the CLI's normal shutdown
review. The terminal requires a real TTY, no reply is synthesized, and no
frontend approval directory is inherited. Dwork rechecks its registry, ownership
and protections. No container or service is controlled directly by the runner.
If the workspace directory is unavailable, only the stop-review action is
offered for that registration. A plan with nothing to stop can complete without
a prompt under Dwork's standard CLI policy.

## Uninstall

From the source directory:

```sh
"$HOME/.local/share/dwork-krunner-venv/bin/python" install.py --uninstall
```

This removes only the four runner files installed in your data directory. It
does not remove Dwork, its registry, Python, other runners or running workloads.
Log out and back in to refresh Plasma. The isolated venv can be removed
separately if no longer needed.

## Verification and distribution status

```sh
python3 -m pip install -r requirements.txt -r ../../requirements.txt
python3 -m unittest discover -s tests -v
```

Tests use a temporary state directory, real Dwork CLI and Compose-disabled
projects. They verify search/schema safety, actual Dwork plan-and-decline in a
PTY even with `confirm: false`, refusal of noninteractive activation, exact
KF6 D-Bus wire signatures and serialization, installation metadata and,
when a session bus is available, actual D-Bus auto-activation and safe terminal
handoff to a recording stub. `dbus-run-session` is required for the last test;
on a deliberately socket-restricted sandbox use
`DWORK_KRUNNER_SKIP_DBUS_TEST=1` and report that omission.

**Source preview:** not submitted to KDE Store or distribution repositories.
The native KRunner layout, Wayland activation/focus, real Konsole window and
installed icon require validation on a Plasma 6 desktop before public
publication. Keep the D-Bus service and runner metadata together in any
distribution package. See KDE's [runner metadata](https://develop.kde.org/docs/plasma/krunner/metadata/),
[D-Bus activation](https://develop.kde.org/docs/features/d-bus/dbus_autostart_services/)
and [Konsole command-line options](https://docs.kde.org/stable_kf6/en/konsole/konsole/command-line-options.html).
