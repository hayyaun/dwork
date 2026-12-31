# SPDX-License-Identifier: GPL-2.0-or-later
"""Check the distributable GNOME extension, not just its source tree."""
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
import zipfile

ROOT = Path(__file__).resolve().parents[1]


class PackageTests(unittest.TestCase):
    def test_zip_contains_schema_source_not_compiled_schema(self):
        metadata = json.loads((ROOT / "metadata.json").read_text())
        with tempfile.TemporaryDirectory() as temp:
            subprocess.run([sys.executable, str(ROOT / "build.py"),
                            "--out-dir", temp], check=True, capture_output=True)
            archive = Path(temp) / f"{metadata['uuid']}.shell-extension.zip"
            with zipfile.ZipFile(archive) as package:
                self.assertIn("schemas/org.gnome.shell.extensions.dwork.gschema.xml",
                              package.namelist())
                self.assertNotIn("schemas/gschemas.compiled", package.namelist())
                self.assertIsNone(package.testzip())
