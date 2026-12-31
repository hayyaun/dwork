#!/usr/bin/env python3
# SPDX-License-Identifier: GPL-2.0-or-later
"""Build an installable GNOME Shell extension ZIP with no npm dependency."""
import argparse
import json
from pathlib import Path
import shutil
import subprocess
import tempfile
import zipfile

ROOT = Path(__file__).resolve().parent
SOURCES = [
    "metadata.json", "extension.js", "prefs.js", "dwork_client.js", "contract.js", "stylesheet.css",
    "LICENSE", "LICENSE.logo", "icons/dwork-symbolic.svg",
]
SCHEMA = "schemas/org.gnome.shell.extensions.dwork.gschema.xml"


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out-dir", type=Path, default=ROOT / "dist")
    args = parser.parse_args()
    metadata = json.loads((ROOT / "metadata.json").read_text())
    output = args.out_dir / f"{metadata['uuid']}.shell-extension.zip"
    output.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory() as temp:
        stage = Path(temp)
        for name in [*SOURCES, SCHEMA]:
            (stage / name).parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(ROOT / name, stage / name)
        # GNOME Shell 44+ compiles schemas during extension installation.
        subprocess.run(["glib-compile-schemas", "--strict", "--dry-run", str(stage / "schemas")], check=True)
        with zipfile.ZipFile(output, "w", compression=zipfile.ZIP_DEFLATED) as package:
            for path in sorted(stage.rglob("*")):
                if path.is_file():
                    entry = zipfile.ZipInfo(path.relative_to(stage).as_posix())
                    entry.external_attr = 0o100644 << 16
                    package.writestr(entry, path.read_bytes(), compress_type=zipfile.ZIP_DEFLATED)
    print(output)


if __name__ == "__main__":
    main()
