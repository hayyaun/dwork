#!/usr/bin/env python3
"""Build reproducible, minimal plugin ZIPs from the shared skill and MCP sources."""

import argparse
import hashlib
import json
from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parents[2]


def read_json(path):
    return json.loads((ROOT / path).read_text(encoding="utf-8"))


def encoded_json(value):
    return (json.dumps(value, ensure_ascii=False, indent=2) + "\n").encode("utf-8")


def source(path):
    value = ROOT / path
    if value.is_symlink() or not value.is_file():
        raise ValueError(f"Not a regular package file: {path}")
    if not value.resolve().is_relative_to(ROOT):
        raise ValueError(f"Package file escapes repository: {path}")
    return value.read_bytes()


def common_files():
    # Keep one checked-in skill. Package complete bundled references without
    # including the main checkout, developer settings, or unrelated files.
    files = {"LICENSE": source("LICENSE"),
             "skills/dwork/SKILL.md": source("skills/dwork/SKILL.md")}
    for path in sorted((ROOT / "skills/dwork/references").rglob("*")):
        if not path.is_symlink() and path.is_file():
            rel = path.relative_to(ROOT).as_posix()
            files[rel] = source(rel)
    return files


def bundle(kind):
    claude = read_json(".claude-plugin/plugin.json")
    codex = read_json(".codex-plugin/plugin.json")
    if claude["name"] != codex["name"] or claude["version"] != codex["version"]:
        raise ValueError("Plugin names/versions must match")
    version = claude["version"]
    files = common_files()
    skill_only = kind.endswith("-skill-only")

    if kind.startswith("claude"):
        manifest = claude.copy()
        manifest["icon"] = "./assets/dwork.png"
        files["assets/dwork.png"] = source("integrations/vscode/media/dwork.png")
        if skill_only:
            del manifest["mcpServers"]
            manifest["description"] = (
                "Create and review dwork.yml for development workspaces. "
                "This skill does not include local MCP tools."
            )
        else:
            manifest["mcpServers"]["dwork"]["args"] = [
                "-B", "${CLAUDE_PLUGIN_ROOT}/server/server.py"
            ]
        files[".claude-plugin/plugin.json"] = encoded_json(manifest)
    else:
        # Use the documented Agent Plugins portable format for public review.
        # The source marketplace retains the legacy-compatible Codex manifest.
        manifest = {
            "$schema": "https://agent-plugins.org/schemas/1.0.0/plugin.schema.json",
            **{key: codex[key] for key in (
                "name", "version", "description", "author", "homepage",
                "repository", "license", "keywords"
            )},
        }
        interface = codex["interface"].copy()
        for key in ("logo", "composerIcon"):
            interface[key] = "./assets/dwork.png"
        files["assets/dwork.png"] = source("integrations/vscode/media/dwork.png")
        # Both packages are desktop-only for Dwork CLI workflows. Do not
        # pretend the cloud can manage the user's host or bypass approval.
        manifest["extensions"] = {
            "com.openai": {
                "requires_local_executor": True,
                "interface": interface,
            }
        }
        if skill_only:
            manifest["description"] = (
                "Create and review dwork.yml for development workspaces. "
                "This skill does not include local MCP tools."
            )
            interface.update(
                shortDescription="Create and review Dwork configurations",
                longDescription="Use the Dwork configuration skill to inspect project "
                "development commands and create or review dwork.yml. The optional "
                "Dwork CLI must be installed alongside the project for local validation "
                "and lifecycle operations. This package includes no MCP server.",
                defaultPrompt=[
                    "Review this project's dwork.yml without starting services.",
                    "Prepare a dwork.yml for this project's documented development setup."
                ],
            )
        else:
            files["mcp.json"] = encoded_json({
                "$schema": "https://agent-plugins.org/schemas/1.0.0/mcp.schema.json",
                "mcpServers": {
                    "dwork": {
                        "type": "stdio", "command": "python3",
                        "args": ["-B", "${PLUGIN_ROOT}/server/server.py"]
                    }
                }
            })
        files["plugin.json"] = encoded_json(manifest)

    if not skill_only:
        for path in ("server.py", "dwork_mcp.py"):
            files[f"server/{path}"] = source(f"integrations/mcp/{path}")
        files["server/LICENSE"] = source("integrations/mcp/LICENSE")
    files["README.md"] = (
        "# Dwork for coding agents\n\n"
        + ("Configuration skill only: no MCP server or lifecycle execution tool.\n"
           if skill_only else "Local stdio MCP tools are read-only; scan roots are disabled by default.\n")
        + "\nInstall Dwork separately, and use it beside your project. "
        "Review any lifecycle commands in your terminal. "
        "Never interpret a preview or model-generated approval as user consent.\n\n"
        "See https://github.com/hayyaun/dwork/tree/main/integrations/agents "
        "for installation, trust, compatibility, and publication prerequisites.\n"
    ).encode("utf-8")
    return version, files


def build(kind, output):
    version, files = bundle(kind)
    dest = output / f"dwork-{kind}-{version}.zip"
    # Start with a new archive; stable ordering, timestamps and permissions.
    with zipfile.ZipFile(dest, mode="w", compression=zipfile.ZIP_DEFLATED) as archive:
        for name, data in sorted(files.items()):
            info = zipfile.ZipInfo(name, (1980, 1, 1, 0, 0, 0))
            info.compress_type = zipfile.ZIP_DEFLATED
            info.create_system = 3
            info.external_attr = (0o100644 << 16)
            archive.writestr(info, data)
    return dest


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--outdir", type=Path, required=True)
    args = parser.parse_args()
    args.outdir.mkdir(parents=True, exist_ok=True)
    kinds = ("claude-local", "claude-skill-only", "openai-desktop", "openai-skill-only")
    checksums = []
    for kind in kinds:
        dest = build(kind, args.outdir)
        checksum = hashlib.sha256(dest.read_bytes()).hexdigest()
        checksums.append(f"{checksum}  {dest.name}")
        print(f"{checksum}  {dest.name}")
    (args.outdir / "SHA256SUMS").write_text("\n".join(checksums) + "\n", encoding="utf-8")


if __name__ == "__main__":
    main()
