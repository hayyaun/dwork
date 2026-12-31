#!/bin/sh
# TPM sources *.tmux scripts at the root of a standalone plugin checkout.
set -eu
root=$(CDPATH= cd -- "$(dirname -- "$0")" && pwd -P)
python=$(command -v python3) || {
    printf '%s\n' "Dwork tmux plugin: python3 is required." >&2
    exit 1
}
key=$(tmux show-option -gqv @dwork-key)
key=${key:-M-d}
case "$key" in -*) printf '%s\n' "Dwork tmux plugin: invalid key." >&2; exit 1;; esac
# Keep users' existing bindings. A reload can retain this already-installed one.
if tmux list-keys -T prefix "$key" >/dev/null 2>&1; then
    printf 'Dwork tmux plugin: prefix %s already bound; keeping it.\n' "$key" >&2
    exit 0
fi
# Multiple command arguments are executed directly by tmux (no shell string).
tmux bind-key -T prefix "$key" new-window -n Dwork -- "$python" "$root/picker.py"
